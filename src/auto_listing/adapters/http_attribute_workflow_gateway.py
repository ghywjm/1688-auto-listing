"""通过 HTTP 调用遵循 v1 契约的外部属性工作流。"""

from __future__ import annotations

from urllib.parse import urlparse

import httpx
from pydantic import ValidationError

from auto_listing.application.contracts import (
    AttributeWorkflowInputV1,
    AttributeWorkflowOutputV1,
)
from auto_listing.domain.errors import ExternalWorkflowError


class HttpAttributeWorkflowGateway:
    """把属性工作流端口适配为单次 HTTP JSON 请求。"""

    def __init__(
        self,
        endpoint: str,
        http_client: httpx.Client,
        *,
        api_key: str | None = None,
    ) -> None:
        """校验端点并保存连接池和可选 Bearer 凭证。"""
        parsed = urlparse(endpoint)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("属性工作流地址必须是 HTTP(S) URL")
        self.endpoint = endpoint
        self.http_client = http_client
        self.api_key = api_key

    def execute(self, value: AttributeWorkflowInputV1) -> AttributeWorkflowOutputV1:
        """提交无凭证 v1 输入，并严格验证响应契约。"""
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        try:
            response = self.http_client.post(
                self.endpoint,
                json=value.model_dump(mode="json", by_alias=True),
                headers=headers,
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise ExternalWorkflowError(f"属性工作流请求失败：{exc}") from exc
        try:
            return AttributeWorkflowOutputV1.model_validate(response.json())
        except (ValueError, ValidationError) as exc:
            raise ExternalWorkflowError(f"属性工作流响应不符合 v1 契约：{exc}") from exc
