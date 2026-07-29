"""将属性工作流 v1 结果严格映射为平台无关内部商品草稿。"""

from __future__ import annotations

import hashlib

from pydantic import JsonValue

from auto_listing.application.contracts import (
    AttributeWorkflowInputV1,
    AttributeWorkflowOutputV1,
)
from auto_listing.domain.draft import (
    DraftAttribute,
    DraftCategory,
    DraftImages,
    DraftSaleProperty,
    DraftSaleValue,
    ProductDraft,
    create_product_draft,
)
from auto_listing.domain.errors import DraftValidationError
from auto_listing.domain.marketplace import NormalizedSchema, SchemaProperty
from auto_listing.services.dynamic_section_service import build_dynamic_sections
from auto_listing.services.draft_validation_service import validate_attribute_values
from auto_listing.services.sku_service import generate_skus


def assemble_attribute_result(
    workflow_input: AttributeWorkflowInputV1,
    workflow_output: AttributeWorkflowOutputV1,
    *,
    title_candidates: list[str] | None = None,
) -> ProductDraft:
    """校验工作流结果并组装草稿，任何歧义或未决项都会阻断。"""
    if workflow_output.schema_hash != workflow_input.schema_hash:
        raise DraftValidationError(["属性工作流输出与当前 Schema 快照不一致"])
    if workflow_output.unresolved:
        raise DraftValidationError(
            [f"{issue.field}：{issue.reason}" for issue in workflow_output.unresolved]
        )
    schema = workflow_input.normalized_schema
    attributes = _build_attributes(schema, workflow_output)
    attribute_issues = validate_attribute_values(attributes, schema)
    if attribute_issues:
        raise DraftValidationError(attribute_issues)
    sale_properties = _build_sale_properties(schema, workflow_output)
    _apply_image_bindings(
        sale_properties,
        workflow_input,
        workflow_output,
    )
    images = _build_images(workflow_input)
    trade, logistics = build_dynamic_sections(schema)
    titles = list(title_candidates or [])
    draft = create_product_draft(
        workflow_input.job_id,
        DraftCategory(
            category_id=workflow_input.category.category_id,
            name=workflow_input.category.name,
            scene=workflow_input.category.scene,
            schema_hash=workflow_input.schema_hash,
        ),
        title_candidates=titles,
        selected_title=(titles[0] if titles else workflow_input.product_context.product_name),
        attributes=attributes,
        sale_properties=sale_properties,
        images=images,
        trade=trade,
        logistics=logistics,
    )
    return draft.model_copy(update={"skus": generate_skus(sale_properties, [])})


def _build_attributes(
    schema: NormalizedSchema,
    workflow_output: AttributeWorkflowOutputV1,
) -> dict[str, DraftAttribute]:
    """按展示名反查普通属性，并保留全部实时 Schema 规则。"""
    by_label = _unique_properties_by_label(schema.item_properties, "普通属性")
    unknown = set(workflow_output.cat_prop) - set(by_label)
    if unknown:
        raise DraftValidationError([f"属性工作流包含未知普通属性：{', '.join(sorted(unknown))}"])
    result: dict[str, DraftAttribute] = {}
    for prop in schema.item_properties:
        raw = workflow_output.cat_prop.get(prop.label)
        value, text = _resolve_attribute(prop, raw)
        result[prop.name] = DraftAttribute(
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
            text=text,
        )
    return result


def _resolve_attribute(
    prop: SchemaProperty,
    raw: str | list[str] | None,
) -> tuple[JsonValue | None, str | None]:
    """把工作流展示文本严格反查为普通属性官方值。"""
    if raw is None or raw == "" or raw == []:
        return None, None
    texts = raw if isinstance(raw, list) else [raw]
    normalized = [str(item).strip() for item in texts if str(item).strip()]
    if prop.ui_type.lower() != "checkbox" and len(normalized) != 1:
        raise DraftValidationError([f"普通属性“{prop.label}”只能选择一个值"])
    option_by_text = {option.text: option.value for option in prop.options}
    values: list[JsonValue] = []
    for text in normalized:
        if text in option_by_text:
            values.append(option_by_text[text])
        elif not prop.options or prop.customizable:
            values.append(text)
        else:
            raise DraftValidationError([f"属性“{prop.label}”没有实时 Schema 选项：{text}"])
    if prop.ui_type.lower() == "checkbox":
        return values, ",".join(normalized)
    return values[0], normalized[0]


def _build_sale_properties(
    schema: NormalizedSchema,
    workflow_output: AttributeWorkflowOutputV1,
) -> dict[str, DraftSaleProperty]:
    """按展示名解析销售属性，并为自定义值生成稳定负整数 ID。"""
    by_label = _unique_properties_by_label(schema.sale_properties, "销售属性")
    unknown = set(workflow_output.sale_prop) - set(by_label)
    if unknown:
        raise DraftValidationError([f"属性工作流包含未知销售属性：{', '.join(sorted(unknown))}"])
    result: dict[str, DraftSaleProperty] = {}
    issues: list[str] = []
    for prop in schema.sale_properties:
        texts = [
            text.strip() for text in workflow_output.sale_prop.get(prop.label, []) if text.strip()
        ]
        if len(set(texts)) != len(texts):
            issues.append(f"销售属性“{prop.label}”包含重复值")
        if prop.required and not texts:
            issues.append(f"必填销售属性“{prop.label}”尚未填写")
        if prop.max_items is not None and len(texts) > prop.max_items:
            issues.append(f"销售属性“{prop.label}”最多允许 {prop.max_items} 个值")
        values: list[DraftSaleValue] = []
        for text in texts:
            try:
                value = _resolve_property_text(prop, text)
            except DraftValidationError as exc:
                issues.extend(str(issue) for issue in exc.issues)
                continue
            values.append(DraftSaleValue(value=value, text=text))
        result[prop.name] = DraftSaleProperty(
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
    return result


def _resolve_property_text(prop: SchemaProperty, text: str) -> JsonValue:
    """优先返回官方选项值，仅在允许自定义时生成稳定负整数。"""
    option = next((candidate for candidate in prop.options if candidate.text == text), None)
    if option is not None:
        return option.value
    if prop.options and not prop.customizable:
        raise DraftValidationError([f"属性“{prop.label}”没有实时 Schema 选项：{text}"])
    if prop.customizable or not prop.options:
        digest = hashlib.sha256(f"{prop.property_id}\0{text}".encode("utf-8")).hexdigest()
        return -(int(digest[:8], 16) % 2_000_000_000 + 1)
    raise DraftValidationError([f"属性“{prop.label}”不允许自定义值：{text}"])


def _apply_image_bindings(
    sale_properties: dict[str, DraftSaleProperty],
    workflow_input: AttributeWorkflowInputV1,
    workflow_output: AttributeWorkflowOutputV1,
) -> None:
    """验证图片标签语义并把原始 URL 绑定到销售属性值。"""
    image_by_label = dict(
        zip(
            workflow_input.image_result.image_labels,
            workflow_input.image_result.image_urls,
            strict=True,
        )
    )
    property_by_label = {prop.label: prop for prop in sale_properties.values()}
    binding_urls: dict[tuple[str, str], str] = {}
    issues: list[str] = []
    for binding in workflow_output.sale_property_image_bindings:
        prop = property_by_label.get(binding.property_label)
        if prop is None:
            issues.append(f"图片绑定引用未知销售属性：{binding.property_label}")
            continue
        if not prop.support_img:
            issues.append(f"销售属性“{prop.label}”不支持图片")
            continue
        if binding.image_label not in image_by_label:
            issues.append(f"图片绑定引用未知图片标签：{binding.image_label}")
            continue
        if not binding.image_label.startswith("SKU图"):
            issues.append(f"销售属性图片必须引用 SKU 图标签：{binding.image_label}")
            continue
        if binding.value_text not in {value.text for value in prop.values}:
            issues.append(f"图片绑定引用“{prop.label}”未选择的值：{binding.value_text}")
            continue
        binding_urls[(prop.name, binding.value_text)] = image_by_label[binding.image_label]
    for prop in sale_properties.values():
        if not prop.support_img:
            continue
        updated_values: list[DraftSaleValue] = []
        for value in prop.values:
            image_url = binding_urls.get((prop.name, value.text))
            if image_url is None:
                issues.append(f"销售属性“{prop.label}”的值“{value.text}”没有图片绑定")
            updated_values.append(value.model_copy(update={"image_url": image_url}))
        sale_properties[prop.name] = prop.model_copy(update={"values": updated_values})
    if issues:
        raise DraftValidationError(issues)


def _build_images(workflow_input: AttributeWorkflowInputV1) -> DraftImages:
    """把保留语义标签的图片结果转换为内部固定三组图片。"""
    result = workflow_input.image_result
    if not result.image_urls:
        return DraftImages()
    groups: dict[str, list[str]] = {"main": [], "detail": [], "sku": []}
    prefixes = (("主图", "main"), ("详情图", "detail"), ("SKU图", "sku"))
    for url, label in zip(result.image_urls, result.image_labels, strict=True):
        group = next((name for prefix, name in prefixes if label.startswith(prefix)), None)
        if group is None:
            raise DraftValidationError([f"无法识别图片类别标签：{label}"])
        groups[group].append(url)
    if not groups["main"]:
        raise DraftValidationError(["图片工作流结果至少需要一张主图"])
    return DraftImages(
        image_urls_id=result.image_labels,
        main_images=groups["main"],
        detail_images=groups["detail"],
        sku_images=groups["sku"],
    )


def _unique_properties_by_label(
    properties: list[SchemaProperty],
    section: str,
) -> dict[str, SchemaProperty]:
    """建立无歧义展示名索引，重复 label 时拒绝让工作流猜测。"""
    result: dict[str, SchemaProperty] = {}
    for prop in properties:
        if prop.label in result:
            raise DraftValidationError([f"{section}存在重复展示名：{prop.label}"])
        result[prop.label] = prop
    return result
