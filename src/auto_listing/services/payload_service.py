"""将自动确认商品草稿、实时 Schema 和 1688 相册引用映射为发布参数。"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from copy import deepcopy
from html import escape

from auto_listing.domain.draft import DraftPricingMode, ProductDraft
from auto_listing.domain.marketplace import NormalizedSchema
from auto_listing.domain.payload import (
    PublishPayload,
    UploadPlan,
    UploadedImageReference,
)
from auto_listing.services.pricing_sku_compatibility import (
    PricingSkuCompatibilityProtocol,
)
from auto_listing.services.scheduled_sale_contract import normalize_cbu_shelf_time
from auto_listing.services.custom_delivery_service import build_buyer_protection_value
from auto_listing.services.schema_service import category_property_visibility


def build_publish_payload(
    draft: ProductDraft,
    schema: NormalizedSchema,
    upload_plan: UploadPlan,
    references: Mapping[str, UploadedImageReference],
    raw_schema: Mapping[str, object] | None = None,
    buyer_protection_service_codes: list[str] | None = None,
    custom_delivery_service_code: str | None = None,
    main_video_id: int | None = None,
    intro_video_id: int | None = None,
) -> PublishPayload:
    """构造不含认证数据的新版商品发布参数，要求所有图片已有相册引用。"""
    PricingSkuCompatibilityProtocol().validate(draft)
    url_mapping = _album_url_mapping(upload_plan, references)
    sale_values = _resolve_sale_values(draft)
    sale_prop = _build_sale_properties(draft, url_mapping, sale_values)
    data = (raw_schema or {}).get("data", {})
    description = data.get("description", {}).get("fields", {}).get("value") or {}
    advanced = (description.get("advancedDetail") or {}) if isinstance(description, Mapping) else {}
    form_values: dict[str, object] = {
        "title": draft.selected_title,
        "catProp": _build_category_properties(draft, schema),
        "saleProp": sale_prop,
        "primaryPicture": {
            "imageList": [{"url": url_mapping[url]} for url in draft.images.main_images]
        },
        "description": _build_description(
            draft, url_mapping, upload_plan.detail_prefix_urls, advanced.get("id")
        ),
    }
    if buyer_protection_service_codes:
        # 官方发布接口 buyerProtection 提交结构为扁平服务码数组（spsCode），
        # 与 schema 里 cbubuyerprotection 组件展示用的 hasProtect/stockOffer
        # 等账号能力标志完全不同，因此单独构造，不走通用动态组件映射。
        form_values["buyerProtection"] = build_buyer_protection_value(
            buyer_protection_service_codes,
            custom_delivery_service_code=(
                custom_delivery_service_code
                if draft.customization is not None and draft.customization.enabled
                else None
            ),
        )
    if main_video_id is not None or intro_video_id is not None:
        form_values["primaryVideo"] = {
            "mainVideoId": str(main_video_id) if main_video_id else "",
            "introVideoId": str(intro_video_id) if intro_video_id else "",
        }
    form_values.update(_build_dynamic_components(draft, schema, raw_schema))
    form_values.update(_build_pricing_values(draft, sale_values))
    form_values.update(_build_logistics_weight_values(draft, form_values, sale_values, url_mapping))
    raw_global = raw_schema.get("global") if isinstance(raw_schema, Mapping) else None
    global_values = deepcopy(dict(raw_global)) if isinstance(raw_global, Mapping) else {}
    system_param = global_values.get("systemParam")
    if not isinstance(system_param, dict):
        system_param = {}
        global_values["systemParam"] = system_param
    system_param["catId"] = schema.category_id
    system_param.setdefault("contextPath", schema.context_path)
    return PublishPayload(
        cat_id=draft.category.category_id,
        scene=draft.category.scene,
        data_body={
            "global": global_values,
            "formValues": form_values,
        },
    )


def _build_description(
    draft: ProductDraft,
    url_mapping: Mapping[str, str],
    prefix_urls: tuple[str, ...] = (),
    advanced_id: str | None = None,
) -> dict[str, object]:
    """图文正文和新版编辑器模块使用同一有序图片列表。"""
    urls = [_absolute_detail_image_url(url) for url in prefix_urls]
    prefix = "".join(f'<p><img src="{escape(url)}" /></p>' for url in urls)
    if (
        draft.intelligent_detail
        and draft.intelligent_detail.status == "completed"
        and draft.intelligent_detail.render_mode == "intelligent"
        and draft.intelligent_detail.page_content
    ):
        # 使用智能详情页的HTML内容
        return {
            "detailList": [
                {
                    "id": "0",
                    "title": "商品详情",
                    "content": prefix + draft.intelligent_detail.page_content,
                    "isRequired": True,
                }
            ]
        }
    urls.extend(_absolute_detail_image_url(url_mapping[url]) for url in draft.images.detail_images)
    content = "".join(f'<p><img src="{escape(url)}" /></p>' for url in urls)
    result: dict[str, object] = {
        "detailList": [{"id": "0", "title": "图文详情", "content": content, "isRequired": True}]
    }
    if advanced_id and urls:
        if len(urls) > 50:
            raise ValueError("新版图文详情最多容纳 50 个模块，请减少商品详情图")
        modules = []
        for index, url in enumerate(urls, 1):
            inner = (
                '<!doctype html><html data-logical-width="1024" lang="zh-CN">'
                '<head><meta charset="utf-8"><style>body{margin:0}'
                'img{display:block;width:100%;height:auto}</style></head>'
                '<body><section class="detail-page" data-role="detail-page">'
                '<div class="layer image-layer c000" data-component-index="0">'
                '<img class="editable-image" data-edit-id="image_001" data-edit-type="image" '
                'data-role="product-image" data-source-id="source_001" '
                f'src="{escape(url)}" alt="图片组件"></div></section></body></html>'
            )
            modules.append(
                f'<section data-module-id="{index}" data-module-name="图片" data-module-type="basic">'
                f'<iframe srcdoc="{escape(inner)}" style="width:100%;border:0"></iframe></section>'
            )
        result["advancedDetail"] = {
            "id": advanced_id,
            "contentUrl": None,
            "content": '<!doctype html><html><head><meta charset="utf-8"></head>'
            '<body data-ai-detail-version="1.0">' + "".join(modules) + "</body></html>",
        }
    return result


def _build_category_properties(draft: ProductDraft, schema: NormalizedSchema) -> dict[str, object]:
    """构造与新版商品发布接口示例一致的 catProp 容器。"""
    # 官方 alibaba.new.product.add 文档的 dataBody 示例固定带有这两个
    # 容器字段。即使当前没有自定义属性，也不能把它们省略。
    result: dict[str, object] = {
        "custom": [item.model_dump() for item in draft.custom_attributes], "spuId": None
    }
    visible = category_property_visibility(
        schema, {name: value.text for name, value in draft.attributes.items()}
    )
    for name, attribute in draft.attributes.items():
        if attribute.value is None or not visible.get(name, True):
            continue
        if attribute.ui_type.lower() == "checkbox":
            values = _split_multi_value(attribute.value)
            coerced_values = [_coerce_option_value(item, attribute.options) for item in values]
            text_values = _split_multi_value(attribute.text) if attribute.text is not None else []
            if len(coerced_values) == 1:
                result[name] = {
                    "value": coerced_values[0],
                    "text": text_values[0] if text_values else attribute.text,
                }
            else:
                # 官方文档里 catProp 的多值示例只出现在 saleProp 里(数组套
                # 对象);把多值塞进单个 {"value": [...]} 会被判定为
                # CHK_BASIC_ONEOF。每个取值必须拆成独立对象提交。
                result[name] = [
                    {
                        "value": value,
                        "text": text_values[index] if index < len(text_values) else None,
                    }
                    for index, value in enumerate(coerced_values)
                ]
        else:
            result[name] = {"value": attribute.value, "text": attribute.text}
    return result


def _build_dynamic_components(
    draft: ProductDraft,
    schema: NormalizedSchema,
    raw_schema: Mapping[str, object] | None,
) -> dict[str, object]:
    """按实时 Schema 将工作流填写的交易/物流字段映射为 1688 组件 ID。"""
    if raw_schema is None:
        return _legacy_dynamic_components(draft)
    raw_data = raw_schema.get("data")
    if not isinstance(raw_data, Mapping):
        return _legacy_dynamic_components(draft)

    terms: dict[str, object] = {**draft.trade, **draft.logistics}
    result: dict[str, object] = {}
    for component_id in schema.active_component_ids:
        if component_id in _CORE_FORM_VALUE_KEYS | _NON_SUBMITTABLE_COMPONENT_IDS:
            continue
        raw_component = raw_data.get(component_id)
        if not isinstance(raw_component, Mapping):
            continue
        fields = raw_component.get("fields")
        if not isinstance(fields, Mapping):
            continue
        label = str(fields.get("label") or component_id)
        selected = _select_dynamic_term(component_id, label, terms)
        if _is_empty_dynamic_value(selected):
            continue
        result[component_id] = _resolve_component_value(component_id, fields, selected)
    return result


def _is_empty_dynamic_value(value: object) -> bool:
    """不提交空控件值，避免 getSubSchema 接收无效业务数据。"""
    return value is None or value == "" or value == [] or value == {}


def _legacy_dynamic_components(draft: ProductDraft) -> dict[str, object]:
    """兼容没有原始 Schema 的单元测试和旧产物。"""
    result: dict[str, object] = {key: value for key, value in draft.trade.items()}
    result.update({key: value for key, value in draft.logistics.items()})
    return result


def _select_dynamic_term(
    component_id: str, label: str, terms: Mapping[str, object]
) -> object | None:
    """使用组件 ID、实时标签或兼容别名找到工作流填写值。"""
    for key in (component_id, label):
        if key in terms:
            return terms[key]
    return None


def _resolve_component_value(
    component_id: str,
    fields: Mapping[str, object],
    selected: object,
) -> object:
    """依据组件的实时类型、默认结构和选项解析提交值。"""
    ui_type = str(fields.get("uiType") or "").lower()
    default_value = fields.get("value")
    if ui_type == "cbu_supply_type" and isinstance(selected, list):
        return selected
    if ui_type == "cbushelftime":
        return normalize_cbu_shelf_time(selected, fields)
    if ui_type == "cbucheckbox":
        # 多选复选框提交数组，单选提交单个值；selected 可能是 Mapping{"value":...} 或直接值
        # API 要求返回 [{value, text}, ...] 格式
        multiple = bool(fields.get("multiple"))
        raw_val = selected.get("value") if isinstance(selected, Mapping) else selected
        if isinstance(raw_val, list):
            values = raw_val
        else:
            values = [raw_val] if raw_val is not None else []
        matched = [
            _match_data_source_object(fields.get("dataSource"), v) or {"value": v, "text": str(v)}
            for v in values
        ]
        return matched if multiple else (matched[0] if matched else None)
    if ui_type == "cbu_freight" and isinstance(default_value, Mapping):
        resolved = deepcopy(dict(default_value))
        if isinstance(selected, Mapping):
            freight_id = selected.get("freightId")
            if freight_id is not None:
                resolved["freightId"] = freight_id
        else:
            option_value = _match_data_source_value(fields.get("dataSource"), selected)
            if option_value is not None:
                resolved["freightId"] = option_value
        return resolved
    if isinstance(selected, Mapping):
        return dict(selected)
    if ui_type == "cbu_begin_amount":
        return _coerce_number(selected)
    if ui_type == "cbu_unit":
        return {"unit": str(selected)}
    option_value = _match_data_source_value(fields.get("dataSource"), selected)
    if isinstance(default_value, Mapping) and "value" in default_value:
        resolved = deepcopy(dict(default_value))
        resolved["value"] = option_value if option_value is not None else selected
        return resolved
    if option_value is not None:
        return {"value": option_value}
    if isinstance(default_value, Mapping):
        return dict(default_value)
    return selected


def _match_data_source_value(data_source: object, selected: object) -> object | None:
    """将工作流填写的文本或值匹配到实时 dataSource 选项。"""
    if not isinstance(data_source, list):
        return None
    selected_text = str(selected).strip()
    partial_matches: list[object] = []
    for option in data_source:
        if not isinstance(option, Mapping) or "value" not in option:
            continue
        option_text = str(option.get("text") or "").strip()
        if option_text == selected_text or str(option["value"]) == selected_text:
            return option["value"]
        if selected_text and (
            option_text.startswith(selected_text) or selected_text in option_text
        ):
            partial_matches.append(option["value"])
    if len(partial_matches) == 1:
        return partial_matches[0]
    return None


def _match_data_source_object(data_source: object, selected: object) -> dict | None:
    """将工作流填写的文本或值匹配到实时 dataSource 选项，返回完整的 {value, text} 对象。"""
    if not isinstance(data_source, list):
        return None
    selected_text = str(selected).strip()
    for option in data_source:
        if not isinstance(option, Mapping) or "value" not in option:
            continue
        option_text = str(option.get("text") or "").strip()
        if option_text == selected_text or str(option["value"]) == selected_text:
            return {"value": option["value"], "text": option.get("text", str(option["value"]))}
    return None


def _split_multi_value(value: object) -> list[str]:
    """将数组或逗号分隔值规范为多选文本列表。"""
    if isinstance(value, str):
        return [item.strip() for item in value.split(",") if item.strip()]
    if isinstance(value, Iterable) and not isinstance(value, (str, bytes, Mapping)):
        return [str(item).strip() for item in value if str(item).strip()]
    return [str(value).strip()]


def _coerce_option_value(value: str, options: Iterable[object]) -> object:
    """按 Schema 选项标准化单个枚举值。"""
    for option in options:
        option_value = getattr(option, "value", None)
        if str(option_value) == value:
            # 1688 的枚举值既可能是数字也可能是字符串；必须保留实时
            # Schema 的原始类型，不能把数值 ID 强制转成字符串。
            return option_value
    return value


def _coerce_number(value: object) -> object:
    """在 Schema 需要数字时转换纯数字文本。"""
    if isinstance(value, str) and value.isdigit():
        return int(value)
    return value


def _build_logistics_weight_values(
    draft: ProductDraft,
    form_values: Mapping[str, object],
    sale_values: Mapping[tuple[str, str], object],
    url_mapping: Mapping[str, str],
) -> dict[str, object]:
    """优先按逐 SKU 最终打包重尺构造官方物流结构。"""
    sku_specs = _sku_logistics_specs(draft)
    if sku_specs is None:
        legacy_specs = _logistics_specs(form_values)
        if legacy_specs is None:
            return {}
        sku_specs = [legacy_specs for _ in draft.skus]
    if not sku_specs:
        return {}
    raw_official = form_values.get("officialLogistics")
    official = dict(raw_official) if isinstance(raw_official, Mapping) else {}
    # Schema 默认值是 {"showLogisticsCategory": "item"}，但我们只填充了
    # 逐 SKU 的 skuInfo（无商品级 weight/length/width/height），若不改成
    # "sku" 会导致 1688 按“item”规则校验缺失字段，报
    # CHK_LOGISTICS_ITEM_NUM_ERROR。
    official["showLogisticsCategory"] = "sku"
    official["skuInfo"] = [
        {
            "length": specs["length"],
            "width": specs["width"],
            "height": specs["height"],
            "weight": specs["weight"],
            "volume": specs["length"] * specs["width"] * specs["height"],
            "sku_props": _official_logistics_sku_props(draft, sku, sale_values),
        }
        for sku, specs in zip(draft.skus, sku_specs, strict=True)
    ]
    if draft.measurement:
        index = [sku.combination_key for sku in draft.skus].index(draft.measurement.sku_key)
        weight, dimensions = draft.measurement.paths
        official["measuredImageVerify"] = True
        official["skuInfo"][index].update(
            weightMeasureImageUrl=_absolute_detail_image_url(url_mapping[weight]),
            dimensionMeasureImageUrl=_absolute_detail_image_url(url_mapping[dimensions]),
        )
    maximum = {
        key: max(specs[key] for specs in sku_specs)
        for key in ("weight", "length", "width", "height")
    }
    return {
        "weight": maximum["weight"] / 1000,
        "suttleWeight": maximum["weight"] / 1000,
        "volume": {
            "length": maximum["length"],
            "width": maximum["width"],
            "height": maximum["height"],
        },
        "officialLogistics": official,
    }


def _sku_logistics_specs(
    draft: ProductDraft,
) -> list[dict[str, int | float]] | None:
    """读取每个 SKU 的最终打包重尺，全空时交给旧草稿兼容逻辑。"""
    fields = ("weight_g", "length_cm", "width_cm", "height_cm")
    if not draft.skus or not any(
        getattr(sku, field) is not None for sku in draft.skus for field in fields
    ):
        return None
    return [
        {
            "weight": _measurement_number(sku.weight_g),
            "length": _measurement_number(sku.length_cm),
            "width": _measurement_number(sku.width_cm),
            "height": _measurement_number(sku.height_cm),
        }
        for sku in draft.skus
    ]


def _measurement_number(value: object) -> int | float:
    """把 Decimal 等件重尺转换为保持小数精度的 JSON 数字。"""
    try:
        number = float(str(value))
    except (TypeError, ValueError):
        return 0
    return int(number) if number.is_integer() else number


def _logistics_specs(form_values: Mapping[str, object]) -> dict[str, int | float] | None:
    """读取草稿中的重量与长宽高，任一缺失时不猜测。"""
    raw = form_values.get("officialLogistics")
    if not isinstance(raw, Mapping):
        return None
    keys = ("weight", "length", "width", "height")
    if any(raw.get(key) in (None, "") for key in keys):
        return None
    return {key: _measurement_number(raw[key]) for key in keys}


def _build_pricing_values(
    draft: ProductDraft,
    sale_values: Mapping[tuple[str, str], object],
) -> dict[str, object]:
    """按草稿报价模式构造 skuTable 和报价参数。

    数量报价模式下同时生成 skuTable 和 priceRange，模拟 1688 后台操作流程：
    先按规格报价生成 SKU table，再切换到数量报价设置三档价。
    """
    if draft.pricing.mode is DraftPricingMode.QUANTITY:
        return {
            "quotationType": {"value": 2},
            "priceRange": [
                {
                    "pricerange_beginAmount": item.begin_amount,
                    "pricerange_price": format(item.unit_price, ".4f"),
                }
                for item in draft.pricing.quantity_ranges
            ],
            "skuTable": _build_sku_table(draft, sale_values),
            "totalSales": draft.pricing.total_sales,
        }
    return {
        "quotationType": {"value": 1},
        "skuTable": _build_sku_table(draft, sale_values),
    }


def _official_logistics_sku_props(
    draft: ProductDraft,
    sku: object,
    sale_values: Mapping[tuple[str, str], object],
) -> list[dict[str, object]]:
    """构造件重尺每个 SKU 的销售属性引用。"""
    result: list[dict[str, object]] = []
    assert hasattr(sku, "sale_values")
    for name, value in sku.sale_values.items():
        property_rule = draft.sale_properties[name]
        result.append(
            {
                "id": property_rule.property_id,
                "name": name,
                "value": sale_values[(name, str(value))],
            }
        )
    return result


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


def _absolute_detail_image_url(url: str) -> str:
    """把相册相对 URL 标准化为详情 HTML 可持久化的 HTTPS URL。"""
    if url.startswith(("https://", "http://")):
        return url
    if url.startswith("//"):
        return f"https:{url}"
    return f"https://cbu01.alicdn.com/{url.lstrip('/')}"


def _build_sale_properties(
    draft: ProductDraft,
    url_mapping: Mapping[str, str],
    sale_values: Mapping[tuple[str, str], object],
) -> dict[str, list[dict[str, object]]]:
    """将销售属性值转换为发布结构，并仅对已绑定图片的值写入相册 URL。"""
    result: dict[str, list[dict[str, object]]] = {}
    for name, prop in draft.sale_properties.items():
        values: list[dict[str, object]] = []
        for value in prop.values:
            resolved = sale_values[(name, str(value.value))]
            item: dict[str, object] = {"value": resolved, "text": value.text}
            if resolved != value.value:
                item["custom"] = True
            if value.image_url:
                item["imgUrl"] = url_mapping[value.image_url]
            values.append(item)
        result[name] = values
    return result


def _build_sku_table(
    draft: ProductDraft,
    sale_values: Mapping[tuple[str, str], object],
) -> list[dict[str, object]]:
    """按草稿销售属性顺序构造每个 SKU 的属性、价格、库存和编码。"""
    table: list[dict[str, object]] = []
    for sku in draft.skus:
        sku_props: list[dict[str, object]] = []
        for name, value in sku.sale_values.items():
            property_rule = draft.sale_properties[name]
            selected = next(option for option in property_rule.values if option.value == value)
            sku_props.append(
                {
                    "id": property_rule.property_id,
                    "name": name,
                    "label": property_rule.label,
                    "value": sale_values[(name, str(selected.value))],
                    "text": selected.text,
                }
            )
        table.append(
            {
                "sku_props": sku_props,
                "sku_price": sku.price,
                "sku_amountOnSale": sku.stock,
                "sku_cargoNumber": sku.sku_code,
                **({"sku_barcode": sku.barcode} if sku.barcode else {}),
                "sku_status": 1,
            }
        )
    return table


def _resolve_sale_values(draft: ProductDraft) -> dict[tuple[str, str], object]:
    """将 Schema 自定义销售值转成稳定负数 ID，并供三处结构复用。"""
    result: dict[tuple[str, str], object] = {}
    next_custom_id = -1
    for name, prop in draft.sale_properties.items():
        official_values = {str(option.value) for option in prop.options}
        for item in prop.values:
            key = (name, str(item.value))
            is_custom = str(item.value) not in official_values and (
                prop.customizable or not prop.options
            )
            if is_custom:
                result[key] = next_custom_id
                next_custom_id -= 1
            else:
                result[key] = item.value
    return result


_CORE_FORM_VALUE_KEYS = {
    "title",
    "catProp",
    "saleProp",
    "skuTable",
    "priceRange",
    "totalSales",
    "primaryPicture",
    "description",
}


_NON_SUBMITTABLE_COMPONENT_IDS = {
    "globalMessage",
    "navStruct",
    "catNamer",
    "industrySelectVideo",
    "officialInspection",
    "importProp",
    "processServiceTrade",
    "blockTradeInfoHidden",
    "buyerProtection",
    "customExtraService",
    "privacyCrowdOptions",
    "crossBorderQuality",
    "crossBorderValueService",
    "detailVideo",
    "userCategory",
    "submit",
    "plugin",
    "assistBoard",
}
