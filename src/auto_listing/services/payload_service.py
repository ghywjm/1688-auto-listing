"""将人工确认商品草稿、实时 Schema 和 1688 相册引用映射为发布参数。"""

from __future__ import annotations

from collections.abc import Mapping

from auto_listing.domain.draft import ProductDraft
from auto_listing.domain.marketplace import NormalizedSchema
from auto_listing.domain.payload import PublishPayload, UploadPlan, UploadedImageReference


def build_publish_payload(
    draft: ProductDraft,
    schema: NormalizedSchema,
    upload_plan: UploadPlan,
    references: Mapping[str, UploadedImageReference],
) -> PublishPayload:
    """构造不含认证数据的新版商品发布参数，要求所有图片已有相册引用。"""
    url_mapping = _album_url_mapping(upload_plan, references)
    sale_prop = _build_sale_properties(draft, url_mapping)
    form_values: dict[str, object] = {
        "title": draft.selected_title,
        "catProp": {
            name: {"value": attribute.value, "text": attribute.text}
            for name, attribute in draft.attributes.items()
            if attribute.value is not None
        },
        "saleProp": sale_prop,
        "skuTable": _build_sku_table(draft),
        "primaryPicture": {
            "imageList": [
                {"url": url_mapping[url]} for url in draft.images.main_images
            ]
        },
        "description": {
            "detailList": [
                {
                    "id": str(index),
                    "title": "图文详情",
                    "content": f'<p><img src="{url_mapping[url]}" /></p>',
                    "isRequired": True,
                }
                for index, url in enumerate(draft.images.detail_images)
            ]
        },
    }
    # 交易和物流是人工输入的动态 Schema 字段，保留原样但不覆盖标准核心组件。
    form_values.update(
        {key: value for key, value in draft.trade.items() if key not in form_values}
    )
    form_values.update(
        {key: value for key, value in draft.logistics.items() if key not in form_values}
    )
    return PublishPayload(
        cat_id=draft.category.category_id,
        scene=draft.category.scene,
        data_body={
            "global": {
                "systemParam": {
                    "catId": schema.category_id,
                    "contextPath": schema.context_path,
                }
            },
            "formValues": form_values,
        },
    )


def _album_url_mapping(
    upload_plan: UploadPlan,
    references: Mapping[str, UploadedImageReference],
) -> dict[str, str]:
    """按原始图片 URL 建立相册 URL 映射，缺少任何引用即停止生成。"""
    mapping: dict[str, str] = {}
    for entry in upload_plan.entries:
        reference = references.get(entry.sha256)
        if reference is None:
            raise ValueError(f"图片尚未上传到 1688 相册：{entry.source_url}")
        mapping[entry.source_url] = reference.image_url
    return mapping


def _build_sale_properties(
    draft: ProductDraft, url_mapping: Mapping[str, str]
) -> dict[str, list[dict[str, object]]]:
    """将销售属性值转换为发布结构，并仅对已绑定图片的值写入相册 URL。"""
    result: dict[str, list[dict[str, object]]] = {}
    for name, prop in draft.sale_properties.items():
        values: list[dict[str, object]] = []
        for value in prop.values:
            item: dict[str, object] = {"value": value.value, "text": value.text}
            if value.image_url:
                item["imgUrl"] = url_mapping[value.image_url]
            values.append(item)
        result[name] = values
    return result


def _build_sku_table(draft: ProductDraft) -> list[dict[str, object]]:
    """按草稿销售属性顺序构造每个 SKU 的属性、价格、库存和编码。"""
    table: list[dict[str, object]] = []
    for sku in draft.skus:
        sku_props: list[dict[str, object]] = []
        for name, value in sku.sale_values.items():
            property_rule = draft.sale_properties[name]
            selected = next(
                option for option in property_rule.values if option.value == value
            )
            sku_props.append(
                {
                    "id": property_rule.property_id,
                    "name": name,
                    "label": property_rule.label,
                    "value": selected.value,
                    "text": selected.text,
                }
            )
        table.append(
            {
                "sku_props": sku_props,
                "sku_price": sku.price,
                "sku_amountOnSale": sku.stock,
                "sku_cargoNumber": sku.sku_code,
                "sku_status": 1,
            }
        )
    return table
