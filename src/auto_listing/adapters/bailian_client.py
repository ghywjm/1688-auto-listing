"""通过官方 Responses API 提交和查询百炼后台异步工作流任务。"""

from __future__ import annotations

from urllib.parse import quote

import httpx

from auto_listing.domain.ai_workflows import RemoteRunResult, RemoteRunStatus
from auto_listing.domain.errors import ExternalWorkflowError

BAILIAN_API_ROOT = "https://dashscope.aliyuncs.com"


class BailianAsyncClient:
    """封装百炼后台任务 HTTP 契约，并把远程状态转换为统一模型。"""

    def __init__(
        self,
        api_key: str,
        app_id: str,
        http_client: httpx.Client,
    ) -> None:
        """保存认证信息、应用 ID 和可注入的 HTTP 连接池。"""
        self.api_key = api_key.strip()
        self.app_id = app_id.strip()
        self.http_client = http_client
        if not self.api_key or not self.app_id:
            raise ExternalWorkflowError("百炼 API Key 和应用 ID 不能为空")

    def submit(
        self,
        prompt: str,
        biz_params: dict[str, object],
    ) -> RemoteRunResult:
        """以 background 模式提交标题任务并返回任务 ID。"""
        response = self._request(
            "POST",
            self._responses_url(),
            json_body={
                "input": prompt,
                "background": True,
                "biz_params": biz_params,
            },
        )
        return self._parse_result(response)

    def retrieve(self, task_id: str) -> RemoteRunResult:
        """查询一次指定百炼任务，不在适配器内轮询。"""
        normalized_id = task_id.strip()
        if not normalized_id:
            raise ExternalWorkflowError("百炼任务 ID 不能为空")
        response = self._request(
            "GET",
            f"{self._responses_url()}/{quote(normalized_id, safe='')}",
        )
        result = self._parse_result(response)
        return result.model_copy(update={"remote_id": normalized_id})

    def _responses_url(self) -> str:
        """构造当前应用的官方 Responses API 地址。"""
        safe_app_id = quote(self.app_id, safe="")
        return f"{BAILIAN_API_ROOT}/api/v2/apps/agent/{safe_app_id}/compatible-mode/v1/responses"

    def _request(
        self,
        method: str,
        url: str,
        *,
        json_body: object | None = None,
    ) -> dict[str, object]:
        """发送认证请求并统一处理网络、状态码和 JSON 错误。"""
        try:
            response = self.http_client.request(
                method,
                url,
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
                json=json_body,
            )
        except httpx.HTTPError as exc:
            raise ExternalWorkflowError(f"百炼网络请求失败：{type(exc).__name__}") from exc
        if not response.is_success:
            raise ExternalWorkflowError(f"百炼接口返回 HTTP {response.status_code}")
        try:
            value = response.json()
        except ValueError as exc:
            raise ExternalWorkflowError("百炼接口返回的内容不是有效 JSON") from exc
        if not isinstance(value, dict):
            raise ExternalWorkflowError("百炼接口返回的 JSON 必须是对象")
        return value

    def _parse_result(self, response: dict[str, object]) -> RemoteRunResult:
        """校验远程 ID 和状态并转换成统一任务结果。"""
        remote_id = response.get("id")
        if not isinstance(remote_id, str) or not remote_id.strip():
            raise ExternalWorkflowError("百炼响应缺少任务 ID")
        remote_status = response.get("status")
        if not isinstance(remote_status, str):
            raise ExternalWorkflowError("百炼响应缺少任务状态")
        status_mapping = {
            "queued": RemoteRunStatus.QUEUED,
            "in_progress": RemoteRunStatus.RUNNING,
            "running": RemoteRunStatus.RUNNING,
            "completed": RemoteRunStatus.COMPLETED,
            "failed": RemoteRunStatus.FAILED,
            "cancelled": RemoteRunStatus.CANCELLED,
        }
        status = status_mapping.get(remote_status.lower())
        if status is None:
            raise ExternalWorkflowError(f"百炼返回未知状态：{remote_status}")
        return RemoteRunResult(
            remote_id=remote_id,
            status=status,
            raw_response=response,
            error_message=self._extract_error_message(response.get("error")),
        )

    @staticmethod
    def _extract_error_message(error: object) -> str | None:
        """从字符串或对象错误字段提取可展示消息。"""
        if isinstance(error, str):
            return error
        if isinstance(error, dict):
            message = error.get("message")
            if isinstance(message, str):
                return message
        return None
