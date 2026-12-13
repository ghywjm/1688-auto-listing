"""解析 1688 发布 Schema 的 hierarchy、组件和属性约束。"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from copy import deepcopy
from typing import cast
from urllib.parse import parse_qs, urlparse

from pydantic import JsonValue

from auto_listing.domain.errors import SchemaStructureError
from auto_listing.domain.marketplace import (
    NormalizedSchema,
    SchemaComponent,
    SchemaMergeResult,
    SchemaOption,
    SchemaProperty,
)


def collect_child_property_queries(
    sub_schema: Mapping[str, object],
    data_body: Mapping[str, object],
) -> list[str]:
    """收集本轮已填写父属性需要调用的异步子属性查询类型。"""
    properties = _optional_cat_property_data_source(sub_schema)
    raw_data = data_body.get("data")
    raw_cat_prop = raw_data.get("catProp") if isinstance(raw_data, Mapping) else None
    values = raw_cat_prop if isinstance(raw_cat_prop, Mapping) else {}
    queries: list[str] = []
    seen: set[str] = set()
    for prop in properties:
        name = prop.get("name")
        raw_async = prop.get("async")
        if not isinstance(name, str) or not _is_filled_property_value(values.get(name)):
            continue
        if not isinstance(raw_async, Mapping):
            continue
        child_prop_url = raw_async.get("childPropUrl")
        if not isinstance(child_prop_url, str) or not child_prop_url.strip():
            continue
        opt_types = [
            item.strip()
            for item in parse_qs(urlparse(child_prop_url).query).get("optType", [])
            if item.strip()
        ]
        if len(opt_types) != 1:
            raise SchemaStructureError(f"属性 {name} 的 childPropUrl 缺少唯一 optType")
        opt_type = opt_types[0]
        # cbuRender 是发布后台的页面渲染动作，getSubSchema 已经返回其联动属性；
        # 它不是 product.asyncQueryInfo.getInfo 接受的查询类型。
        if opt_type == "cbuRender":
            continue
        if opt_type not in seen:
            seen.add(opt_type)
            queries.append(opt_type)
    return queries


def merge_child_property_schema(
    sub_schema: Mapping[str, object],
    async_result: Mapping[str, object],
) -> dict[str, object]:
    """把异步查询返回的下一层普通属性合并到 SubSchema。"""
    merged = deepcopy(dict(sub_schema))
    target = _cat_property_data_source(merged)
    children = _extract_async_child_properties(async_result)
    for child in children:
        matched_index = _matching_property_index(target, child)
        cloned = deepcopy(dict(child))
        if matched_index is None:
            target.append(cloned)
        else:
            target[matched_index] = cloned
    return merged


def _optional_cat_property_data_source(
    value: Mapping[str, object],
) -> list[dict[str, object]]:
    """读取 catProp.fields.dataSource；缺失整段结构时视为无普通属性。"""
    raw_data = value.get("data")
    raw_cat_prop = raw_data.get("catProp") if isinstance(raw_data, Mapping) else None
    if not isinstance(raw_cat_prop, Mapping):
        return []
    raw_fields = raw_cat_prop.get("fields")
    raw_source = raw_fields.get("dataSource") if isinstance(raw_fields, Mapping) else None
    if raw_source is None:
        return []
    if not isinstance(raw_source, list) or not all(isinstance(item, dict) for item in raw_source):
        raise SchemaStructureError("SubSchema catProp.fields.dataSource 必须是对象数组")
    return cast(list[dict[str, object]], raw_source)


def _cat_property_data_source(value: Mapping[str, object]) -> list[dict[str, object]]:
    """读取可修改的 catProp.fields.dataSource 属性数组。"""
    raw_data = value.get("data")
    raw_cat_prop = raw_data.get("catProp") if isinstance(raw_data, Mapping) else None
    raw_fields = raw_cat_prop.get("fields") if isinstance(raw_cat_prop, Mapping) else None
    raw_source = raw_fields.get("dataSource") if isinstance(raw_fields, Mapping) else None
    if not isinstance(raw_source, list) or not all(isinstance(item, dict) for item in raw_source):
        raise SchemaStructureError("SubSchema catProp.fields.dataSource 必须是对象数组")
    return cast(list[dict[str, object]], raw_source)


def _extract_async_child_properties(
    value: Mapping[str, object],
) -> list[dict[str, object]]:
    """从异步查询的常见 Schema 包装中提取子属性数组。"""
    candidates: list[object] = [value]
    raw_data = value.get("data")
    if isinstance(raw_data, Mapping):
        candidates.append(raw_data)
    for candidate in list(candidates):
        if isinstance(candidate, Mapping) and isinstance(candidate.get("catProp"), Mapping):
            candidates.append(candidate["catProp"])
    for candidate in list(candidates):
        if isinstance(candidate, Mapping) and isinstance(candidate.get("fields"), Mapping):
            candidates.append(candidate["fields"])
    for candidate in candidates:
        if not isinstance(candidate, Mapping):
            continue
        raw_source = candidate.get("dataSource")
        if isinstance(raw_source, list) and all(isinstance(item, dict) for item in raw_source):
            return cast(list[dict[str, object]], raw_source)
    raise SchemaStructureError("异步子属性响应缺少 catProp.fields.dataSource")


def _matching_property_index(
    properties: list[dict[str, object]],
    candidate: Mapping[str, object],
) -> int | None:
    """按 name 优先、propertyId 兜底查找已有属性位置。"""
    name = candidate.get("name")
    property_id = candidate.get("propertyId")
    for index, prop in enumerate(properties):
        if isinstance(name, str) and name and prop.get("name") == name:
            return index
    if property_id not in (None, ""):
        for index, prop in enumerate(properties):
            if prop.get("propertyId") == property_id:
                return index
    return None


def _is_filled_property_value(value: object) -> bool:
    """判断普通属性提交值是否已填写，同时保留数字零和布尔假。"""
    if isinstance(value, Mapping) and "value" in value:
        return value.get("value") not in (None, "", [], {})
    if isinstance(value, list):
        return any(_is_filled_property_value(item) for item in value)
    return value not in (None, "", [], {})


def collect_active_component_ids(schema: Mapping[str, object]) -> list[str]:
    """按 hierarchy 页面顺序递归收集实际存在于 data 的组件 ID。"""
    raw_data = schema.get("data")
    raw_hierarchy = schema.get("hierarchy")
    if not isinstance(raw_data, Mapping) or not isinstance(raw_hierarchy, Mapping):
        raise SchemaStructureError("Schema 缺少 data 或 hierarchy 对象")
    root = raw_hierarchy.get("root")
    structure = raw_hierarchy.get("structure")
    if not isinstance(root, str) or not isinstance(structure, Mapping):
        raise SchemaStructureError("Schema hierarchy 缺少 root 或 structure")

    active_ids: list[str] = []
    seen_components: set[str] = set()
    visiting_blocks: set[str] = set()

    def visit(node_id: str) -> None:
        """递归展开布局块，并检测当前递归路径中的结构环。"""
        if node_id in structure:
            if node_id in visiting_blocks:
                raise SchemaStructureError(f"Schema hierarchy 存在环：{node_id}")
            children = structure[node_id]
            if not isinstance(children, list):
                raise SchemaStructureError(f"Schema 布局块 {node_id} 的子节点不是数组")
            visiting_blocks.add(node_id)
            for child in children:
                if isinstance(child, str):
                    visit(child)
            visiting_blocks.remove(node_id)
            return
        if node_id in raw_data and node_id not in seen_components:
            seen_components.add(node_id)
            active_ids.append(node_id)

    visit(root)
    return active_ids


def parse_schema(
    schema: dict[str, object],
    *,
    category_id: int,
    scene: str,
) -> NormalizedSchema:
    """把 1688 原始 Schema 转换为稳定且可序列化的标准模型。"""
    active_component_ids = collect_active_component_ids(schema)
    raw_data = schema["data"]
    if not isinstance(raw_data, Mapping):
        raise SchemaStructureError("Schema data 必须是对象")

    components = [
        _normalize_component(component_id, raw_data[component_id])
        for component_id in active_component_ids
    ]
    item_properties = _normalize_property_group(raw_data.get("catProp"))
    sale_properties = _normalize_property_group(raw_data.get("saleProp"))
    context_path = _context_path(schema)
    schema_hash = _schema_hash(schema)
    return NormalizedSchema(
        category_id=category_id,
        scene=scene,
        context_path=context_path,
        active_component_ids=active_component_ids,
        components=components,
        item_properties=item_properties,
        sale_properties=sale_properties,
        schema_hash=schema_hash,
    )


def category_property_visibility(
    schema: NormalizedSchema,
    property_texts: Mapping[str, str | None],
) -> dict[str, bool]:
    """按官方 cat-prop 联动语法计算普通属性的当前可见性。"""
    visibility = {
        prop.name: prop.rules.get("propVisible") is not False for prop in schema.item_properties
    }
    component = next((item for item in schema.components if item.component_id == "catProp"), None)
    rule = component.rules.get("cascadeRule", "") if component else ""
    if not isinstance(rule, str) or not rule:
        return visibility
    selected = {}
    properties = {str(prop.property_id): prop for prop in schema.item_properties}
    for prop in schema.item_properties:
        text = property_texts.get(prop.name) or ""
        multiple = (
            prop.ui_type.lower() == "checkbox"
            or prop.field_type == "multi_enum"
            or (prop.max_items or 0) > 1
        )
        texts = text.split(",") if multiple else [text]
        selected[prop.name] = {
            re.sub(r"^(.+):(\d+(?:\.\d{1,2})?)%?$", r"\1", value.strip()).strip()
            for value in texts
            if value.strip()
        }
    # 与官方 cbu-cat-prop/0.3.42 一致，^ 连接 AND 条件，~ 连接候选文本。
    for expression in rule.split("$"):
        parts = expression.strip().split("=")
        if len(parts) != 2:
            continue
        condition_text, target_id = parts
        conditions = []
        for condition in condition_text.split("^"):
            parts = condition.split(":")
            if len(parts) >= 2 and parts[0] and parts[1]:
                parent = properties.get(parts[0].strip())
                allowed = {text.strip() for text in parts[1].split("~") if text.strip()}
                conditions.append(bool(parent and selected[parent.name] & allowed))
        target = properties.get(target_id.strip())
        if target and conditions:
            visibility[target.name] = all(conditions)
    return visibility


def merge_sub_schema(
    base_schema: dict[str, object],
    sub_schema: dict[str, object],
) -> SchemaMergeResult:
    """合并 getSubSchema 返回组件，或标记需要重新获取完整 Schema。"""
    base_copy = deepcopy(base_schema)
    if sub_schema.get("reload") is True:
        # reload 表示服务器要求完整重载，不能把局部 data 误当成完整 Schema。
        return SchemaMergeResult(merged_schema=base_copy, requires_full_reload=True)

    base_data = base_copy.get("data")
    sub_data = sub_schema.get("data")
    if not isinstance(base_data, dict) or not isinstance(sub_data, Mapping):
        raise SchemaStructureError("getSubSchema 合并要求基础和增量 data 都是对象")
    for component_id, component in sub_data.items():
        base_data[str(component_id)] = deepcopy(component)
    for top_level in ("global", "hierarchy"):
        incoming = sub_schema.get(top_level)
        if isinstance(incoming, Mapping):
            existing = base_copy.get(top_level)
            if isinstance(existing, dict):
                _deep_merge(existing, incoming)
            else:
                base_copy[top_level] = deepcopy(incoming)
    return SchemaMergeResult(merged_schema=base_copy, requires_full_reload=False)


def _deep_merge(target: dict[str, object], incoming: Mapping[str, object]) -> None:
    """递归合并 getSubSchema 的局部全局/布局变化。"""
    for key, value in incoming.items():
        current = target.get(str(key))
        if isinstance(current, dict) and isinstance(value, Mapping):
            _deep_merge(current, value)
        else:
            target[str(key)] = deepcopy(value)


def _normalize_component(component_id: str, raw_component: object) -> SchemaComponent:
    """把单个顶层组件的通用 fields 约束转换为标准模型。"""
    if not isinstance(raw_component, Mapping):
        raise SchemaStructureError(f"Schema 组件 {component_id} 必须是对象")
    raw_fields = raw_component.get("fields")
    if not isinstance(raw_fields, Mapping):
        raw_fields = {}
    return SchemaComponent(
        component_id=component_id,
        component_type=str(raw_component.get("type") or ""),
        ui_type=str(raw_fields.get("uiType") or ""),
        label=str(raw_fields.get("label") or component_id),
        required=bool(raw_fields.get("required", False)),
        visible=bool(raw_fields.get("visible", True)),
        readonly=bool(raw_fields.get("readonly", False)),
        max_items=_optional_int(raw_fields.get("maxItems")),
        max_length=_optional_int(raw_fields.get("maxLength")),
        precision=_optional_int(raw_fields.get("precision")),
        rules=_json_rules(raw_fields),
    )


def _normalize_property_group(raw_component: object) -> list[SchemaProperty]:
    """解析 catProp 或 saleProp 组件 fields.dataSource 中的属性定义。"""
    if not isinstance(raw_component, Mapping):
        return []
    raw_fields = raw_component.get("fields")
    if not isinstance(raw_fields, Mapping):
        return []
    data_source = raw_fields.get("dataSource")
    if not isinstance(data_source, list):
        return []
    return [_normalize_property(item) for item in data_source if isinstance(item, Mapping)]


def _normalize_property(raw_property: Mapping[str, object]) -> SchemaProperty:
    """把一个普通属性或销售属性定义转换为标准模型。"""
    name = str(raw_property.get("name") or "")
    property_id = raw_property.get("propertyId")
    if not isinstance(property_id, int):
        try:
            property_id = int(name.removeprefix("p-"))
        except ValueError as exc:
            raise SchemaStructureError(f"属性 {name} 缺少合法 propertyId") from exc
    raw_options = raw_property.get("dataSource")
    options: list[SchemaOption] = []
    if isinstance(raw_options, list):
        for raw_option in raw_options:
            if not isinstance(raw_option, Mapping) or "value" not in raw_option:
                continue
            options.append(
                SchemaOption(
                    value=raw_option["value"],
                    text=str(raw_option.get("text") or ""),
                )
            )
    return SchemaProperty(
        name=name,
        property_id=property_id,
        label=str(raw_property.get("label") or name),
        ui_type=str(raw_property.get("uiType") or ""),
        field_type=str(raw_property.get("fieldType") or ""),
        prop_type=str(raw_property.get("propType") or ""),
        required=bool(raw_property.get("required", False)),
        customizable=bool(raw_property.get("customizable", False)),
        max_items=_optional_int(raw_property.get("maxItems")),
        max_length=_optional_int(raw_property.get("maxLength")),
        support_img=bool(raw_property.get("supportImg", False)),
        options=options,
        rules=_json_rules(raw_property),
    )


def _json_rules(value: Mapping[str, object]) -> dict[str, JsonValue]:
    """保留官方 Schema 的完整 JSON 规则，避免后续再猜字段。"""
    try:
        cloned = json.loads(json.dumps(dict(value), ensure_ascii=False))
    except (TypeError, ValueError) as exc:
        raise SchemaStructureError("Schema 规则包含不可序列化数据") from exc
    if not isinstance(cloned, dict):
        raise SchemaStructureError("Schema 规则必须是对象")
    return cast(dict[str, JsonValue], cloned)


def _optional_int(value: object) -> int | None:
    """把可选数字约束规范为整数，缺失或非法时返回空值。"""
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return None


def _context_path(schema: Mapping[str, object]) -> str:
    """读取 global.systemParam.contextPath，缺失时返回空字符串。"""
    raw_global = schema.get("global")
    if not isinstance(raw_global, Mapping):
        return ""
    system_param = raw_global.get("systemParam")
    if not isinstance(system_param, Mapping):
        return ""
    return str(system_param.get("contextPath") or "")


def _schema_hash(schema: Mapping[str, object]) -> str:
    """对完整原始 Schema 的规范 JSON 计算稳定 SHA-256。"""
    canonical_json = json.dumps(
        schema,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical_json.encode("utf-8")).hexdigest().upper()
