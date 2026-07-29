"""验证内部商品草稿可导出为人工可读的 YAML 文件，以及人工编辑结果可以合法回写。"""

from datetime import UTC, datetime

import pytest

from auto_listing.domain.draft import (
    DraftAttribute,
    DraftCategory,
    DraftSaleProperty,
    DraftSaleValue,
    DraftSku,
    ProductDraft,
)
from auto_listing.domain.errors import DraftValidationError
from auto_listing.domain.marketplace import SchemaOption
from auto_listing.services.file_draft_service import (
    apply_editable_draft_document,
    build_editable_draft_document,
)


def test_build_editable_draft_document_uses_readable_labels_without_property_ids() -> None:
    """导出文件应展示中文业务字段，不能暴露内部属性 ID。"""
    now = datetime.now(UTC)
    draft = ProductDraft(
        job_id="TEST-001",
        category=DraftCategory(
            category_id=1829, name="成人帽", scene="popular", schema_hash="a" * 64
        ),
        selected_title="测试遮阳帽",
        attributes={
            "p-1398": DraftAttribute(
                name="p-1398",
                property_id=1398,
                label="货号",
                ui_type="input",
                field_type="string",
                required=True,
                value="13220",
                text="13220",
            )
        },
        sale_properties={
            "p-450": DraftSaleProperty(
                name="p-450",
                property_id=450,
                label="尺码",
                required=True,
                support_img=False,
                options=[SchemaOption(value=1, text="均码")],
                values=[DraftSaleValue(value=1, text="均码")],
            )
        },
        skus=[
            DraftSku(
                combination_key='p-450="1"',
                sale_values={"p-450": 1},
                price="19.90",
                stock=10,
                sku_code="HAT-01",
            )
        ],
        created_at=now,
        updated_at=now,
    )

    value = build_editable_draft_document(draft)

    assert value["标题"] == "测试遮阳帽"
    assert value["普通属性"]["货号"] == "13220"
    assert value["销售属性"]["尺码"] == ["均码"]
    assert value["SKU"][0]["组合"] == {"尺码": "均码"}
    assert len(value["SKU"][0]["组合标识"]) == 64
    assert value["图片素材"] == {"主图": [], "详情图": [], "SKU图": []}
    assert "p-450" not in str(value)


def test_apply_editable_draft_document_accepts_custom_text_when_options_empty() -> None:
    """Schema 未提供固定选项（自定义销售属性）时应接受人工填写的自由文本，与网页版行为一致。"""
    now = datetime.now(UTC)
    draft = ProductDraft(
        job_id="TEST-002",
        category=DraftCategory(category_id=1, name="保温杯", scene="popular", schema_hash="a" * 64),
        sale_properties={
            "p-3216": DraftSaleProperty(
                name="p-3216",
                property_id=3216,
                label="颜色",
                required=True,
                support_img=False,
            ),
        },
        created_at=now,
        updated_at=now,
    )
    document = {
        "销售属性": {"颜色": ["彩虹渐变"]},
        "SKU": [
            {
                "组合": {"颜色": "彩虹渐变"},
                "价格": "9.9",
                "库存": 5,
                "商家编码": "SKU-1",
            }
        ],
    }

    updated = apply_editable_draft_document(draft, document)

    assert updated.sale_properties["p-3216"].values == [
        DraftSaleValue(value="彩虹渐变", text="彩虹渐变")
    ]
    assert updated.skus[0].sale_values == {"p-3216": "彩虹渐变"}


def test_apply_editable_draft_document_rejects_unknown_text_when_options_present() -> None:
    """Schema 提供了固定选项时仍必须严格校验，不能接受选项之外的文本。"""
    now = datetime.now(UTC)
    draft = ProductDraft(
        job_id="TEST-002",
        category=DraftCategory(category_id=1, name="保温杯", scene="popular", schema_hash="a" * 64),
        sale_properties={
            "p-450": DraftSaleProperty(
                name="p-450",
                property_id=450,
                label="尺码",
                required=True,
                support_img=False,
                options=[SchemaOption(value=1, text="均码")],
            ),
        },
        created_at=now,
        updated_at=now,
    )
    document = {"销售属性": {"尺码": ["加大码"]}}

    with pytest.raises(DraftValidationError, match="没有选项"):
        apply_editable_draft_document(draft, document)


def test_apply_editable_draft_document_maps_multiple_checkbox_texts_to_values() -> None:
    """验证可编辑 YAML 的多选文本会回写为实时 Schema 的多个值。"""
    now = datetime.now(UTC)
    draft = ProductDraft(
        job_id="TEST-003",
        category=DraftCategory(category_id=1, name="保温杯", scene="popular", schema_hash="a" * 64),
        attributes={
            "p-1": DraftAttribute(
                name="p-1",
                property_id=1,
                label="功能",
                ui_type="checkbox",
                field_type="enum",
                required=False,
                options=[SchemaOption(value=1, text="遮阳"), SchemaOption(value=2, text="透气")],
            )
        },
        created_at=now,
        updated_at=now,
    )

    updated = apply_editable_draft_document(
        draft,
        {"普通属性": {"功能": "遮阳,透气"}, "SKU": []},
    )

    assert updated.attributes["p-1"].value == "1,2"
    assert updated.attributes["p-1"].text == "遮阳,透气"


def test_apply_editable_draft_document_binds_image_to_supported_sale_value() -> None:
    """颜色图应写入销售属性值，不能只留在 SKU 行。"""
    now = datetime.now(UTC)
    draft = ProductDraft(
        job_id="TEST-004",
        category=DraftCategory(category_id=1, name="帽子", scene="popular", schema_hash="a" * 64),
        sale_properties={
            "p-3216": DraftSaleProperty(
                name="p-3216",
                property_id=3216,
                label="颜色",
                required=True,
                support_img=True,
                customizable=True,
            )
        },
        created_at=now,
        updated_at=now,
    )

    updated = apply_editable_draft_document(
        draft,
        {
            "销售属性": {"颜色": ["彩虹渐变"]},
            "销售属性图片": {"颜色": {"彩虹渐变": "https://example.test/rainbow.png"}},
            "SKU": [
                {
                    "组合": {"颜色": "彩虹渐变"},
                    "价格": "9.9",
                    "库存": 5,
                    "商家编码": "SKU-1",
                }
            ],
        },
    )

    assert (
        updated.sale_properties["p-3216"].values[0].image_url == "https://example.test/rainbow.png"
    )


def test_apply_editable_draft_document_matches_reordered_skus_by_stable_identity() -> None:
    """SKU 行被人工调换顺序后，价格和编码仍必须绑定原组合，不能按位置串行。"""
    now = datetime.now(UTC)
    draft = ProductDraft(
        job_id="TEST-005",
        category=DraftCategory(category_id=1, name="帽子", scene="popular", schema_hash="a" * 64),
        sale_properties={
            "p-3216": DraftSaleProperty(
                name="p-3216",
                property_id=3216,
                label="颜色",
                required=True,
                support_img=False,
                options=[
                    SchemaOption(value="red", text="红色"),
                    SchemaOption(value="blue", text="蓝色"),
                ],
                values=[
                    DraftSaleValue(value="red", text="红色"),
                    DraftSaleValue(value="blue", text="蓝色"),
                ],
            )
        },
        skus=[
            DraftSku(
                combination_key='p-3216="red"',
                sale_values={"p-3216": "red"},
                price="10",
                stock=1,
                sku_code="RED",
            ),
            DraftSku(
                combination_key='p-3216="blue"',
                sale_values={"p-3216": "blue"},
                price="20",
                stock=2,
                sku_code="BLUE",
            ),
        ],
        created_at=now,
        updated_at=now,
    )
    document = build_editable_draft_document(draft)
    document["SKU"] = list(reversed(document["SKU"]))

    updated = apply_editable_draft_document(draft, document)

    by_value = {sku.sale_values["p-3216"]: sku for sku in updated.skus}
    assert by_value["red"].price == "10"
    assert by_value["red"].sku_code == "RED"
    assert by_value["blue"].price == "20"
    assert by_value["blue"].sku_code == "BLUE"


def test_apply_editable_draft_document_rejects_duplicate_sku_identity() -> None:
    """重复组合标识会遗漏另一组合，必须显式拒绝而不能继续发布。"""
    now = datetime.now(UTC)
    draft = ProductDraft(
        job_id="TEST-006",
        category=DraftCategory(category_id=1, name="帽子", scene="popular", schema_hash="a" * 64),
        sale_properties={
            "p-3216": DraftSaleProperty(
                name="p-3216",
                property_id=3216,
                label="颜色",
                required=True,
                support_img=False,
                options=[
                    SchemaOption(value="red", text="红色"),
                    SchemaOption(value="blue", text="蓝色"),
                ],
                values=[
                    DraftSaleValue(value="red", text="红色"),
                    DraftSaleValue(value="blue", text="蓝色"),
                ],
            )
        },
        skus=[
            DraftSku(
                combination_key='p-3216="red"',
                sale_values={"p-3216": "red"},
            ),
            DraftSku(
                combination_key='p-3216="blue"',
                sale_values={"p-3216": "blue"},
            ),
        ],
        created_at=now,
        updated_at=now,
    )
    document = build_editable_draft_document(draft)
    document["SKU"][1]["组合标识"] = document["SKU"][0]["组合标识"]

    with pytest.raises(DraftValidationError, match="重复"):
        apply_editable_draft_document(draft, document)
