"""从实时 Schema 构造交易和物流动态字段。"""

from collections.abc import Mapping

from auto_listing.domain.marketplace import NormalizedSchema


def build_dynamic_sections(
    schema: NormalizedSchema,
) -> tuple[dict[str, object], dict[str, object]]:
    """从实时 Schema 导出交易/物流字段，不预置业务选项。"""
    trade: dict[str, object] = {}
    logistics: dict[str, object] = {}
    core = {"title", "catProp", "saleProp", "skuTable", "primaryPicture", "description"}
    for component in schema.components:
        if component.component_id in core or not component.visible or component.readonly:
            continue
        ui_type = component.ui_type.lower()
        target = (
            logistics
            if any(token in ui_type for token in ("freight", "logistics", "address"))
            else trade
        )
        if ui_type == "cbu_official_logistics":
            target[component.label] = {
                "weight": "",
                "length": "",
                "width": "",
                "height": "",
            }
        else:
            target[component.label] = _component_value(component.rules)
    return trade, logistics


def _component_value(rules: Mapping[str, object]) -> object:
    """把 Schema 当前值转换为平台无关草稿值。"""
    raw_value = rules.get("value")
    selected = raw_value.get("value") if isinstance(raw_value, Mapping) else raw_value
    data_source = rules.get("dataSource")
    if isinstance(data_source, list):
        for option in data_source:
            if isinstance(option, Mapping) and option.get("value") == selected:
                return str(option.get("text") or selected or "")
    if isinstance(raw_value, Mapping):
        if "unit" in raw_value:
            return str(raw_value.get("unit") or "")
        return dict(raw_value)
    return raw_value if raw_value is not None else ""
