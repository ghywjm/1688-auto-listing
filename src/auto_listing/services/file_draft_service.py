"""将内部商品草稿转换为适合人工在编辑器中填写的可读 YAML 文档。"""

from __future__ import annotations

import hashlib
import json

from auto_listing.domain.draft import (
    DraftSaleProperty,
    DraftSaleValue,
    DraftSku,
    ProductDraft,
)
from auto_listing.domain.errors import DraftValidationError


def build_editable_draft_document(draft: ProductDraft) -> dict[str, object]:
    """导出不含内部属性 ID 的标题、属性、SKU、交易和物流编辑文档。"""
    sale_labels = {name: item.label for name, item in draft.sale_properties.items()}
    sale_value_texts = {
        name: {str(value.value): value.text for value in item.values}
        for name, item in draft.sale_properties.items()
    }
    return {
        "任务": draft.job_id,
        "类目": {"名称": draft.category.name, "类目ID": draft.category.category_id},
        "标题": draft.selected_title,
        "普通属性": {name.label: name.text for name in draft.attributes.values()},
        "销售属性": {
            item.label: [value.text for value in item.values]
            for item in draft.sale_properties.values()
        },
        # SKU 图是“销售属性值”的图片，而不是 SKU 行本身的字段。单独导出这个
        # 区块，避免用户填写了 SKU图片 后发布参数仍然缺少 saleProp[].imgUrl。
        "销售属性图片": {
            item.label: {value.text: value.image_url or "" for value in item.values}
            for item in draft.sale_properties.values()
            if item.support_img
        },
        # 仅供人工从中复制 URL；apply 时不读取，不会改变图片分组。
        "图片素材": {
            "主图": draft.images.main_images,
            "详情图": draft.images.detail_images,
            "SKU图": draft.images.sku_images,
        },
        "SKU": [
            {
                "组合标识": _sku_identity(sku.combination_key),
                "组合": {
                    sale_labels[name]: sale_value_texts[name].get(str(value), str(value))
                    for name, value in sku.sale_values.items()
                },
                "价格": sku.price or "",
                "库存": sku.stock,
                "商家编码": sku.sku_code,
                "SKU图片": sku.image_url or "",
            }
            for sku in draft.skus
        ],
        "交易": draft.trade,
        "物流": draft.logistics,
    }


def apply_editable_draft_document(draft: ProductDraft, document: object) -> ProductDraft:
    """将人工编辑的可读 YAML 映射回内部草稿并校验字段名称和值。"""
    if not isinstance(document, dict):
        raise DraftValidationError("product_draft.yaml 必须是对象")
    title = str(document.get("标题", draft.selected_title)).strip()
    attributes = dict(draft.attributes)
    labels = {item.label: name for name, item in attributes.items()}
    for label, text in _mapping(document.get("普通属性", {}), "普通属性").items():
        name = labels.get(label)
        if name is None:
            raise DraftValidationError(f"普通属性不存在：{label}")
        attribute = attributes[name]
        if attribute.ui_type == "checkbox":
            texts = _multiple_texts(text)
            options = [
                next((item for item in attribute.options if item.text == item_text), None)
                for item_text in texts
            ]
            if all(options):
                attributes[name] = attribute.model_copy(
                    update={
                        "value": ",".join(str(item.value) for item in options if item is not None),
                        "text": ",".join(texts),
                    }
                )
            else:
                attributes[name] = attribute.model_copy(
                    update={"value": ",".join(texts), "text": ",".join(texts)}
                )
            continue
        option = next((item for item in attribute.options if item.text == text), None)
        attributes[name] = attribute.model_copy(
            update={"value": option.value if option else text, "text": str(text)}
        )
    sale_properties = dict(draft.sale_properties)
    sale_labels = {item.label: name for name, item in sale_properties.items()}
    selections = _mapping(document.get("销售属性", {}), "销售属性")
    for label, values in selections.items():
        name = sale_labels.get(label)
        if name is None or not isinstance(values, list):
            raise DraftValidationError(f"销售属性填写不合法：{label}")
        prop = sale_properties[name]
        selected = []
        for text in values:
            option = next((item for item in prop.options if item.text == text), None)
            if option is not None:
                selected.append(DraftSaleValue(value=option.value, text=option.text))
            elif prop.options and not prop.customizable:
                raise DraftValidationError([f"销售属性“{label}”没有选项：{text}"])
            else:
                # 与网页版 draft_workflow.update_sale_properties 一致：Schema 未提供固定
                # options（自定义属性）时，直接接受人工填写的文本作为值。
                selected.append(DraftSaleValue(value=text, text=text))
        sale_properties[name] = prop.model_copy(update={"values": selected})

    image_selections = _mapping(document.get("销售属性图片", {}), "销售属性图片")
    image_labels = {item.label: name for name, item in sale_properties.items() if item.support_img}
    for label, values in image_selections.items():
        name = image_labels.get(label)
        if name is None or not isinstance(values, dict):
            raise DraftValidationError(f"销售属性图片填写不合法：{label}")
        prop = sale_properties[name]
        images = {str(text): str(url).strip() for text, url in values.items()}
        unknown = set(images) - {value.text for value in prop.values}
        if unknown:
            raise DraftValidationError(
                f"销售属性图片“{label}”包含未选择的属性值：{', '.join(sorted(unknown))}"
            )
        sale_properties[name] = prop.model_copy(
            update={
                "values": [
                    value.model_copy(update={"image_url": images.get(value.text) or None})
                    for value in prop.values
                ]
            }
        )
    from auto_listing.services.sku_service import generate_skus

    generated = generate_skus(sale_properties, draft.skus)
    sku_values = document.get("SKU", [])
    if not isinstance(sku_values, list) or len(sku_values) != len(generated):
        raise DraftValidationError(["SKU 行数必须与销售属性组合数量一致"])
    expected_by_identity = {_sku_identity(sku.combination_key): sku for sku in generated}
    expected_by_display = {
        _display_identity(_display_combination(sku, sale_properties)): sku for sku in generated
    }
    values_by_key: dict[str, dict[str, object]] = {}
    for value in sku_values:
        if not isinstance(value, dict):
            raise DraftValidationError(["SKU 每一行必须是对象"])
        raw_identity = value.get("组合标识")
        generated_sku = None
        if isinstance(raw_identity, str) and raw_identity.strip():
            generated_sku = expected_by_identity.get(raw_identity.strip())
        elif isinstance(value.get("组合"), dict):
            generated_sku = expected_by_display.get(_display_identity(value["组合"]))
        if generated_sku is None:
            raise DraftValidationError(["SKU 行包含未知或已失效的组合标识"])
        if generated_sku.combination_key in values_by_key:
            raise DraftValidationError(["SKU 行包含重复的组合标识"])
        values_by_key[generated_sku.combination_key] = value
    if set(values_by_key) != {sku.combination_key for sku in generated}:
        raise DraftValidationError(["SKU 行必须完整覆盖全部销售属性组合"])
    updated_skus = []
    for generated_sku in generated:
        value = values_by_key[generated_sku.combination_key]
        updated_skus.append(
            generated_sku.model_copy(
                update={
                    "price": str(value.get("价格", "")) or None,
                    "stock": value.get("库存"),
                    "sku_code": str(value.get("商家编码", "")),
                    "image_url": str(value.get("SKU图片", "")) or None,
                }
            )
        )
    return draft.model_copy(
        update={
            "selected_title": title,
            "attributes": attributes,
            "sale_properties": sale_properties,
            "skus": updated_skus,
            "trade": _mapping(document.get("交易", {}), "交易"),
            "logistics": _mapping(document.get("物流", {}), "物流"),
            "confirmed": False,
        }
    )


def _mapping(value: object, label: str) -> dict[str, object]:
    """校验可读 YAML 中的映射区块并转换为普通字典。"""
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise DraftValidationError(f"{label} 必须是对象")
    return dict(value)


def _multiple_texts(value: object) -> list[str]:
    """把 YAML 的多选文本统一拆为去空白的展示值列表。"""
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    return [item.strip() for item in str(value).split(",") if item.strip()]


def _sku_identity(combination_key: str) -> str:
    """把内部组合键转换为不泄露属性 ID 的稳定行标识。"""
    return hashlib.sha256(combination_key.encode("utf-8")).hexdigest()


def _display_combination(
    sku: DraftSku,
    sale_properties: dict[str, DraftSaleProperty],
) -> dict[str, str]:
    """按销售属性展示名构造可读且可唯一匹配的组合。"""
    result: dict[str, str] = {}
    for name, raw_value in sku.sale_values.items():
        prop = sale_properties[name]
        selected = next(
            (value for value in prop.values if value.value == raw_value),
            None,
        )
        result[prop.label] = selected.text if selected is not None else str(raw_value)
    return result


def _display_identity(value: object) -> str:
    """规范化展示组合，使 YAML 键顺序不影响 SKU 匹配。"""
    if not isinstance(value, dict):
        return ""
    normalized = {str(key): str(item) for key, item in value.items()}
    return json.dumps(normalized, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
