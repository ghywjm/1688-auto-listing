"""1688 ``cbushelftime`` 组件的实时 Schema 提交契约。"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy


class ScheduledSaleContractError(ValueError):
    """表示定时开售组件值无法按实时 Schema 规范化。"""


def normalize_cbu_shelf_time(
    selected: object,
    fields: Mapping[str, object],
) -> dict[str, object]:
    """按实时 ``dataSource`` 规范化上架时间组件。

    当前 1688 Schema 只证明了 ``{"value": 1|2}`` 枚举结构。对于平台已经
    返回的非空 ``extValue``/``subText``，保留原值；不根据本地运营时间窗口
    自行生成日期、时间戳或扩展字段。
    """
    ui_type = str(fields.get("uiType") or "").lower()
    if ui_type and ui_type != "cbushelftime":
        raise ScheduledSaleContractError(f"上架时间组件类型不匹配：{ui_type}")

    raw = dict(selected) if isinstance(selected, Mapping) else {"value": selected}
    selected_value = raw.get("value")
    data_source = fields.get("dataSource")
    if not isinstance(data_source, list):
        raise ScheduledSaleContractError("上架时间 Schema 缺少 dataSource 选项")

    option = _find_option(data_source, selected_value)
    if option is None:
        raise ScheduledSaleContractError(
            f"上架时间值不在实时 Schema 选项中：{selected_value!r}"
        )

    result: dict[str, object] = {"value": option["value"]}
    for key in ("extValue", "subText"):
        if key in raw and raw[key] is not None:
            result[key] = deepcopy(raw[key])

    # 立即上架的历史 Schema 默认对象包含两个空占位字段，继续兼容该结构；
    # 定时开售则严格使用已验证的 value=2 形态，不带空时间字段。
    if option["value"] == 1 and not any(key in result for key in ("extValue", "subText")):
        default_value = fields.get("value")
        if isinstance(default_value, Mapping):
            for key in ("extValue", "subText"):
                if key in default_value:
                    result[key] = deepcopy(default_value[key])
    return result


def is_normalized_cbu_shelf_time(
    value: object,
    fields: Mapping[str, object],
) -> bool:
    """判断值是否已经符合实时 Schema 的上架时间提交形态。"""
    try:
        return isinstance(value, Mapping) and dict(value) == normalize_cbu_shelf_time(value, fields)
    except ScheduledSaleContractError:
        return False


def _find_option(data_source: list[object], selected_value: object) -> Mapping[str, object] | None:
    """按官方值或选项文本查找唯一 Schema 选项。"""
    selected_text = str(selected_value).strip()
    for option in data_source:
        if not isinstance(option, Mapping) or "value" not in option:
            continue
        if option["value"] == selected_value or str(option["value"]).strip() == selected_text:
            return option
        if str(option.get("text") or "").strip() == selected_text:
            return option
    return None
