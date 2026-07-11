"""根据标准化 Schema 生成供用户填写的属性与 SKU 草稿。"""

from __future__ import annotations

from collections.abc import Mapping

import yaml

from auto_listing.domain.marketplace import NormalizedSchema


def build_attribute_draft(schema: NormalizedSchema) -> dict[str, object]:
    """生成不包含任何推测值的普通属性、销售属性和 SKU 空白草稿。"""
    cat_prop = {
        prop.name: {
            "label": prop.label,
            "required": prop.required,
            "value": None,
            "text": None,
        }
        for prop in schema.item_properties
    }
    sale_prop = {
        prop.name: {
            "label": prop.label,
            "required": prop.required,
            "support_img": prop.support_img,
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


def dump_attribute_draft(draft: Mapping[str, object]) -> str:
    """把属性草稿序列化为带中文来源说明的 UTF-8 YAML 文本。"""
    yaml_text = yaml.safe_dump(
        dict(draft),
        allow_unicode=True,
        sort_keys=False,
    )
    return "# 本文件根据实时 1688 Schema 生成，用户填写后由程序校验。\n" + yaml_text
