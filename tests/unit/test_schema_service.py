"""验证 1688 Schema hierarchy、属性标准化和稳定哈希。"""

import json
from pathlib import Path

import pytest

from auto_listing.domain.errors import SchemaStructureError
from auto_listing.services.schema_service import (
    collect_active_component_ids,
    collect_child_property_queries,
    merge_child_property_schema,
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


def _sub_schema_with_parent(child_prop_url: str) -> dict[str, object]:
    """构造带指定 childPropUrl 的父属性动态 Schema。"""
    return {
        "reload": False,
        "data": {
            "catProp": {
                "fields": {
                    "dataSource": [
                        {
                            "name": "p-2176",
                            "propertyId": 2176,
                            "label": "品牌",
                            "async": {"childPropUrl": child_prop_url},
                        }
                    ]
                }
            }
        },
    }


def _async_child_result(properties: list[dict[str, object]]) -> dict[str, object]:
    """把子属性数组包进异步查询的常见 Schema 结构。"""
    return {"data": {"catProp": {"fields": {"dataSource": properties}}}}


def test_collect_child_property_queries_only_for_filled_parents() -> None:
    """验证只有已填写且带唯一 optType 的父属性才产生查询。"""
    sub_schema = _sub_schema_with_parent(
        "/popular/simpleAsyncRender.htm?optType=cbuRender&catId=125748004"
    )
    data_body = {"data": {"catProp": {"p-2176": {"value": 4363356}}}}

    assert collect_child_property_queries(sub_schema, data_body) == ["cbuRender"]


def test_collect_child_property_queries_preserves_zero_and_false() -> None:
    """验证数字零和布尔假被视为已填写值。"""
    sub_schema = _sub_schema_with_parent(
        "/popular/simpleAsyncRender.htm?optType=cbuRender"
    )

    assert collect_child_property_queries(
        sub_schema, {"data": {"catProp": {"p-2176": {"value": 0}}}}
    ) == ["cbuRender"]
    assert collect_child_property_queries(
        sub_schema, {"data": {"catProp": {"p-2176": {"value": False}}}}
    ) == ["cbuRender"]


def test_collect_child_property_queries_skips_empty_values() -> None:
    """验证空字符串、空数组和空对象不触发异步查询。"""
    sub_schema = _sub_schema_with_parent(
        "/popular/simpleAsyncRender.htm?optType=cbuRender"
    )

    for empty in ("", [], {}, None):
        data_body = {"data": {"catProp": {"p-2176": {"value": empty}}}}
        assert collect_child_property_queries(sub_schema, data_body) == []


def test_collect_child_property_queries_deduplicates_shared_opt_type() -> None:
    """验证多个父属性共用同一 optType 时只查询一次。"""
    sub_schema = {
        "data": {
            "catProp": {
                "fields": {
                    "dataSource": [
                        {
                            "name": "p-2176",
                            "async": {
                                "childPropUrl": (
                                    "/popular/simpleAsyncRender.htm?optType=cbuRender"
                                )
                            },
                        },
                        {
                            "name": "p-100124790",
                            "async": {
                                "childPropUrl": (
                                    "/popular/simpleAsyncRender.htm?optType=cbuRender"
                                )
                            },
                        },
                    ]
                }
            }
        }
    }
    data_body = {
        "data": {
            "catProp": {
                "p-2176": {"value": 1},
                "p-100124790": {"value": 2},
            }
        }
    }

    assert collect_child_property_queries(sub_schema, data_body) == ["cbuRender"]


def test_collect_child_property_queries_without_cat_prop_returns_empty() -> None:
    """验证 SubSchema 无 catProp 段时安全返回空查询列表。"""
    sub_schema = {"reload": False, "data": {"skuTable": {"fields": {}}}}

    assert collect_child_property_queries(sub_schema, {"data": {}}) == []


def test_collect_child_property_queries_rejects_missing_opt_type() -> None:
    """验证 childPropUrl 缺少唯一 optType 时报结构错误。"""
    sub_schema = _sub_schema_with_parent("/popular/simpleAsyncRender.htm?catId=1")
    data_body = {"data": {"catProp": {"p-2176": {"value": 1}}}}

    with pytest.raises(SchemaStructureError, match="optType"):
        collect_child_property_queries(sub_schema, data_body)


def test_merge_child_property_schema_appends_new_child() -> None:
    """验证新增子属性按远程顺序追加到父属性之后。"""
    sub_schema = _sub_schema_with_parent(
        "/popular/simpleAsyncRender.htm?optType=cbuRender"
    )
    async_result = _async_child_result(
        [{"name": "p-9999", "propertyId": 9999, "label": "系列"}]
    )

    merged = merge_child_property_schema(sub_schema, async_result)

    data_source = merged["data"]["catProp"]["fields"]["dataSource"]
    assert [prop["name"] for prop in data_source] == ["p-2176", "p-9999"]


def test_merge_child_property_schema_overrides_same_name() -> None:
    """验证同名子属性覆盖旧定义而不是重复追加。"""
    sub_schema = _sub_schema_with_parent(
        "/popular/simpleAsyncRender.htm?optType=cbuRender"
    )
    async_result = _async_child_result(
        [{"name": "p-2176", "propertyId": 2176, "label": "品牌（覆盖）"}]
    )

    merged = merge_child_property_schema(sub_schema, async_result)

    data_source = merged["data"]["catProp"]["fields"]["dataSource"]
    assert [prop["name"] for prop in data_source] == ["p-2176"]
    assert data_source[0]["label"] == "品牌（覆盖）"


def test_merge_child_property_schema_deduplicates_by_property_id() -> None:
    """验证子属性无同名但同 propertyId 时按 propertyId 覆盖。"""
    sub_schema = {
        "data": {
            "catProp": {
                "fields": {
                    "dataSource": [{"name": "p-2176", "propertyId": 2176, "label": "旧"}]
                }
            }
        }
    }
    async_result = _async_child_result(
        [{"name": "brand", "propertyId": 2176, "label": "新"}]
    )

    merged = merge_child_property_schema(sub_schema, async_result)

    data_source = merged["data"]["catProp"]["fields"]["dataSource"]
    assert len(data_source) == 1
    assert data_source[0]["label"] == "新"


def test_merge_child_property_schema_rejects_missing_data_source() -> None:
    """验证异步响应缺少可识别子属性数组时报结构错误。"""
    sub_schema = _sub_schema_with_parent(
        "/popular/simpleAsyncRender.htm?optType=cbuRender"
    )

    with pytest.raises(SchemaStructureError, match="子属性"):
        merge_child_property_schema(sub_schema, {"data": {}})
