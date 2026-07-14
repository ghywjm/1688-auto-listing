"""将内部商品草稿转换为适合人工在编辑器中填写的可读 YAML 文档。"""

from __future__ import annotations

from auto_listing.domain.draft import ProductDraft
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
        "SKU": [
            {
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


def apply_editable_draft_document(
    draft: ProductDraft, document: object
) -> ProductDraft:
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
        option = next((item for item in attribute.options if item.text == text), None)
        attributes[name] = attribute.model_copy(update={"value": option.value if option else text, "text": str(text)})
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
            if option is None:
                raise DraftValidationError(f"销售属性“{label}”没有选项：{text}")
            from auto_listing.domain.draft import DraftSaleValue

            selected.append(DraftSaleValue(value=option.value, text=option.text))
        sale_properties[name] = prop.model_copy(update={"values": selected})
    from auto_listing.services.sku_service import generate_skus

    generated = generate_skus(sale_properties, draft.skus)
    sku_values = document.get("SKU", [])
    if not isinstance(sku_values, list) or len(sku_values) != len(generated):
        raise DraftValidationError("SKU 行数必须与销售属性组合数量一致")
    updated_skus = []
    for generated_sku, value in zip(generated, sku_values, strict=True):
        if not isinstance(value, dict):
            raise DraftValidationError("SKU 每一行必须是对象")
        updated_skus.append(generated_sku.model_copy(update={
            "price": str(value.get("价格", "")) or None,
            "stock": value.get("库存"),
            "sku_code": str(value.get("商家编码", "")),
            "image_url": str(value.get("SKU图片", "")) or None,
        }))
    return draft.model_copy(update={
        "selected_title": title,
        "attributes": attributes,
        "sale_properties": sale_properties,
        "skus": updated_skus,
        "trade": _mapping(document.get("交易", {}), "交易"),
        "logistics": _mapping(document.get("物流", {}), "物流"),
        "confirmed": False,
    })


def _mapping(value: object, label: str) -> dict[str, object]:
    """校验可读 YAML 中的映射区块并转换为普通字典。"""
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise DraftValidationError(f"{label} 必须是对象")
    return dict(value)
