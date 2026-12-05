"""编排图片人工审核和优化的工作流。"""

import time
from pathlib import Path

from auto_listing.application.ports import CozeGateway, DraftRepository, TaskRepository
from auto_listing.domain.ai_workflows import RemoteRunStatus
from auto_listing.domain.draft import ImageOptimizationTarget, ProductDraft
from auto_listing.domain.errors import ExternalWorkflowError
from auto_listing.services.image_optimization_service import ImageOptimizationService


class ImageOptimizationWorkflow:
    """协调图片审核、优化请求和草稿更新。"""

    def __init__(
        self,
        task_repository: TaskRepository,
        draft_repository: DraftRepository,
        service: ImageOptimizationService,
        coze_client: CozeGateway | None = None,
        coze_workflow_id: str = "",
        output_dir: Path | None = None,
        poll_interval: int = 15,
        max_poll_time: int = 600,
    ) -> None:
        """保存任务、草稿仓储和优化服务。"""
        self._task_repository = task_repository
        self._draft_repository = draft_repository
        self._service = service
        self._coze_client = coze_client
        self._coze_workflow_id = coze_workflow_id
        self._output_dir = output_dir
        self._poll_interval = poll_interval
        self._max_poll_time = max_poll_time

    def submit_optimization(
        self,
        job_id: str,
        targets: list[ImageOptimizationTarget],
    ) -> ProductDraft:
        """提交图片优化请求，调用 Coze 工作流重新生成，并回填新图片。"""
        # 加载任务和草稿
        self._task_repository.load(job_id)
        draft = self._draft_repository.load(job_id)

        # 标记优化目标
        updated = self._service.submit_optimization_request(draft, targets)

        # 如果配置了 Coze 客户端，立即调用优化工作流
        if self._coze_client and self._coze_workflow_id:
            updated = self._run_coze_optimization(updated, targets)

        # 保存草稿（乐观锁）
        return self._draft_repository.save(updated, expected_revision=draft.revision)

    def approve_images(self, job_id: str) -> ProductDraft:
        """审核通过，标记图片已确认。"""
        # 加载任务和草稿
        self._task_repository.load(job_id)
        draft = self._draft_repository.load(job_id)

        # 标记审核通过
        updated = self._service.approve_images(draft)

        # 保存草稿（乐观锁）
        return self._draft_repository.save(updated, expected_revision=draft.revision)

    def _run_coze_optimization(
        self,
        draft: ProductDraft,
        targets: list[ImageOptimizationTarget],
    ) -> ProductDraft:
        """调用 Coze 图片工作流（优化模式）并回填新图片。"""
        # 构建槽位到URL的映射
        slot_to_url = self._service.get_slot_to_url_mapping(draft)

        # 组装 optimization_items 数组
        optimization_items = []
        for target in targets:
            if target.slot not in slot_to_url:
                raise ValueError(f"槽位 {target.slot} 在草稿中不存在")

            # 组装问题描述
            issue = ", ".join(target.reason_tags)
            if target.reason_text:
                issue += f": {target.reason_text}"

            # 解析参考图路径（转换为绝对路径）
            reimage_paths = []
            for ref_path in target.reference_images:
                if self._output_dir and not Path(ref_path).is_absolute():
                    # 相对路径，拼接 output_dir
                    reimage_paths.append(str(self._output_dir / ref_path))
                else:
                    reimage_paths.append(ref_path)

            optimization_items.append({
                "image": slot_to_url[target.slot],  # 原图URL
                "issue": issue,                      # 问题描述
                "reimage": reimage_paths,            # 参考图路径列表
            })

        # 调用 Coze 图片工作流（优化模式）
        parameters: dict[str, object] = {
            "optimization_items": optimization_items,
        }

        # 上传本地图片文件（如果有）
        coze_client = self._coze_client
        if coze_client is None:
            raise ExternalWorkflowError("Coze 客户端未配置")
        parameters = coze_client.upload_parameters(parameters)

        # 调试：打印上传后的参数
        import json
        print("=== 上传后的 parameters ===")
        print(json.dumps(parameters, indent=2, ensure_ascii=False))

        # 提交工作流
        run_result = coze_client.submit(self._coze_workflow_id, parameters)

        # 轮询等待工作流完成
        elapsed_time = 0
        while elapsed_time < self._max_poll_time:
            time.sleep(self._poll_interval)
            elapsed_time += self._poll_interval

            status_result = coze_client.retrieve(
                self._coze_workflow_id,
                run_result.remote_id,
            )

            if status_result.status == RemoteRunStatus.COMPLETED:
                # 解析返回结果
                new_image_urls = self._parse_optimization_result(status_result.raw_response)

                # 按顺序回填新图片
                updated = draft
                for target, new_url in zip(targets, new_image_urls):
                    updated = self._service.update_image_by_slot(updated, target.slot, new_url)

                return updated

            elif status_result.status == RemoteRunStatus.FAILED:
                error_detail = status_result.raw_response.get('error', status_result.raw_response)
                raise ExternalWorkflowError(
                    f"Coze 图片优化工作流执行失败: {error_detail}"
                )

            # 继续轮询

        # 超时
        raise ExternalWorkflowError(
            f"Coze 图片优化工作流超时（{self._max_poll_time}秒），execute_id: {run_result.remote_id}"
        )

    def _parse_optimization_result(self, raw_response: dict[str, object]) -> list[str]:
        """解析 Coze 工作流返回结果，提取优化后的图片 URL 列表。"""
        # 根据截图，返回格式是：
        # {
        #   "data": {
        #     "image_urls1": ["url1", "url2", ...]
        #   }
        # }
        if "data" not in raw_response:
            raise ExternalWorkflowError("Coze 返回格式错误：缺少 data 字段")

        data = raw_response.get("data")
        if not isinstance(data, dict):
            raise ExternalWorkflowError(f"Coze 返回格式错误：data 不是字典，实际类型: {type(data)}")

        if "image_urls1" not in data:
            raise ExternalWorkflowError("Coze 返回格式错误：data 中缺少 image_urls1 字段")

        image_urls = data.get("image_urls1")
        if not isinstance(image_urls, list):
            raise ExternalWorkflowError(
                f"Coze 返回格式错误：image_urls1 不是列表，实际类型: {type(image_urls)}"
            )

        if not image_urls:
            raise ExternalWorkflowError("Coze 返回的 image_urls1 为空")

        return [str(url) for url in image_urls]
