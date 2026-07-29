"""对最终 1688 发布参数执行主图和敏感数据等本地阻断校验。"""

from collections.abc import Mapping, Sequence

from auto_listing.domain.marketplace import NormalizedSchema
from auto_listing.domain.payload import PayloadValidationIssue, PublishPayload


SENSITIVE_MARKERS = ("access_token", "app_secret", "api_key", "signature", "authorization")


def validate_payload(
    payload: PublishPayload,
    *,
    schema: NormalizedSchema | None = None,
    raw_schema: Mapping[str, object] | None = None,
) -> list[PayloadValidationIssue]:
    """返回发布参数中所有可定位的阻断问题，不直接进行外部写操作。"""
    issues: list[PayloadValidationIssue] = []
    form_values = payload.data_body.get("formValues")
    if not isinstance(form_values, Mapping):
        issues.append(
            PayloadValidationIssue(
                code="FORM_VALUES_REQUIRED",
                field="data_body.formValues",
                message="发布参数缺少 formValues",
            )
        )
        return issues
    primary_picture = form_values.get("primaryPicture")
    image_list = primary_picture.get("imageList") if isinstance(primary_picture, Mapping) else None
    if not isinstance(image_list, list) or not image_list:
        issues.append(
            PayloadValidationIssue(
                code="PRIMARY_IMAGE_REQUIRED",
                field="data_body.formValues.primaryPicture.imageList",
                message="发布参数至少需要一张主图",
            )
        )
    if schema is not None:
        issues.extend(_validate_schema_components(form_values, schema, raw_schema))
    issues.extend(_validate_custom_sale_references(form_values))
    if _contains_sensitive_value(payload.model_dump(mode="json")):
        issues.append(
            PayloadValidationIssue(
                code="SENSITIVE_VALUE",
                field="publish_payload",
                message="发布参数中不能包含 Token、密钥、签名或授权信息",
            )
        )
    return issues


def _validate_schema_components(
    form_values: Mapping[str, object],
    schema: NormalizedSchema,
    raw_schema: Mapping[str, object] | None,
) -> list[PayloadValidationIssue]:
    """以最后一次 getSubSchema 结果检查必填、选项和复合组件。"""
    issues: list[PayloadValidationIssue] = []
    raw_data = raw_schema.get("data") if isinstance(raw_schema, Mapping) else None
    for component in schema.components:
        if not component.visible or component.readonly:
            continue
        value = form_values.get(component.component_id)
        if component.required and _is_empty(value):
            issues.append(
                PayloadValidationIssue(
                    code="SCHEMA_REQUIRED",
                    field=f"data_body.formValues.{component.component_id}",
                    message=f"实时 Schema 必填字段“{component.label}”尚未填写",
                )
            )
            continue
        raw_component = (
            raw_data.get(component.component_id) if isinstance(raw_data, Mapping) else None
        )
        fields = raw_component.get("fields") if isinstance(raw_component, Mapping) else None
        if component.required and isinstance(fields, Mapping):
            default = fields.get("value")
            if value == default and _contains_unresolved_value(value):
                issues.append(
                    PayloadValidationIssue(
                        code="SCHEMA_VALUE_UNRESOLVED",
                        field=f"data_body.formValues.{component.component_id}",
                        message=f"“{component.label}”未解析成实时接口返回的有效值",
                    )
                )
            data_source = fields.get("dataSource")
            allowed = (
                {
                    option.get("value")
                    for option in data_source
                    if isinstance(option, Mapping) and "value" in option
                }
                if isinstance(data_source, list)
                else set()
            )
            if component.ui_type == "cbu_freight" and isinstance(value, Mapping):
                selected = value.get("freightId")
            else:
                selected = (
                    value.get("value") if isinstance(value, Mapping) and "value" in value else value
                )
            if allowed and selected not in allowed:
                issues.append(
                    PayloadValidationIssue(
                        code="SCHEMA_OPTION_INVALID",
                        field=f"data_body.formValues.{component.component_id}",
                        message=f"“{component.label}”的值不在实时 Schema 选项中",
                    )
                )
        if component.ui_type == "cbu_official_logistics" and form_values.get("skuTable"):
            sku_info = value.get("skuInfo") if isinstance(value, Mapping) else None
            if not isinstance(sku_info, list) or not sku_info:
                issues.append(
                    PayloadValidationIssue(
                        code="OFFICIAL_LOGISTICS_REQUIRED",
                        field=f"data_body.formValues.{component.component_id}.skuInfo",
                        message=f"“{component.label}”需要从草稿填写每件重量和长宽高，不再使用程序默认值",
                    )
                )
            elif any(_has_invalid_measurements(item) for item in sku_info):
                issues.append(
                    PayloadValidationIssue(
                        code="OFFICIAL_LOGISTICS_INVALID",
                        field=f"data_body.formValues.{component.component_id}.skuInfo",
                        message=f"“{component.label}”的重量和长宽高必须全部为正数",
                    )
                )
    return issues


def _has_invalid_measurements(item: object) -> bool:
    """判断一行 SKU 件重尺是否缺字段、含布尔值或非正数。"""
    if not isinstance(item, Mapping):
        return True
    for key in ("weight", "length", "width", "height"):
        value = item.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
            return True
    return False


def _validate_custom_sale_references(
    form_values: Mapping[str, object],
) -> list[PayloadValidationIssue]:
    """确保自定义销售值在 saleProp、skuTable 和件重尺中一致。"""
    sale_prop = form_values.get("saleProp")
    sku_table = form_values.get("skuTable")
    if not isinstance(sale_prop, Mapping) or not isinstance(sku_table, list):
        return []
    allowed: dict[str, set[object]] = {}
    for name, raw_values in sale_prop.items():
        if isinstance(raw_values, list):
            allowed[str(name)] = {
                item.get("value") for item in raw_values if isinstance(item, Mapping)
            }
    for index, sku in enumerate(sku_table):
        props = sku.get("sku_props") if isinstance(sku, Mapping) else None
        if not isinstance(props, list):
            continue
        for prop in props:
            if not isinstance(prop, Mapping):
                continue
            name, value = str(prop.get("name") or ""), prop.get("value")
            if value not in allowed.get(name, set()):
                return [
                    PayloadValidationIssue(
                        code="SALE_VALUE_MISMATCH",
                        field=f"data_body.formValues.skuTable.{index}.sku_props",
                        message=f"SKU 销售属性“{name}”与 saleProp 的动态值不一致",
                    )
                ]
    return []


def _is_empty(value: object) -> bool:
    """判断 Schema 组件值是否完全未填写。"""
    return value is None or value == "" or value == [] or value == {}


def _contains_unresolved_value(value: object) -> bool:
    """判断复合组件默认结构中是否仍含未解析空值。"""
    if isinstance(value, Mapping):
        if "value" in value:
            return value.get("value") in (None, "", [], {})
        identifier_keys = [key for key in value if str(key).lower().endswith("id")]
        if identifier_keys:
            return all(value.get(key) in (None, "", [], {}) for key in identifier_keys)
        return all(item in (None, "", [], {}) for item in value.values())
    return value in (None, "", [], {})


def _contains_sensitive_value(value: object) -> bool:
    """递归识别对象键名或字符串内容中可能泄露的认证信息。"""
    if isinstance(value, Mapping):
        return any(
            any(marker in str(key).lower() for marker in SENSITIVE_MARKERS)
            or _contains_sensitive_value(item)
            for key, item in value.items()
        )
    if isinstance(value, Sequence) and not isinstance(value, str):
        return any(_contains_sensitive_value(item) for item in value)
    if isinstance(value, str):
        lowered = value.lower()
        return any(marker in lowered for marker in SENSITIVE_MARKERS)
    return False
