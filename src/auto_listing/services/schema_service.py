"""解析 1688 发布 Schema 的 hierarchy、组件和属性约束。"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from copy import deepcopy
from typing import cast

from pydantic import JsonValue

from auto_listing.domain.errors import SchemaStructureError
from auto_listing.domain.marketplace import (
    NormalizedSchema,
    SchemaComponent,
    SchemaMergeResult,
    SchemaOption,
    SchemaProperty,
)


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
