"""根据标准化 Schema 生成属性工作流可消费的紧凑字段表。"""

from __future__ import annotations

from auto_listing.domain.marketplace import NormalizedSchema


def build_attribute_draft(schema: NormalizedSchema) -> dict[str, object]:
    """生成不包含选项明细和推测值的紧凑属性字段表。"""
    cat_prop: dict[str, object] = {
        prop.name: {
            "label": prop.label,
            "required": prop.required,
            "ui_type": prop.ui_type,
            "customizable": prop.customizable,
            "text": "",
        }
        for prop in schema.item_properties
    }
    sale_prop: dict[str, object] = {
        prop.name: {
            "label": prop.label,
            "required": prop.required,
            "support_img": prop.support_img,
            "customizable": prop.customizable,
            "max_items": prop.max_items,
            "values": [],
        }
        for prop in schema.sale_properties
    }
    return {
        "schema_hash": schema.schema_hash,
        "category_id": schema.category_id,
        "scene": schema.scene,
        "cat_prop": cat_prop,
        "sale_prop": sale_prop,
        "sku_table": [],
    }
