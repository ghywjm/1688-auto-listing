"""上传 Coze 工作流文件，并提交或查询可恢复的异步图片任务。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from auto_listing.domain.ai_workflows import RemoteRunResult, RemoteRunStatus
from auto_listing.domain.errors import ExternalWorkflowError

IMAGE_ARRAY_FIELDS = ("main_image", "detail_image", "comimage", "sku_info")
SINGLE_IMAGE_FIELDS = ("moban",)


class CozeAsyncClient:
    """封装 Coze 文件上传、异步提交和运行历史查询 SDK 契约。"""

    def __init__(
        self,
        token: str,
        *,
        base_url: str = "https://api.coze.cn",
        bot_id: str = "",
        app_id: str = "",
        sdk: Any = None,
    ) -> None:
        """保存平台上下文，并允许测试注入不访问网络的 SDK。"""
        if not token.strip():
            raise ExternalWorkflowError("Coze Access Token 不能为空")
        if bot_id.strip() and app_id.strip():
            raise ExternalWorkflowError("Coze bot_id 和 app_id 不能同时配置")
        if sdk is None:
            try:
                from cozepy import Coze, TokenAuth
            except ImportError as exc:
                raise ExternalWorkflowError("缺少 cozepy 依赖，无法启用 Coze") from exc
            sdk = Coze(auth=TokenAuth(token), base_url=base_url)
        self.sdk = sdk
        self.bot_id = bot_id.strip()
        self.app_id = app_id.strip()

    def upload_parameters(
        self,
        parameters: dict[str, object],
    ) -> dict[str, object]:
        """上传五类本地图片，并以 Coze 文件对象替换路径。"""
        result = dict(parameters)

        # 处理预定义的顶层图片字段
        for field in IMAGE_ARRAY_FIELDS:
            if field not in result:
                continue
            paths = result[field]
            if not isinstance(paths, list):
                raise ExternalWorkflowError(f"Coze 参数 {field} 必须是图片路径数组")
            result[field] = [self._upload_file(Path(str(path))) for path in paths]
        for field in SINGLE_IMAGE_FIELDS:
            if field in result:
                result[field] = [self._upload_file(Path(str(result[field])))]

        # 处理 optimization_items 嵌套结构
        if "optimization_items" in result:
            items = result["optimization_items"]
            if not isinstance(items, list):
                raise ExternalWorkflowError("optimization_items 必须是数组")

            uploaded_items = []
            for item in items:
                if not isinstance(item, dict):
                    raise ExternalWorkflowError("optimization_items 中的每个元素必须是对象")

                uploaded_item = dict(item)

                # 上传 image 字段（单个图片URL，如果是本地路径则上传）
                if "image" in uploaded_item:
                    image_value = uploaded_item["image"]
                    if isinstance(image_value, str) and not image_value.startswith("http"):
                        # 本地路径，需要上传
                        uploaded_item["image"] = self._upload_file(Path(image_value))
                    # 否则保持原样（URL）

                # 上传 reimage 字段（参考图数组）
                if "reimage" in uploaded_item:
                    reimage_paths = uploaded_item["reimage"]
                    if isinstance(reimage_paths, list) and reimage_paths:
                        # 上传所有参考图并提取 file_id
                        file_objs = [
                            self._upload_file(Path(str(path))) for path in reimage_paths
                        ]
                        # Coze 要求：用中文句号分隔的 file_id 字符串
                        file_ids = [obj["file_id"] for obj in file_objs]
                        uploaded_item["reimage"] = "。".join(file_ids)
                    elif isinstance(reimage_paths, list):
                        # 空数组：移除 reimage 字段（不发送给 Coze）
                        del uploaded_item["reimage"]
                    elif isinstance(reimage_paths, str):
                        # 已经是字符串格式，保持原样（可能已经是 file_id 或 URL）
                        pass

                uploaded_items.append(uploaded_item)

            result["optimization_items"] = uploaded_items

        return result

    def submit(
        self,
        workflow_id: str,
        parameters: dict[str, object],
    ) -> RemoteRunResult:
        """提交 Coze 异步工作流并返回 execute_id。"""
        normalized_workflow_id = workflow_id.strip()
        if not normalized_workflow_id:
            raise ExternalWorkflowError("Coze workflow_id 不能为空")
        kwargs: dict[str, object] = {
            "workflow_id": normalized_workflow_id,
            "parameters": parameters,
            "is_async": True,
        }
        if self.bot_id:
            kwargs["bot_id"] = self.bot_id
        if self.app_id:
            kwargs["app_id"] = self.app_id
        try:
            response = self.sdk.workflows.runs.create(**kwargs)
        except Exception as exc:
            raise ExternalWorkflowError(f"Coze 异步提交失败：{type(exc).__name__}") from exc
        execute_id = str(getattr(response, "execute_id", "") or "").strip()
        if not execute_id:
            raise ExternalWorkflowError("Coze 异步响应缺少 execute_id")
        return RemoteRunResult(
            remote_id=execute_id,
            status=RemoteRunStatus.QUEUED,
            raw_response=_ensure_dict(object_to_dict(response)),
        )

    def retrieve(self, workflow_id: str, execute_id: str) -> RemoteRunResult:
        """查询一次 Coze 运行历史并统一生命周期状态。"""
        try:
            history = self.sdk.workflows.runs.run_histories.retrieve(
                workflow_id=workflow_id,
                execute_id=execute_id,
            )
        except Exception as exc:
            raise ExternalWorkflowError(f"Coze 运行历史查询失败：{type(exc).__name__}") from exc
        raw_status = getattr(history, "execute_status", "")
        status_text = str(getattr(raw_status, "value", raw_status) or "")
        status_mapping = {
            "running": RemoteRunStatus.RUNNING,
            "success": RemoteRunStatus.COMPLETED,
            "fail": RemoteRunStatus.FAILED,
        }
        status = status_mapping.get(status_text.lower())
        if status is None:
            raise ExternalWorkflowError(f"Coze 返回未知状态：{status_text or '<空>'}")
        error_message = getattr(history, "error_message", None)
        return RemoteRunResult(
            remote_id=execute_id,
            status=status,
            raw_response=_ensure_dict(object_to_dict(history)),
            error_message=str(error_message) if error_message else None,
        )

    def _upload_file(self, path: Path) -> dict[str, str]:
        """校验并上传一个本地文件，返回 file_id 对象。"""
        if not path.is_file():
            raise ExternalWorkflowError(f"Coze 图片文件不存在：{path}")
        if path.stat().st_size == 0:
            raise ExternalWorkflowError(f"Coze 图片文件为空：{path}")
        try:
            uploaded = self.sdk.files.upload(file=path)
        except Exception as exc:
            raise ExternalWorkflowError(
                f"Coze 文件上传失败：{path.name}，{type(exc).__name__}: {str(exc)}"
            ) from exc
        file_id = str(getattr(uploaded, "id", "") or "").strip()
        if not file_id:
            raise ExternalWorkflowError(f"Coze 文件上传未返回 file_id：{path.name}")
        return {"file_id": file_id}


def object_to_dict(value: object) -> object:
    """递归转换 Coze SDK 模型为可持久化对象并忽略私有属性。"""
    model_dump = getattr(value, "model_dump", None)
    if callable(model_dump):
        return model_dump(mode="json")
    if isinstance(value, dict):
        return {key: object_to_dict(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [object_to_dict(item) for item in value]
    if hasattr(value, "__dict__"):
        return {
            key: object_to_dict(item)
            for key, item in vars(value).items()
            if not key.startswith("_")
        }
    return value


def _ensure_dict(value: object) -> dict[str, object]:
    """确保 SDK 顶层响应可作为 JSON 对象持久化。"""
    if not isinstance(value, dict):
        raise ExternalWorkflowError("Coze SDK 响应无法转换为 JSON 对象")
    return value
