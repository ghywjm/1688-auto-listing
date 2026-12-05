"""验证属性工作流 HTTP 适配器的契约和错误转换。"""

import json

import httpx
import pytest

from auto_listing.adapters.http_attribute_workflow_gateway import (
    HttpAttributeWorkflowGateway,
)
from auto_listing.application.contracts import AttributeWorkflowOutputV1
from auto_listing.domain.errors import ExternalWorkflowError
from auto_listing.application.contracts import AttributeWorkflowInputV1, CategoryContextV1, ImageResultV1, ProductContextV1
from auto_listing.domain.marketplace import NormalizedSchema, SchemaOption, SchemaProperty

def _workflow_input(task_id: str = "TASK-1") -> AttributeWorkflowInputV1:
    """构造可由属性工作流完整解析的最小输入。"""
    schema = NormalizedSchema(
        category_id=1829,
        scene="popular",
        context_path="/popular",
        active_component_ids=[],
        components=[],
        item_properties=[
            SchemaProperty(
                name="p-1",
                property_id=1,
                label="功能",
                ui_type="select",
                field_type="enum",
                prop_type="normal",
                required=True,
                options=[SchemaOption(value=10, text="遮阳")],
            )
        ],
        sale_properties=[],
        schema_hash="A" * 64,
    )
    return AttributeWorkflowInputV1(
        job_id=task_id,
        category=CategoryContextV1(category_id=1829, name="成人帽", scene="popular"),
        schema_hash="A" * 64,
        schema=schema,
        product_context=ProductContextV1(product_name="遮阳帽"),
        image_result=ImageResultV1(
            image_urls=["https://example.com/main.png"],
            image_labels=["主图1"],
        ),
    )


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
