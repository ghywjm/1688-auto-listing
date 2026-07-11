"""根据已选销售属性生成稳定 SKU 笛卡尔积并保留人工商业字段。"""

from __future__ import annotations

import json
from itertools import product

from auto_listing.domain.draft import DraftSaleProperty, DraftSaleValue, DraftSku


def generate_skus(
    sale_properties: dict[str, DraftSaleProperty],
    existing: list[DraftSku],
) -> list[DraftSku]:
    """生成销售属性组合，相同组合复用原价格、库存、编码和图片。"""
    ordered = sorted(sale_properties.values(), key=lambda prop: prop.property_id)
    if not ordered:
        return []
    if any(prop.required and not prop.values for prop in ordered):
        return []
    active = [prop for prop in ordered if prop.values]
    if not active:
        return []

    existing_by_key = {sku.combination_key: sku for sku in existing}
    generated: list[DraftSku] = []
    for selected_values in product(*(prop.values for prop in active)):
        sale_values = {
            prop.name: selected.value
            for prop, selected in zip(active, selected_values, strict=True)
        }
        key = _combination_key(active, selected_values)
        previous = existing_by_key.get(key)
        if previous is not None:
            generated.append(previous)
            continue
        generated.append(
            DraftSku(
                combination_key=key,
                sale_values=sale_values,
            )
        )
    return generated


def _combination_key(
    properties: list[DraftSaleProperty],
    values: tuple[DraftSaleValue, ...],
) -> str:
    """使用属性名和规范 JSON 值构造与显示文本无关的稳定组合键。"""
    parts = [
        f"{prop.name}={json.dumps(value.value, ensure_ascii=False, sort_keys=True)}"
        for prop, value in zip(properties, values, strict=True)
    ]
    return "|".join(parts)
