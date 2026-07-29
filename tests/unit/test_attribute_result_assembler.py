"""验证属性工作流 v1 结果只能经严格 Schema 组装进入内部草稿。"""

import pytest

from auto_listing.application.contracts import (
    AttributeWorkflowInputV1,
    AttributeWorkflowOutputV1,
    CategoryContextV1,
    ImageResultV1,
    ProductContextV1,
    SalePropertyImageBindingV1,
    UnresolvedFieldV1,
)
from auto_listing.domain.errors import DraftValidationError
from auto_listing.domain.marketplace import NormalizedSchema, SchemaOption, SchemaProperty
from auto_listing.services.attribute_result_assembler import assemble_attribute_result


def _schema(*, customizable_color: bool = False) -> NormalizedSchema:
    """构造含普通属性和支持图片颜色销售属性的标准 Schema。"""
    return NormalizedSchema(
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
                ui_type="checkbox",
                field_type="enum",
                prop_type="normal",
                required=True,
                options=[
                    SchemaOption(value=10, text="遮阳"),
                    SchemaOption(value=20, text="透气"),
                ],
            )
        ],
        sale_properties=[
            SchemaProperty(
                name="p-3216",
                property_id=3216,
                label="颜色",
                ui_type="checkbox",
                field_type="enum",
                prop_type="sale",
                required=True,
                customizable=customizable_color,
                support_img=True,
                options=[] if customizable_color else [SchemaOption(value=1, text="红色")],
            )
        ],
        schema_hash="A" * 64,
    )


def _workflow_input(*, customizable_color: bool = False) -> AttributeWorkflowInputV1:
    """构造包含主图和 SKU 语义标签的属性工作流输入。"""
    return AttributeWorkflowInputV1(
        job_id="JOB-1",
        category=CategoryContextV1(category_id=1829, name="成人帽", scene="popular"),
        schema_hash="A" * 64,
        schema=_schema(customizable_color=customizable_color),
        product_context=ProductContextV1(product_name="遮阳帽"),
        image_result=ImageResultV1(
            image_urls=[
                "https://example.com/main.png",
                "https://example.com/red.png",
            ],
            image_labels=["主图1", "SKU图1"],
        ),
    )


def test_assemble_attribute_result_maps_schema_values_images_and_skus() -> None:
    """成功结果应反查实时 option ID、绑定颜色图并生成完整 SKU 组合。"""
    output = AttributeWorkflowOutputV1(
        schema_hash="A" * 64,
        cat_prop={"功能": ["遮阳", "透气"]},
        sale_prop={"颜色": ["红色"]},
        sale_property_image_bindings=[
            SalePropertyImageBindingV1(
                property_label="颜色",
                value_text="红色",
                image_label="SKU图1",
            )
        ],
    )

    draft = assemble_attribute_result(
        _workflow_input(),
        output,
        title_candidates=["标题一"],
    )

    assert draft.attributes["p-1"].value == [10, 20]
    assert draft.attributes["p-1"].text == "遮阳,透气"
    assert draft.sale_properties["p-3216"].values[0].value == 1
    assert draft.sale_properties["p-3216"].values[0].image_url == "https://example.com/red.png"
    assert draft.images.main_images == ["https://example.com/main.png"]
    assert draft.skus[0].sale_values == {"p-3216": 1}
    assert draft.selected_title == "标题一"


def test_assemble_attribute_result_rejects_unresolved_fields() -> None:
    """工作流明确标记无法判断的字段时必须阻断，不能用猜测值继续。"""
    output = AttributeWorkflowOutputV1(
        schema_hash="A" * 64,
        unresolved=[
            UnresolvedFieldV1(
                field="sale_property_image_bindings.颜色.红色",
                reason="缺少对应 SKU 图",
            )
        ],
    )

    with pytest.raises(DraftValidationError, match="缺少对应 SKU 图"):
        assemble_attribute_result(_workflow_input(), output)


def test_assemble_attribute_result_rejects_stale_output_schema() -> None:
    """输出摘要必须与本轮输入完全相同，禁止旧结果污染新任务。"""
    output = AttributeWorkflowOutputV1(schema_hash="B" * 64)

    with pytest.raises(DraftValidationError, match="Schema"):
        assemble_attribute_result(_workflow_input(), output)


def test_assemble_attribute_result_requires_every_selected_color_image() -> None:
    """支持图片的已选销售属性值缺少绑定时必须阻断发布草稿。"""
    output = AttributeWorkflowOutputV1(
        schema_hash="A" * 64,
        cat_prop={"功能": ["遮阳"]},
        sale_prop={"颜色": ["红色"]},
    )

    with pytest.raises(DraftValidationError, match="没有图片绑定"):
        assemble_attribute_result(_workflow_input(), output)


def test_assemble_attribute_result_assigns_stable_custom_value_id() -> None:
    """自定义销售属性值在重复组装时应得到相同负整数 ID。"""
    output = AttributeWorkflowOutputV1(
        schema_hash="A" * 64,
        cat_prop={"功能": ["遮阳"]},
        sale_prop={"颜色": ["彩虹渐变"]},
        sale_property_image_bindings=[
            SalePropertyImageBindingV1(
                property_label="颜色",
                value_text="彩虹渐变",
                image_label="SKU图1",
            )
        ],
    )
    workflow_input = _workflow_input(customizable_color=True)

    first = assemble_attribute_result(workflow_input, output)
    second = assemble_attribute_result(workflow_input, output)

    first_id = first.sale_properties["p-3216"].values[0].value
    assert isinstance(first_id, int)
    assert first_id < 0
    assert second.sale_properties["p-3216"].values[0].value == first_id
