"""对最终 1688 发布参数执行主图和敏感数据等本地阻断校验。"""

import re
from collections.abc import Mapping, Sequence
from decimal import Decimal, InvalidOperation
from urllib.parse import urlparse

from auto_listing.domain.marketplace import NormalizedSchema
from auto_listing.domain.payload import PayloadValidationIssue, PublishPayload
from auto_listing.services.scheduled_sale_contract import (
    ScheduledSaleContractError,
    normalize_cbu_shelf_time,
)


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
    issues.extend(_validate_pricing_mode(form_values))
    issues.extend(_validate_album_image_urls(form_values))
    issues.extend(_validate_present_official_logistics(form_values))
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
        if isinstance(value, str) and component.max_length is not None and len(value) > component.max_length:
            issues.append(PayloadValidationIssue(code="SCHEMA_MAX_LENGTH", field=f"data_body.formValues.{component.component_id}",
                message=f"“{component.label}”超过平台允许的长度"))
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
        if isinstance(fields, Mapping) and not _is_empty(value):
            default = fields.get("value")
            if component.required and value == default and _contains_unresolved_value(value):
                issues.append(
                    PayloadValidationIssue(
                        code="SCHEMA_VALUE_UNRESOLVED",
                        field=f"data_body.formValues.{component.component_id}",
                        message=f"“{component.label}”未解析成实时接口返回的有效值",
                    )
                )
            data_source = fields.get("dataSource")
            allowed = (
                [
                    option.get("value")
                    for option in data_source
                    if isinstance(option, Mapping) and "value" in option
                ]
                if isinstance(data_source, list)
                else []
            )
            if component.ui_type == "cbu_freight" and isinstance(value, Mapping):
                selected = value.get("freightId")
            else:
                selected = (
                    value.get("value") if isinstance(value, Mapping) and "value" in value else value
                )
            selections = selected if isinstance(selected, list) else [selected]
            selections = [s.get("value") if isinstance(s, Mapping) and "value" in s else s for s in selections]
            if allowed and any(not any(s == option for option in allowed) for s in selections):
                issues.append(
                    PayloadValidationIssue(
                        code="SCHEMA_OPTION_INVALID",
                        field=f"data_body.formValues.{component.component_id}",
                        message=f"“{component.label}”的值不在实时 Schema 选项中",
                    )
                )
            if component.ui_type == "cbushelftime":
                try:
                    normalized = normalize_cbu_shelf_time(value, fields)
                except ScheduledSaleContractError:
                    normalized = None
                if normalized is None or value != normalized:
                    issues.append(
                        PayloadValidationIssue(
                            code="SCHEDULED_SALE_CONTRACT_INVALID",
                            field=f"data_body.formValues.{component.component_id}",
                            message=f"“{component.label}”必须使用实时 Schema 返回的枚举结构",
                        )
                    )
        if component.ui_type == "cbu_official_logistics":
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


def _validate_pricing_mode(
    form_values: Mapping[str, object],
) -> list[PayloadValidationIssue]:
    """校验报价方式、规格表和数量阶梯严格互斥。"""
    raw_mode = form_values.get("quotationType")
    mode = raw_mode.get("value") if isinstance(raw_mode, Mapping) else raw_mode
    if mode not in {1, 2}:
        if not any(key in form_values for key in ("skuTable", "priceRange")):
            return []
        return [
            PayloadValidationIssue(
                code="QUOTATION_TYPE_INVALID",
                field="data_body.formValues.quotationType",
                message="报价方式必须明确为按规格或按数量报价",
            )
        ]
    issues: list[PayloadValidationIssue] = []
    if mode == 1:
        if "priceRange" in form_values:
            issues.append(
                PayloadValidationIssue(
                    code="SPEC_PRICE_RANGE_FORBIDDEN",
                    field="data_body.formValues.priceRange",
                    message="按规格报价不能提交 priceRange",
                )
            )
        if not isinstance(form_values.get("skuTable"), list) or not form_values.get("skuTable"):
            issues.append(
                PayloadValidationIssue(
                    code="SPEC_SKU_TABLE_REQUIRED",
                    field="data_body.formValues.skuTable",
                    message="按规格报价必须提交非空 skuTable",
                )
            )
        return issues
    # 数量报价模式：必须同时有 skuTable 和 priceRange
    if not isinstance(form_values.get("skuTable"), list) or not form_values.get("skuTable"):
        issues.append(
            PayloadValidationIssue(
                code="QUANTITY_SKU_TABLE_REQUIRED",
                field="data_body.formValues.skuTable",
                message="数量报价必须提交非空 skuTable（模拟后台先按规格报价再切换数量报价流程）",
            )
        )
    if not _valid_price_ranges(form_values.get("priceRange")):
        issues.append(
            PayloadValidationIssue(
                code="PRICE_RANGE_INVALID",
                field="data_body.formValues.priceRange",
                message="数量报价区间必须非空、起订量递增且单价为正且不升高",
            )
        )
    total_sales = form_values.get("totalSales")
    if not isinstance(total_sales, int) or isinstance(total_sales, bool) or total_sales < 0:
        issues.append(
            PayloadValidationIssue(
                code="TOTAL_SALES_INVALID",
                field="data_body.formValues.totalSales",
                message="数量报价必须提交非负整数总库存",
            )
        )
    return issues


def _valid_price_ranges(value: object) -> bool:
    """判断数量报价区间是否满足起订量和单价单调性。"""
    if not isinstance(value, list) or not value:
        return False
    previous_begin = 0
    previous_price: Decimal | None = None
    for item in value:
        if not isinstance(item, Mapping):
            return False
        begin = item.get("pricerange_beginAmount")
        if not isinstance(begin, int) or isinstance(begin, bool) or begin <= previous_begin:
            return False
        try:
            price = Decimal(str(item.get("pricerange_price")))
        except (InvalidOperation, ValueError):
            return False
        if price <= 0 or (previous_price is not None and price > previous_price):
            return False
        previous_begin = begin
        previous_price = price
    return True


def _validate_album_image_urls(
    form_values: Mapping[str, object],
) -> list[PayloadValidationIssue]:
    """确保最终 Payload 中的全部图片来自 1688 正式域名或相册路径。"""
    urls: list[str] = []
    primary = form_values.get("primaryPicture")
    image_list = primary.get("imageList") if isinstance(primary, Mapping) else None
    if isinstance(image_list, list):
        urls.extend(str(item.get("url") or "") for item in image_list if isinstance(item, Mapping))
    sale_prop = form_values.get("saleProp")
    if isinstance(sale_prop, Mapping):
        for values in sale_prop.values():
            if isinstance(values, list):
                urls.extend(
                    str(item.get("imgUrl") or "")
                    for item in values
                    if isinstance(item, Mapping) and item.get("imgUrl")
                )
    logistics = form_values.get("officialLogistics")
    if isinstance(logistics, Mapping) and logistics.get("measuredImageVerify"):
        pairs = [
            (row.get("weightMeasureImageUrl"), row.get("dimensionMeasureImageUrl"))
            for row in logistics.get("skuInfo") or [] if isinstance(row, Mapping)
        ]
        if not any(weight and dimensions for weight, dimensions in pairs):
            return [PayloadValidationIssue(
                code="MEASUREMENT_IMAGES_REQUIRED",
                field="data_body.formValues.officialLogistics.skuInfo",
                message="请为同一规格上传重量实测图和长宽高实测图",
            )]
        urls.extend(url for pair in pairs for url in pair if url)
    description = form_values.get("description")
    details = description.get("detailList") if isinstance(description, Mapping) else None
    if isinstance(details, list):
        for item in details:
            if isinstance(item, Mapping):
                urls.extend(
                    re.findall(
                        r"""<img[^>]+src=["']([^"']+)["']""",
                        str(item.get("content") or ""),
                        flags=re.IGNORECASE,
                    )
                )
    if any(not _is_1688_image_url(url) for url in urls):
        return [
            PayloadValidationIssue(
                code="IMAGE_URL_INVALID",
                field="data_body.formValues",
                message="最终图片必须使用 1688 相册返回的正式 URL",
            )
        ]
    return []


def _is_1688_image_url(url: str) -> bool:
    """识别 1688 相册相对路径和阿里图片正式域名。"""
    if url.startswith("img/ibank/"):
        return True
    normalized = f"https:{url}" if url.startswith("//") else url
    parsed = urlparse(normalized)
    hostname = (parsed.hostname or "").lower()
    return parsed.scheme in {"http", "https"} and (
        hostname.endswith(".alicdn.com")
        or hostname == "alicdn.com"
        or hostname.endswith(".1688.com")
        or hostname == "1688.com"
    )


def _validate_present_official_logistics(
    form_values: Mapping[str, object],
) -> list[PayloadValidationIssue]:
    """当 Payload 已含官方物流时校验每行 SKU 最终打包重尺。"""
    value = form_values.get("officialLogistics")
    if value is None:
        return []
    sku_info = value.get("skuInfo") if isinstance(value, Mapping) else None
    if not isinstance(sku_info, list) or not sku_info:
        return [
            PayloadValidationIssue(
                code="OFFICIAL_LOGISTICS_REQUIRED",
                field="data_body.formValues.officialLogistics.skuInfo",
                message="官方物流必须包含逐 SKU 最终打包重尺",
            )
        ]
    if any(_has_invalid_measurements(item) for item in sku_info):
        return [
            PayloadValidationIssue(
                code="OFFICIAL_LOGISTICS_INVALID",
                field="data_body.formValues.officialLogistics.skuInfo",
                message="逐 SKU 重量和长宽高必须全部为正数",
            )
        ]
    return []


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
