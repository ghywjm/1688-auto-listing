"""验证属性本地化第一阶段直接复用 CategoryService 和 JST typed facts。"""

from unittest.mock import Mock

from auto_listing.domain.marketplace import CategoryInfo
from auto_listing.services.attribute_local_workflow import AttributeLocalWorkflow
from auto_listing.services.category_service import CategoryService
from auto_listing.adapters.jushuitan_facts_gateway import JushuitanFactsGatewayAdapter


def _schema():
    """构造属性本地化所需的最小实时 Schema。"""
    return {
        "data": {
            "catProp": {"fields": {"dataSource": []}},
            "saleProp": {"fields": {"dataSource": []}},
        },
        "hierarchy": {
            "root": "catProp",
            "structure": {"catProp": [], "saleProp": []},
        },
    }


def test_local_workflow_directly_joins_category_and_jushuitan_facts():
    """本地属性编排应返回规范化 Schema 和 JST 真实 SKU。"""
    category_gateway = Mock()
    category_gateway.get_category.return_value = CategoryInfo(
        categoryID=1033061,
        name="橡皮擦",
        isLeaf=True,
        categoryType=3,
    )
    category_gateway.get_schema.return_value = _schema()
    category_service = CategoryService(category_gateway)

    jushuitan_client = Mock()
    jushuitan_client.query_skus_by_name.return_value = {
        "i_id": "ADXPC",
        "datas": [{"sku_id": "ADXPC-001", "stock": 1000}],
    }

    result = AttributeLocalWorkflow(
        category_service,
        JushuitanFactsGatewayAdapter(jushuitan_client),
    ).resolve("按动橡皮擦", 1033061)

    category_gateway.get_category.assert_called_once_with(1033061)
    category_gateway.get_schema.assert_called_once_with(1033061, "popular")
    jushuitan_client.query_skus_by_name.assert_called_once_with(
        "按动橡皮擦", exact_match=True
    )
    assert result.normalized_schema.category_id == 1033061
    assert result.jushuitan_facts is not None
    assert result.jushuitan_facts.skus[0].sku_id == "ADXPC-001"


def test_local_workflow_normalizes_peer_data_before_resolver():
    """本地编排传入同行原始数据时必须先得到规范化证据。"""
    category_gateway = Mock()
    category_gateway.get_category.return_value = CategoryInfo(
        categoryID=1033061,
        name="橡皮擦",
        isLeaf=True,
        categoryType=3,
    )
    category_gateway.get_schema.return_value = _schema()

    result = AttributeLocalWorkflow(CategoryService(category_gateway)).resolve(
        "按动橡皮擦",
        1033061,
        peer_data={
            "items": [
                {"peer_id": "p1", "attributes": {"材质": "塑料"}},
                {"peer_id": "p2", "attributes": {"材质": "塑料"}},
            ]
        },
    )

    assert result.peer_evidence is not None
    assert result.peer_evidence.peer_count == 2
    assert result.peer_evidence.candidates[0].occurrence_count == 2


def test_local_workflow_can_resolve_dynamic_schema_when_bodies_are_provided():
    """提供真实表单 body 时，本地编排应使用动态 Schema 收敛结果。"""
    category_gateway = Mock()
    category_gateway.get_category.return_value = CategoryInfo(
        categoryID=1033061,
        name="橡皮擦",
        isLeaf=True,
        categoryType=3,
    )
    category_gateway.get_schema.return_value = _schema()
    category_gateway.get_sub_schema.side_effect = [
        {"reload": False, "data": {"catProp": {"fields": {"dataSource": []}}}},
        {"reload": False, "data": {"catProp": {"fields": {"dataSource": []}}}},
    ]

    result = AttributeLocalWorkflow(CategoryService(category_gateway)).resolve(
        "按动橡皮擦",
        1033061,
        schema_data_bodies=[{"data": {}}, {"data": {}}],
    )

    assert result.normalized_schema.category_id == 1033061
    assert category_gateway.get_sub_schema.call_count == 2
