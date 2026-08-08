"""验证 1688 Schema hierarchy、属性标准化和稳定哈希。"""

import json
from pathlib import Path

import pytest

from auto_listing.domain.errors import SchemaStructureError
from auto_listing.services.schema_service import (
    collect_active_component_ids,
    merge_sub_schema,
    parse_schema,
)


FIXTURE_ROOT = Path(__file__).resolve().parents[1] / "fixtures"


def _load_schema_fixture(name: str) -> dict[str, object]:
    """读取指定 UTF-8 Schema 成功夹具。"""
    return json.loads((FIXTURE_ROOT / name).read_text(encoding="utf-8"))


def test_collect_active_component_ids_preserves_layout_order() -> None:
    """验证 hierarchy 递归展开后只保留 data 中组件并按页面顺序去重。"""
    schema = {
        "data": {"title": {}, "catProp": {}, "unused": {}},
        "hierarchy": {
            "root": "layout",
            "structure": {
                "layout": ["block", "title"],
                "block": ["title", "missing", "catProp"],
            },
        },
    }

    assert collect_active_component_ids(schema) == ["title", "catProp"]


def test_collect_active_component_ids_rejects_structure_cycle() -> None:
    """验证 hierarchy 存在环时立即失败而不是无限递归。"""
    schema = {
        "data": {},
        "hierarchy": {
            "root": "layout",
            "structure": {"layout": ["block"], "block": ["layout"]},
        },
    }

    with pytest.raises(SchemaStructureError, match="环"):
        collect_active_component_ids(schema)


def test_parse_verified_schema_extracts_release_constraints() -> None:
    """验证成功结果可以解析出标题、主图、普通属性和销售属性约束。"""
    raw_schema = _load_schema_fixture("parsed_schema.json")

    normalized = parse_schema(raw_schema, category_id=125748004, scene="popular")

    components = {item.component_id: item for item in normalized.components}
    assert normalized.category_id == 125748004
    assert normalized.context_path == "/popular"
    assert components["title"].max_length == 60
    assert components["primaryPicture"].max_items == 5
    assert components["title"].rules["maxLength"] == 60
    assert len(normalized.item_properties) == 14
    assert sum(item.required for item in normalized.item_properties) == 10
    assert [item.name for item in normalized.sale_properties] == ["p-1234", "p-3216"]
    assert normalized.sale_properties[0].support_img is True
    assert normalized.sale_properties[0].rules["supportImg"] is True


def test_parse_schema_hash_is_stable() -> None:
    """验证同一原始 Schema 重复解析会产生相同 SHA-256。"""
    raw_schema = _load_schema_fixture("parsed_schema.json")

    first = parse_schema(raw_schema, category_id=125748004, scene="popular")
    second = parse_schema(raw_schema, category_id=125748004, scene="popular")

    assert first.schema_hash == second.schema_hash
    assert len(first.schema_hash) == 64


def test_merge_sub_schema_updates_component_without_mutating_base() -> None:
    """验证增量结果只替换返回组件并保留基础 Schema 与输入对象。"""
    raw_schema = _load_schema_fixture("parsed_schema.json")
    raw_sub_schema = _load_schema_fixture("sub_schema.json")
    original_title = raw_schema["data"]["title"]
    original_sku_table = raw_schema["data"]["skuTable"]

    result = merge_sub_schema(raw_schema, raw_sub_schema)

    assert result.requires_full_reload is False
    assert result.merged_schema["data"]["title"] == original_title
    assert result.merged_schema["data"]["skuTable"] == raw_sub_schema["data"]["skuTable"]
    assert raw_schema["data"]["skuTable"] == original_sku_table


def test_merge_sub_schema_marks_reload_without_using_partial_data() -> None:
    """验证 reload=true 时要求重新获取完整 Schema 而不拼接不完整数据。"""
    base = {"global": {"systemParam": {"catId": 1}}, "data": {"title": {}}}
    partial = {"reload": True, "data": {"title": {"fields": {"label": "新标题"}}}}

    result = merge_sub_schema(base, partial)

    assert result.requires_full_reload is True
    assert result.merged_schema == base


