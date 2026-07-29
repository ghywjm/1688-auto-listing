"""验证属性工作流 HTTP 适配器的契约和错误转换。"""

import json

import httpx
import pytest

from auto_listing.adapters.http_attribute_workflow_gateway import (
    HttpAttributeWorkflowGateway,
)
from auto_listing.application.contracts import AttributeWorkflowOutputV1
from auto_listing.domain.errors import ExternalWorkflowError
from tests.unit.test_attribute_pipeline_service import _workflow_input


def test_http_attribute_gateway_posts_versioned_contract() -> None:
    """适配器应提交别名化 v1 输入并严格解析 v1 输出。"""
    observed: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        """记录请求并返回合法工作流结果。"""
        observed.update(json.loads(request.content))
        observed["authorization"] = request.headers.get("authorization")
        return httpx.Response(
            200,
            json={
                "contract_version": "1.0",
                "schema_hash": "A" * 64,
                "cat_prop": {"功能": "遮阳"},
            },
        )

    gateway = HttpAttributeWorkflowGateway(
        "https://workflow.example.com/attributes",
        httpx.Client(transport=httpx.MockTransport(handler)),
        api_key="secret",
    )

    result = gateway.execute(_workflow_input())

    assert isinstance(result, AttributeWorkflowOutputV1)
    assert observed["contract_version"] == "1.0"
    assert observed["schema"]["category_id"] == 1829
    assert observed["authorization"] == "Bearer secret"


def test_http_attribute_gateway_rejects_invalid_output() -> None:
    """外部响应不符合契约时必须转换为明确错误。"""
    gateway = HttpAttributeWorkflowGateway(
        "https://workflow.example.com/attributes",
        httpx.Client(
            transport=httpx.MockTransport(
                lambda _: httpx.Response(200, json={"schema_hash": "invalid"})
            )
        ),
    )

    with pytest.raises(ExternalWorkflowError, match="响应不符合"):
        gateway.execute(_workflow_input())
