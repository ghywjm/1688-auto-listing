"""验证 Phase 3 属性事实解析和来源优先级。"""

from decimal import Decimal

import pytest

from auto_listing.domain.attribute_facts import PeerAttributeCandidate
from auto_listing.services.attribute_fact_resolver import (
    InitialAttributeResolver,
    ListingPolicyConfig,
)
from auto_listing.services.jushuitan_fact_service import JushuitanFactService
from auto_listing.services.schema_service import parse_schema


def _schema():
    """构造包含普通属性选项的最小实时 Schema。"""
    return parse_schema(
        {
            "data": {
                "catProp": {
                    "fields": {
                        "dataSource": [
                            {
                                "name": "material",
                                "propertyId": 1,
                                "label": "材质",
                                "uiType": "select",
                                "fieldType": "single",
                                "propType": "normal",
                                "required": True,
                                "customizable": False,
                                "dataSource": [
                                    {"value": "steel", "text": "304不锈钢"},
                                    {"value": "plastic", "text": "塑料"},
                                ],
                            }
                        ]
                    }
                },
                "saleProp": {"fields": {"dataSource": []}},
            },
            "hierarchy": {
                "root": "catProp",
                "structure": {"catProp": [], "saleProp": []},
            },
        },
        category_id=1033061,
        scene="popular",
    )


def test_jushuitan_facts_are_typed_and_preserve_real_sku_values():
    """JST 结果应保留真实 SKU、库存、价格和件重尺。"""
    facts = JushuitanFactService().parse_product_facts(
        "按动橡皮擦",
        {
            "i_id": "ADXPC",
            "datas": [
                {
                    "sku_id": "ADXPC-001",
                    "properties_value": "红色",
                    "cost": "0.58",
                    "purchase_price": "0.48",
                    "price": "0.75",
                    "stock": 1000,
                    "weight": 27,
                    "length": 10.7,
                    "width": 1.8,
                    "height": 1.5,
                    "attributes": {"材质": "304不锈钢"},
                }
            ],
        },
    )

    sku = facts.skus[0]
    assert sku.sku_code == "ADXPC-001"
    assert sku.cost_price == Decimal("0.58")
    assert sku.purchase_price == Decimal("0.48")
    assert sku.stock == 1000
    assert sku.weight_g == Decimal("27")
    assert sku.attributes["材质"] == "304不锈钢"


def test_fixed_policy_wins_over_jushuitan_and_peer():
    """固定策略必须优先于 JST 和同行候选。"""
    facts = JushuitanFactService().parse_product_facts(
        "按动橡皮擦",
        {
            "datas": [
                {
                    "sku_id": "SKU-1",
                    "attributes": {"材质": "塑料"},
                }
            ]
        },
    )
    candidates = [
        PeerAttributeCandidate(
            property_name="material",
            value_text="304不锈钢",
            occurrence_count=10,
        )
    ]
    resolver = InitialAttributeResolver(ListingPolicyConfig({"材质": "304不锈钢"}))

    resolved = resolver.resolve_item_properties(_schema(), facts, candidates)

    assert resolved["material"].value == "steel"
    assert resolved["material"].source == "fixed"


def test_jushuitan_wins_over_peer_when_no_fixed_policy():
    """没有固定策略时，JST 一致事实必须优先于同行候选。"""
    facts = JushuitanFactService().parse_product_facts(
        "按动橡皮擦",
        {
            "datas": [
                {
                    "sku_id": "SKU-1",
                    "attributes": {"材质": "塑料"},
                }
            ]
        },
    )
    resolver = InitialAttributeResolver()

    resolved = resolver.resolve_item_properties(
        _schema(),
        facts,
        [PeerAttributeCandidate(property_name="material", value_text="304不锈钢")],
    )

    assert resolved["material"].value == "plastic"
    assert resolved["material"].source == "jushuitan"


def test_invalid_jushuitan_sku_is_rejected():
    """缺少真实 SKU 标识时不得生成属性事实。"""
    with pytest.raises(ValueError, match="sku_id"):
        JushuitanFactService().parse_product_facts(
            "按动橡皮擦",
            {"datas": [{"stock": 1}]},
        )
