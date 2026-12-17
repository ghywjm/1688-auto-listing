"""把标题、图片、属性结果和运营 profile 合并为 V2 商品草稿。"""

from __future__ import annotations

from decimal import Decimal

from pydantic import JsonValue

from auto_listing.domain.title_capability import TitleCapabilityResult
from auto_listing.domain.attribute_workflows import (
    AttributeSkuResultV2,
    AttributeWorkflowOutputV2,
)
from auto_listing.domain.draft import (
    DraftAttribute,
    DraftCategory,
    DraftImages,
    DraftPricing,
    DraftPricingMode,
    DraftSaleProperty,
    DraftSaleValue,
    DraftSku,
    DraftVideos,
    IntelligentDetailPage,
    ProductDraft,
    create_product_draft,
)
from auto_listing.domain.errors import DraftValidationError
from auto_listing.domain.marketplace import NormalizedSchema, SchemaProperty
from auto_listing.domain.operations import (
    EffectiveOperationsProfile, QuantityPricingRule, SpecificationPricingRule,
)
from auto_listing.services.core_selling_point_service import with_core_selling_point
from auto_listing.services.schema_service import category_property_visibility


def assemble_attribute_result_v2(
    attribute_result: AttributeWorkflowOutputV2,
    schema: NormalizedSchema,
    title_result: TitleCapabilityResult,
    image_groups: DraftImages,
    operations_profile: EffectiveOperationsProfile,
    *,
    job_id: str,
    videos: DraftVideos | None = None,
    intelligent_detail: IntelligentDetailPage | None = None,
    existing_draft: ProductDraft | None = None,
) -> ProductDraft:
    """严格校验四路事实并构造上传前草稿。"""
    _validate_context(attribute_result, schema)
    attributes = _build_attributes(schema, attribute_result, existing_draft)
    sale_properties = _build_sale_properties(schema, attribute_result)
    _validate_inventory(attribute_result)
    pricing = _build_pricing(attribute_result, operations_profile)
    skus = [
        _build_sku(sku, sale_properties, pricing, attribute_result, operations_profile.pricing)
        for sku in attribute_result.sku_table
    ]
    skus, sale_properties = _bind_sku_images(skus, sale_properties, image_groups)
    trade, logistics = _build_dynamic_values(attribute_result, operations_profile)
    selected_title = (
        existing_draft.selected_title.strip()
        if existing_draft is not None and existing_draft.selected_title.strip()
        else title_result.selected_title or ""
    )
    if not selected_title:
        raise DraftValidationError(["商品标题尚未填写"])
    return create_product_draft(
        job_id,
        DraftCategory(
            category_id=attribute_result.category_id,
            name=attribute_result.category_name,
            scene=attribute_result.scene,
            schema_hash=schema.schema_hash,
        ),
        custom_attributes=with_core_selling_point(
            existing_draft.custom_attributes if existing_draft else [], title_result.selling_points
        ),
        title_candidates=title_result.all_candidates,
        selected_title=selected_title,
        attributes=attributes,
        sale_properties=sale_properties,
        skus=skus,
        images=DraftImages(
            main_images=image_groups.main_images,
            detail_images=image_groups.detail_images,
            sku_images=image_groups.sku_images,
        ),
        videos=videos or DraftVideos(),
        intelligent_detail=intelligent_detail,
        trade=trade,
        logistics=logistics,
        pricing=pricing,
        customization=attribute_result.customization,
        operations_sha256=operations_profile.source_sha256,
        confirmed=True,
    )


def build_partial_attribute_result_v2(
    attribute_result: AttributeWorkflowOutputV2,
    schema: NormalizedSchema,
    title_result: TitleCapabilityResult,
    image_groups: DraftImages,
    *,
    job_id: str,
    videos: DraftVideos | None = None,
    intelligent_detail: IntelligentDetailPage | None = None,
) -> ProductDraft:
    """构造允许未完成字段的中间草稿，供详情页人工补全。"""
    attributes: dict[str, DraftAttribute] = {}
    visible = category_property_visibility(
        schema,
        {
            name: value.text
            for name, value in attribute_result.cat_prop.items()
            if value is not None
        },
    )
    for prop in schema.item_properties:
        if not visible[prop.name]:
            continue
        raw = attribute_result.cat_prop.get(prop.name)
        text = raw.text.strip() if raw is not None else ""
        value = raw.value if raw is not None else None
        if raw is not None and value is None and text:
            try:
                value = _resolve_text(prop, text)
            except DraftValidationError:
                value = None
        attributes[prop.name] = DraftAttribute(
            name=prop.name,
            property_id=prop.property_id,
            label=prop.label,
            ui_type=prop.ui_type,
            field_type=prop.field_type,
            required=prop.required,
            options=prop.options,
            customizable=prop.customizable,
            rules=prop.rules,
            value=value,
            text=text or None,
        )
    return create_product_draft(
        job_id,
        DraftCategory(
            category_id=attribute_result.category_id,
            name=attribute_result.category_name,
            scene=attribute_result.scene,
            schema_hash=schema.schema_hash,
        ),
        title_candidates=title_result.all_candidates,
        selected_title=title_result.selected_title or "",
        custom_attributes=with_core_selling_point([], title_result.selling_points),
        attributes=attributes,
        images=DraftImages(
            main_images=image_groups.main_images,
            detail_images=image_groups.detail_images,
            sku_images=image_groups.sku_images,
        ),
        videos=videos or DraftVideos(),
        intelligent_detail=intelligent_detail,
        trade=attribute_result.component_values,
        customization=attribute_result.customization,
        confirmed=False,
    )


def build_preflight_data_body(
    draft: ProductDraft,
    *,
    force_specification: bool = False,
    schema: NormalizedSchema | None = None,
) -> dict[str, object]:
    """构造不含正式相册 URL 的 getSubSchema 候选值。

    数量报价模式下第一阶段需要以规格报价 (skuTable) 模式预检，让 Schema
    携带 SKU 初始化字段；最后再切换到数量报价状态收敛规则。
    """
    visible = (
        category_property_visibility(
            schema, {name: value.text for name, value in draft.attributes.items()}
        )
        if schema is not None
        else {}
    )
    form_values: dict[str, object] = {
        "title": draft.selected_title,
        "catProp": {
            "custom": [item.model_dump() for item in draft.custom_attributes],
            **{name: {"value": item.value, "text": item.text}
            for name, item in draft.attributes.items()
            if item.value is not None and visible.get(name, True)},
        },
        "saleProp": {
            name: [{"value": item.value, "text": item.text} for item in prop.values]
            for name, prop in draft.sale_properties.items()
        },
        **draft.trade,
        **draft.logistics,
    }
    if draft.pricing.mode is DraftPricingMode.QUANTITY and not force_specification:
        form_values["quotationType"] = {"value": 2}
        form_values["priceRange"] = [
            {
                "pricerange_beginAmount": item.begin_amount,
                "pricerange_price": format(item.unit_price, ".4f"),
            }
            for item in draft.pricing.quantity_ranges
        ]
        form_values["totalSales"] = draft.pricing.total_sales
    else:
        form_values["quotationType"] = {"value": 1}
        # 数量报价下被强制以规格报价形态预检时，价格用第一档做占位，仅用于
        # 让 Schema 携带 SKU 初始化字段，不参与最终发布参数。
        placeholder_price = (
            format(draft.pricing.quantity_ranges[0].unit_price, ".4f")
            if draft.pricing.mode is DraftPricingMode.QUANTITY and draft.pricing.quantity_ranges
            else None
        )
        form_values["skuTable"] = [
            {
                "sku_cargoNumber": sku.sku_code,
                **({"sku_barcode": sku.barcode} if sku.barcode else {}),
                "sku_price": sku.price if sku.price is not None else placeholder_price,
                "sku_amountOnSale": sku.stock,
            }
            for sku in draft.skus
        ]
    return {"global": {}, "data": form_values}


def _validate_context(
    result: AttributeWorkflowOutputV2,
    schema: NormalizedSchema,
) -> None:
    """阻止属性结果跨类目或跨发布场景复用。"""
    if schema.category_id != result.category_id or schema.scene != result.scene:
        raise DraftValidationError(["属性结果与实时 Schema 的类目或场景不一致"])


def _build_attributes(
    schema: NormalizedSchema,
    result: AttributeWorkflowOutputV2,
    existing_draft: ProductDraft | None = None,
) -> dict[str, DraftAttribute]:
    """按 Schema name 解析全部普通属性。"""
    # schema drift: Bailian may output property IDs no longer in live schema — silently skip them
    attributes: dict[str, DraftAttribute] = {}
    issues: list[str] = []
    property_texts = {
        name: value.text for name, value in result.cat_prop.items() if value is not None
    }
    if existing_draft:
        property_texts.update(
            {name: value.text for name, value in existing_draft.attributes.items() if value.text}
        )
    visible = category_property_visibility(schema, property_texts)
    for prop in schema.item_properties:
        if not visible[prop.name]:
            continue
        raw = result.cat_prop.get(prop.name)
        override = existing_draft.attributes.get(prop.name) if existing_draft else None
        text = (
            override.text.strip()
            if override is not None and override.text
            else raw.text.strip()
            if raw is not None
            else ""
        )
        # 优先使用工作流返回的 value，如果没有则通过 text 反查
        if override is not None and override.text:
            try:
                value = _resolve_text(prop, text)
            except DraftValidationError as exc:
                issues.extend(str(issue) for issue in exc.issues)
                value = None
        elif raw is not None and raw.value is not None:
            value = raw.value
        else:
            try:
                value = _resolve_text(prop, text)
            except DraftValidationError as exc:
                issues.extend(str(issue) for issue in exc.issues)
                value = None
        if prop.required and value is None:
            issues.append(f"必填普通属性{prop.label}尚未填写")
        attributes[prop.name] = DraftAttribute(
            name=prop.name,
            property_id=prop.property_id,
            label=prop.label,
            ui_type=prop.ui_type,
            field_type=prop.field_type,
            required=prop.required,
            options=prop.options,
            customizable=prop.customizable,
            rules=prop.rules,
            value=value,
            text=text or None,
        )
    if issues:
        raise DraftValidationError(issues)
    return attributes


def _build_sale_properties(
    schema: NormalizedSchema,
    result: AttributeWorkflowOutputV2,
) -> dict[str, DraftSaleProperty]:
    """按 Schema name 解析销售属性及自定义值。"""
    schema_names = {prop.name for prop in schema.sale_properties}
    unknown = set(result.sale_prop) - schema_names
    if unknown:
        raise DraftValidationError(
            [f"属性工作流包含实时 Schema 未定义的销售属性：{', '.join(sorted(unknown))}"]
        )
    sale_properties: dict[str, DraftSaleProperty] = {}
    issues: list[str] = []
    for prop in schema.sale_properties:
        raw = result.sale_prop.get(prop.name)
        raw_values = raw.values if raw is not None else []
        if prop.required and not raw_values:
            issues.append(f"必填销售属性“{prop.label}”尚未填写")
        if prop.max_items is not None and len(raw_values) > prop.max_items:
            issues.append(f"销售属性“{prop.label}”最多允许 {prop.max_items} 个值")
        values: list[DraftSaleValue] = []
        seen: set[str] = set()
        for raw_value in raw_values:
            text = raw_value.text.strip()
            if text in seen:
                issues.append(f"销售属性“{prop.label}”包含重复值：{text}")
                continue
            seen.add(text)
            try:
                value = _resolve_sale_text(prop, text, raw_value.value)
            except DraftValidationError as exc:
                issues.extend(str(issue) for issue in exc.issues)
                continue
            values.append(DraftSaleValue(value=value, text=text))
        sale_properties[prop.name] = DraftSaleProperty(
            name=prop.name,
            property_id=prop.property_id,
            label=prop.label,
            required=prop.required,
            support_img=prop.support_img,
            customizable=prop.customizable,
            rules=prop.rules,
            options=prop.options,
            values=values,
        )
    if issues:
        raise DraftValidationError(issues)
    return sale_properties


def _resolve_text(prop: SchemaProperty, text: str) -> JsonValue | None:
    """把普通属性展示文本反查为实时 Schema 值。"""
    if not text:
        return None
    texts = [item.strip() for item in text.split(",") if item.strip()]
    if prop.ui_type.lower() != "checkbox" and len(texts) != 1:
        raise DraftValidationError([f"普通属性“{prop.label}”只能选择一个值"])
    option_by_text = {option.text: option.value for option in prop.options}
    values: list[JsonValue] = []
    for item in texts:
        if item in option_by_text:
            values.append(option_by_text[item])
        elif prop.customizable or not prop.options:
            values.append(item)
        else:
            raise DraftValidationError([f"属性“{prop.label}”没有实时 Schema 选项：{item}"])
    return values if prop.ui_type.lower() == "checkbox" else values[0]


def _resolve_sale_text(
    prop: SchemaProperty,
    text: str,
    workflow_value: JsonValue,
) -> JsonValue:
    """优先使用官方销售属性值，否则保留获准的自定义值。"""
    option = next((item for item in prop.options if item.text == text), None)
    if option is not None:
        return option.value
    if prop.customizable or not prop.options:
        return workflow_value
    raise DraftValidationError([f"销售属性“{prop.label}”没有实时 Schema 选项：{text}"])


def _validate_inventory(result: AttributeWorkflowOutputV2) -> None:
    """校验库存视图、SKU 明细和 totalSales 完全一致。"""
    sku_stock = {sku.sku_id: sku.stock for sku in result.sku_table}
    inventory_stock = {item.sku_id: item.stock for item in result.inventory_values.sku_inventory}
    if sku_stock != inventory_stock:
        raise DraftValidationError(["库存视图与 sku_table 的逐 SKU 库存不一致"])
    total = sum(sku_stock.values())
    component_total = result.component_values.get("totalSales")
    if isinstance(component_total, dict):
        component_total = component_total.get("value")
    if component_total is not None and component_total != total:
        raise DraftValidationError(["totalSales 与真实 SKU 库存合计不一致"])


def _build_pricing(
    result: AttributeWorkflowOutputV2,
    operations: EffectiveOperationsProfile | None = None,
    *,
    pricing_rule: QuantityPricingRule | SpecificationPricingRule | None = None,
) -> DraftPricing:
    """按工作流报价决策选择规格价格或运营数量阶梯。"""
    total_sales = sum(sku.stock for sku in result.sku_table)
    rule = operations.pricing if operations is not None else pricing_rule
    if isinstance(rule, QuantityPricingRule) or (rule is None and result.pricing_values.by_quantity):
        return DraftPricing(
            mode=DraftPricingMode.QUANTITY,
            quantity_ranges=rule.ranges if rule else [],
            quantity_cost=result.quantity_cost,
            total_sales=total_sales,
            matched_rule_id=rule.rule_id if rule else "",
            rule_version=rule.rule_version if rule else "",
        )
    return DraftPricing(
        mode=DraftPricingMode.SPECIFICATION,
        total_sales=total_sales,
    )


def _find_sale_value(prop: DraftSaleProperty, text: str) -> DraftSaleValue | None:
    """按文本匹配销售属性的可选值，找不到时返回空。"""
    return next((item for item in prop.values if item.text == text), None)


def _build_sku(
    sku: AttributeSkuResultV2,
    sale_properties: dict[str, DraftSaleProperty],
    pricing: DraftPricing,
    result: AttributeWorkflowOutputV2,
    rule: QuantityPricingRule | SpecificationPricingRule | None = None,
) -> DraftSku:
    """构造单个 SKU 并原样保留最终打包件重尺。"""
    sale_values: dict[str, JsonValue] = {}
    for attribute in sku.sale_attributes:
        prop = sale_properties.get(attribute.name)
        if prop is None or prop.property_id != attribute.property_id:
            raise DraftValidationError([f"SKU {sku.sku_code} 引用未知销售属性"])
        selected = _find_sale_value(prop, attribute.text)
        if selected is None:
            # Bailian may assign a value to the wrong property ID — search result.sale_prop for the correct one
            correct_name = next(
                (
                    name
                    for name, raw in result.sale_prop.items()
                    if name != attribute.name and any(v.text == attribute.text for v in raw.values)
                ),
                None,
            )
            if correct_name is not None:
                fallback = sale_properties.get(correct_name)
                if fallback is not None:
                    prop = fallback
                    selected = _find_sale_value(prop, attribute.text)
        if selected is None:
            raise DraftValidationError(
                [f"SKU {sku.sku_code} 引用未选择的销售属性值：{attribute.text}"]
            )
        sale_values[prop.name] = selected.value
    required_names = {
        name for name, prop in sale_properties.items() if prop.required and prop.values
    }
    if not required_names.issubset(sale_values):
        raise DraftValidationError([f"SKU {sku.sku_code} 缺少必填销售属性组合"])
    price = None
    if pricing.mode is DraftPricingMode.SPECIFICATION:
        if isinstance(rule, SpecificationPricingRule) and sku.sku_code in rule.sku_prices:
            price = format(rule.sku_prices[sku.sku_code], ".4f")
        else:
            price = _specification_price(result, sku)
    combination_key = "|".join(f"{name}={sale_values[name]}" for name in sorted(sale_values))
    return DraftSku(
        combination_key=combination_key,
        sale_values=sale_values,
        price=price,
        stock=sku.stock,
        sku_code=sku.sku_code,
        barcode=sku.barcode,
        sku_id=sku.sku_id,
        style_code=sku.style_code,
        image_binding_key=sku.image_binding_key,
        weight_g=sku.weight_g,
        length_cm=sku.length_cm,
        width_cm=sku.width_cm,
        height_cm=sku.height_cm,
    )


def _specification_price(
    result: AttributeWorkflowOutputV2,
    sku: AttributeSkuResultV2,
) -> str:
    """读取并规范化工作流生成的逐 SKU 规格价格。"""
    for item in result.pricing_values.sku_prices:
        identity = item.get("sku_id") or item.get("sku_code")
        if identity not in {sku.sku_id, sku.sku_code}:
            continue
        raw_price = item.get("price") or item.get("unit_price") or item.get("reference_price")
        try:
            price = Decimal(str(raw_price))
        except Exception as exc:
            raise DraftValidationError([f"SKU {sku.sku_code} 的规格价格不合法"]) from exc
        if price <= 0:
            raise DraftValidationError([f"SKU {sku.sku_code} 的规格价格必须大于零"])
        return format(price, ".4f")
    if sku.reference_price is not None and sku.reference_price > 0:
        return format(sku.reference_price, ".4f")
    raise DraftValidationError([f"SKU {sku.sku_code} 缺少规格报价"])


def _build_dynamic_values(
    result: AttributeWorkflowOutputV2,
    operations: EffectiveOperationsProfile,
) -> tuple[dict[str, JsonValue], dict[str, JsonValue]]:
    """物流组件从属性输出读取，仅注入运费模板 ID/名称。"""
    trade = dict(result.component_values)
    send_address: JsonValue = result.component_values.get("cbuSendAddress", {})
    freight_base = dict(result.component_values.get("freight") or {})  # type: ignore[arg-type]
    freight_base["freightId"] = operations.logistics.freight_template_id
    logistics: dict[str, JsonValue] = {
        "cbuSendAddress": send_address,
        "freight": freight_base,
    }
    for key in logistics:
        trade.pop(key, None)

    return trade, logistics


def _bind_sku_images(
    skus: list[DraftSku],
    sale_properties: dict[str, DraftSaleProperty],
    images: DraftImages,
) -> tuple[list[DraftSku], dict[str, DraftSaleProperty]]:
    """按 sku_code 或 image_binding_key 精确绑定 SKU 图及销售属性图。"""
    bindings = images.sku_image_bindings
    image_by_index: dict[int, str]
    if not bindings:
        if len(skus) == 1 and len(images.sku_images) == 1:
            image_by_index = {0: images.sku_images[0]}
        else:
            raise DraftValidationError(["多 SKU 图片缺少 sku_code 或绑定键，无法精确绑定"])
    else:
        if set(bindings.values()) != set(images.sku_images):
            raise DraftValidationError(["存在未携带精确绑定键的 SKU 图片"])
        identities: dict[str, list[int]] = {}
        for index, sku in enumerate(skus):
            for identity in {sku.sku_code, sku.image_binding_key} - {""}:
                identities.setdefault(identity, []).append(index)
        image_by_index = {}
        for binding_key, image_url in bindings.items():
            matched = identities.get(binding_key, [])
            if len(matched) != 1:
                raise DraftValidationError([f"SKU 图片绑定键无法唯一匹配：{binding_key}"])
            index = matched[0]
            if index in image_by_index:
                raise DraftValidationError([f"SKU {skus[index].sku_code} 匹配到多张图片"])
            image_by_index[index] = image_url
        if len(image_by_index) != len(skus):
            missing = [
                sku.sku_code for index, sku in enumerate(skus) if index not in image_by_index
            ]
            raise DraftValidationError([f"以下 SKU 缺少精确绑定图片：{', '.join(missing)}"])

    updated_skus = [
        sku.model_copy(update={"image_url": image_by_index[index]})
        for index, sku in enumerate(skus)
    ]
    value_images: dict[tuple[str, str], str] = {}
    for sku in updated_skus:
        assert sku.image_url is not None
        for name, value in sku.sale_values.items():
            prop = sale_properties[name]
            if not prop.support_img:
                continue
            value_key = (name, str(value))
            existing = value_images.get(value_key)
            if existing is not None and existing != sku.image_url:
                raise DraftValidationError([f"销售属性“{prop.label}”的同一值匹配到多张 SKU 图"])
            value_images[value_key] = sku.image_url
    updated_properties: dict[str, DraftSaleProperty] = {}
    for name, prop in sale_properties.items():
        values = [
            item.model_copy(update={"image_url": value_images.get((name, str(item.value)))})
            for item in prop.values
        ]
        if prop.support_img and any(item.image_url is None for item in values):
            raise DraftValidationError([f"销售属性“{prop.label}”存在未绑定图片的值"])
        updated_properties[name] = prop.model_copy(update={"values": values})
    return updated_skus, updated_properties
