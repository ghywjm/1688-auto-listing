"""构造并校正1688现货加定制场景的发货服务值。"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy

from auto_listing.domain.errors import AlibabaResponseError


def build_buyer_protection_value(
    service_codes: list[str],
    *,
    custom_delivery_service_code: str | None = None,
) -> dict[str, object]:
    """构造创建商品的买保服务码，发货阶梯在发布成功后单独编辑。"""
    result: dict[str, object] = {"spsCode": list(service_codes)}
    if custom_delivery_service_code is None:
        return result
    if custom_delivery_service_code not in service_codes:
        raise AlibabaResponseError(
            f"定制发货服务码 {custom_delivery_service_code} 不在已选买保服务中"
        )
    return result


def build_custom_delivery_edit_body(
    schema: Mapping[str, object],
    service_code: str,
    *,
    fallback_description: Mapping[str, object] | None = None,
) -> tuple[dict[str, object], list[str], list[str], bool]:
    """从商品编辑Schema保留当前值，只把定制发货阶梯对齐到目标服务。"""
    raw_data = schema.get("data")
    if not isinstance(raw_data, Mapping):
        raise AlibabaResponseError("商品编辑Schema缺少data")

    form_values: dict[str, object] = {}
    for component_id, component in raw_data.items():
        if not isinstance(component_id, str) or not isinstance(component, Mapping):
            continue
        fields = component.get("fields")
        if isinstance(fields, Mapping) and "value" in fields:
            form_values[component_id] = deepcopy(fields["value"])

    description_restored = False
    current_description = form_values.get("description")
    if (
        fallback_description is not None
        and _description_has_html(fallback_description)
        and not _description_has_html(current_description)
    ):
        form_values["description"] = deepcopy(dict(fallback_description))
        description_restored = True

    buyer_protection = form_values.get("buyerProtection")
    if not isinstance(buyer_protection, dict):
        raise AlibabaResponseError("商品编辑Schema缺少buyerProtection.value")
    selected_services = buyer_protection.get("selectedServices")
    if not isinstance(selected_services, dict):
        raise AlibabaResponseError("商品买保数据缺少selectedServices")
    dsc_groups = selected_services.get("dsc")
    if not isinstance(dsc_groups, list):
        raise AlibabaResponseError("商品买保数据缺少dsc场景")

    step_group: dict[str, object] | None = None
    for group in dsc_groups:
        if isinstance(group, dict) and group.get("offerMode") == "step":
            step_group = group
            break
    if step_group is None:
        raise AlibabaResponseError("商品买保数据缺少发货服务阶梯")
    steps = step_group.get("steps")
    if not isinstance(steps, list) or not steps:
        raise AlibabaResponseError("商品买保数据缺少发货服务阶梯值")

    before = [
        str(step.get("value"))
        for step in steps
        if isinstance(step, Mapping) and step.get("value") not in (None, "")
    ]
    step_group["offerRapidProcess"] = False
    step_group["steps"] = [{"value": service_code, "from": 1}]
    steps = step_group["steps"]
    after = [
        str(step.get("value"))
        for step in steps
        if isinstance(step, Mapping) and step.get("value") not in (None, "")
    ]

    sps_codes = buyer_protection.get("spsCode")
    if isinstance(sps_codes, list) and service_code not in sps_codes:
        sps_codes.append(service_code)

    raw_global = schema.get("global")
    global_values = deepcopy(dict(raw_global)) if isinstance(raw_global, Mapping) else {}
    return (
        {"global": global_values, "formValues": form_values},
        before,
        after,
        description_restored,
    )


def _description_has_html(value: object) -> bool:
    """判断详情值是否包含已落盘的正文，拒绝 null 和字符串 "null"。"""
    if not isinstance(value, Mapping):
        return False
    advanced = value.get("advancedDetail")
    if isinstance(advanced, Mapping) and (advanced.get("contentUrl") or advanced.get("content")):
        return True
    detail_list = value.get("detailList")
    if not isinstance(detail_list, list):
        return False
    return any(
        isinstance(item, Mapping)
        and isinstance(item.get("content"), str)
        and item["content"].strip().lower() not in {"", "null"}
        for item in detail_list
    )
