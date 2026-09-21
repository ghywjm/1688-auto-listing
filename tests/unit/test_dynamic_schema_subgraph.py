"""验证动态 Schema 子图的合并、reload 和收敛边界。"""

from unittest.mock import Mock

from auto_listing.domain.marketplace import CategoryInfo
from auto_listing.services.category_service import CategoryService
from auto_listing.services.dynamic_schema_subgraph import DynamicSchemaSubgraph


def _base_schema() -> dict[str, object]:
    """构造最小可解析的基础 Schema。"""
    return {
        "data": {
            "catProp": {"fields": {"dataSource": []}},
            "saleProp": {"fields": {"dataSource": []}},
        },
        "hierarchy": {"root": "layout", "structure": {"layout": ["catProp", "saleProp"]}},
    }


def _service() -> tuple[CategoryService, Mock]:
    """构造带可控 Schema 网关的类目服务。"""
    gateway = Mock()
    gateway.get_category.return_value = CategoryInfo(
        categoryID=1,
        name="测试类目",
        isLeaf=True,
        categoryType=3,
    )
    gateway.get_schema.return_value = _base_schema()
    return CategoryService(gateway), gateway


def test_dynamic_schema_stops_after_identical_hash():
    """相邻两轮 Schema 相同后应标记稳定并停止。"""
    service, gateway = _service()
    gateway.get_sub_schema.side_effect = [
        {"reload": False, "data": {"catProp": {"fields": {"dataSource": []}}}},
        {"reload": False, "data": {"catProp": {"fields": {"dataSource": []}}}},
    ]

    result = DynamicSchemaSubgraph(service).resolve(1, "popular", _base_schema(), [{}, {}])

    assert result.stable is True
    assert result.iterations == 2
    assert len(result.schema_hash_history) == 2


def test_dynamic_schema_reload_uses_full_schema_before_next_round():
    """reload=true 时必须丢弃局部响应并重新读取完整 Schema。"""
    service, gateway = _service()
    gateway.get_sub_schema.side_effect = [
        {"reload": True, "data": {"catProp": {"fields": {"label": "局部"}}}},
        {"reload": False, "data": {"catProp": {"fields": {"dataSource": []}}}},
    ]

    result = DynamicSchemaSubgraph(service).resolve(1, "popular", _base_schema(), [{}, {}])

    assert result.reload_count == 1
    assert gateway.get_schema.call_count == 1
    assert result.raw_schema == _base_schema()


def test_dynamic_schema_reload_forces_confirmation_when_only_one_body_is_given():
    """只有一轮输入时 reload 也必须再次提交同一组值确认完整 Schema。"""
    service, gateway = _service()
    gateway.get_sub_schema.side_effect = [
        {"reload": True, "data": {}},
        {"reload": False, "data": {"catProp": {"fields": {"dataSource": []}}}},
    ]

    result = DynamicSchemaSubgraph(service, max_iterations=2).resolve(
        1, "popular", _base_schema(), [{}]
    )

    assert result.stable is True
    assert result.iterations == 2
    assert gateway.get_sub_schema.call_count == 2
    assert gateway.get_sub_schema.call_args_list[0].args[2] == {}
    assert gateway.get_sub_schema.call_args_list[1].args[2] == {}
