"""依据实时 1688 Schema 校验草稿普通属性的字段和值。"""

from __future__ import annotations

from auto_listing.domain.draft import DraftAttribute, DraftValidationIssue
from auto_listing.domain.marketplace import NormalizedSchema, SchemaProperty
from auto_listing.services.schema_service import category_property_visibility


def validate_attribute_values(
    attributes: dict[str, DraftAttribute],
    schema: NormalizedSchema,
) -> list[DraftValidationIssue]:
    """报告必填空值、未知字段、非法枚举值和展示文本不一致。"""
    issues: list[DraftValidationIssue] = []
    schema_by_name = {prop.name: prop for prop in schema.item_properties}
    visible = category_property_visibility(
        schema, {name: value.text for name, value in attributes.items()}
    )
    for prop in schema.item_properties:
        if not visible[prop.name]:
            continue
        attribute = attributes.get(prop.name)
        if attribute is None or _is_empty(attribute.value):
            if prop.required:
                issues.append(
                    DraftValidationIssue(
                        code="ATTRIBUTE_REQUIRED",
                        field=f"attributes.{prop.name}",
                        message=f"必填属性“{prop.label}”尚未填写",
                    )
                )
            continue
        issues.extend(_validate_single_attribute(attribute, prop))

    # 未知字段统一放在已知属性问题之后，页面展示顺序稳定。
    for name in sorted(set(attributes) - set(schema_by_name)):
        issues.append(
            DraftValidationIssue(
                code="ATTRIBUTE_UNKNOWN",
                field=f"attributes.{name}",
                message=f"属性 {name} 不存在于当前实时 Schema",
            )
        )
    return issues


def _validate_single_attribute(
    attribute: DraftAttribute,
    prop: SchemaProperty,
) -> list[DraftValidationIssue]:
    """校验一个非空属性的 Schema 身份、枚举值和显示文本。"""
    field = f"attributes.{prop.name}"
    if attribute.property_id != prop.property_id:
        return [
            DraftValidationIssue(
                code="ATTRIBUTE_ID_MISMATCH",
                field=field,
                message=f"属性“{prop.label}”的 ID 与实时 Schema 不一致",
            )
        ]
    if not prop.options or prop.customizable:
        return []
    if prop.ui_type == "checkbox":
        values = _multiple_parts(attribute.value)
        texts = _multiple_parts(attribute.text)
        if len(values) != len(texts):
            return [
                DraftValidationIssue(
                    code="ATTRIBUTE_TEXT_MISMATCH",
                    field=field,
                    message=f"属性“{prop.label}”的值和展示文本数量不匹配",
                )
            ]
        options = {str(candidate.value): candidate for candidate in prop.options}
        for value, text in zip(values, texts, strict=True):
            option = options.get(value)
            if option is None:
                return [
                    DraftValidationIssue(
                        code="ATTRIBUTE_OPTION_INVALID",
                        field=field,
                        message=f"属性“{prop.label}”的值不在实时 Schema 选项中",
                    )
                ]
            if option.text != text:
                return [
                    DraftValidationIssue(
                        code="ATTRIBUTE_TEXT_MISMATCH",
                        field=field,
                        message=f"属性“{prop.label}”的值和展示文本不匹配",
                    )
                ]
        return []
    option = next(
        (candidate for candidate in prop.options if candidate.value == attribute.value),
        None,
    )
    if option is None:
        return [
            DraftValidationIssue(
                code="ATTRIBUTE_OPTION_INVALID",
                field=field,
                message=f"属性“{prop.label}”的值不在实时 Schema 选项中",
            )
        ]
    if attribute.text != option.text:
        return [
            DraftValidationIssue(
                code="ATTRIBUTE_TEXT_MISMATCH",
                field=field,
                message=f"属性“{prop.label}”的值和展示文本不匹配",
            )
        ]
    return []


def _is_empty(value: object) -> bool:
    """判断属性值是否为空，同时保留数字零和布尔假为合法值。"""
    return value is None or value == "" or value == []


def _multiple_parts(value: object) -> list[str]:
    """将多选属性的逗号分隔值拆为逐项的 Schema 比对值。"""
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    return [item.strip() for item in str(value).split(",") if item.strip()]
