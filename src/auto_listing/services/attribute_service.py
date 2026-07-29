"""根据标准化 Schema 生成供用户填写的属性与 SKU 草稿。"""

from __future__ import annotations

from collections.abc import Mapping

import yaml

from auto_listing.domain.marketplace import NormalizedSchema


def build_attribute_draft(schema: NormalizedSchema) -> dict[str, object]:
    """生成不包含选项明细和推测值的紧凑人工属性草稿。"""
    cat_prop = {
        prop.name: {
            "label": prop.label,
            "required": prop.required,
            "ui_type": prop.ui_type,
            "customizable": prop.customizable,
            "text": "",
        }
        for prop in schema.item_properties
    }
    sale_prop = {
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


def dump_attribute_draft(draft: Mapping[str, object]) -> str:
    """把属性草稿序列化为带中文来源说明的 UTF-8 YAML 文本。"""
    yaml_text = yaml.safe_dump(
        dict(draft),
        allow_unicode=True,
        sort_keys=False,
    )
    return (
        "# 本文件根据实时 1688 Schema 生成，供人工填写。\n"
        "# 普通属性只填写 text：下拉项填官方中文名称；多选项用英文逗号分隔。\n"
        "# 程序会用本次实时 Schema 自动反查并写入官方 value，切勿手填 value 或复制完整 options。\n"
        "# 完整实时选项仅保存在 schema.normalized.json，供程序校验和后续工作流使用。\n"
        + yaml_text
    )
