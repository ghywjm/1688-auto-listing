"""验证内部商品草稿可导出为人工可读的 YAML 文件。"""

from datetime import UTC, datetime

from auto_listing.domain.draft import (
    DraftAttribute,
    DraftCategory,
    DraftSaleProperty,
    DraftSaleValue,
    DraftSku,
    ProductDraft,
)
from auto_listing.domain.marketplace import SchemaOption
from auto_listing.services.file_draft_service import build_editable_draft_document


def test_build_editable_draft_document_uses_readable_labels_without_property_ids() -> None:
    """导出文件应展示中文业务字段，不能暴露内部属性 ID。"""
    now = datetime.now(UTC)
    draft = ProductDraft(
        job_id="TEST-001",
        category=DraftCategory(category_id=1829, name="成人帽", scene="popular", schema_hash="a" * 64),
        selected_title="测试遮阳帽",
        attributes={"p-1398": DraftAttribute(name="p-1398", property_id=1398, label="货号", ui_type="input", field_type="string", required=True, value="13220", text="13220")},
        sale_properties={"p-450": DraftSaleProperty(name="p-450", property_id=450, label="尺码", required=True, support_img=False, options=[SchemaOption(value=1, text="均码")], values=[DraftSaleValue(value=1, text="均码")])},
        skus=[DraftSku(combination_key='p-450="1"', sale_values={"p-450": 1}, price="19.90", stock=10, sku_code="HAT-01")],
        created_at=now,
        updated_at=now,
    )

    value = build_editable_draft_document(draft)

    assert value["标题"] == "测试遮阳帽"
    assert value["普通属性"]["货号"] == "13220"
    assert value["销售属性"]["尺码"] == ["均码"]
    assert value["SKU"][0]["组合"] == {"尺码": "均码"}
    assert "p-450" not in str(value)
