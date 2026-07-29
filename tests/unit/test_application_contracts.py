"""验证应用层版本化契约在接入属性工作流前即可阻断数据漂移。"""

import pytest
from pydantic import ValidationError

from auto_listing.application.contracts import (
    AttributeWorkflowInputV1,
    AttributeWorkflowOutputV1,
    CategoryContextV1,
    ImageResultV1,
    ProductContextV1,
    SalePropertyImageBindingV1,
)
from auto_listing.domain.marketplace import NormalizedSchema


def _schema() -> NormalizedSchema:
    """构造与契约哈希一致的最小标准化 Schema。"""
    return NormalizedSchema(
        category_id=1829,
        scene="popular",
        context_path="/popular",
        active_component_ids=[],
        components=[],
        item_properties=[],
        sale_properties=[],
        schema_hash="A" * 64,
    )


def test_attribute_workflow_input_v1_binds_category_and_schema_snapshot() -> None:
    """输入契约必须同时锁定版本、类目和本次 Schema 快照。"""
    value = AttributeWorkflowInputV1(
        job_id="JOB-1",
        category=CategoryContextV1(category_id=1829, name="成人帽", scene="popular"),
        schema_hash="A" * 64,
        schema=_schema(),
        product_context=ProductContextV1(product_name="遮阳帽"),
        image_result=ImageResultV1(
            image_urls=["https://example.com/sku-1.png"],
            image_labels=["SKU图1"],
        ),
    )

    assert value.contract_version == "1.0"
    assert value.normalized_schema.schema_hash == value.schema_hash
    assert "schema" in value.model_dump(mode="json", by_alias=True)


def test_attribute_workflow_input_v1_rejects_stale_schema_hash() -> None:
    """工作流不得把其他任务或旧版本 Schema 的结果写入当前草稿。"""
    with pytest.raises(ValidationError, match="schema_hash"):
        AttributeWorkflowInputV1(
            job_id="JOB-1",
            category=CategoryContextV1(category_id=1829, name="成人帽", scene="popular"),
            schema_hash="B" * 64,
            schema=_schema(),
            product_context=ProductContextV1(product_name="遮阳帽"),
            image_result=ImageResultV1(),
        )


def test_attribute_workflow_output_v1_rejects_reused_image_label() -> None:
    """同一图片标签不能被工作流复用到两个销售属性值上。"""
    with pytest.raises(ValidationError, match="图片标签"):
        AttributeWorkflowOutputV1(
            schema_hash="A" * 64,
            sale_prop={"颜色": ["红色", "蓝色"]},
            sale_property_image_bindings=[
                SalePropertyImageBindingV1(
                    property_label="颜色",
                    value_text="红色",
                    image_label="SKU图1",
                ),
                SalePropertyImageBindingV1(
                    property_label="颜色",
                    value_text="蓝色",
                    image_label="SKU图1",
                ),
            ],
        )
