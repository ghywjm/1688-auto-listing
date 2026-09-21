"""覆盖用户脚本的业务边界，不以节点存在作为完成依据。"""
import json
from decimal import Decimal

import pytest

from auto_listing.services.peer_attribute_normalizer import PeerAttributeNormalizer
from auto_listing.services.jushuitan_fact_service import JushuitanFactService


def test_cleaning_keeps_business_dimensions_and_stops_at_matrix():
    products = [
        {"search_rank": 2, "capture_status": "failed", "attributes": [{"name": "材质", "value": "假"}]},
        {"search_rank": 1, "attributes": [
            {"name": "颜色", "value": "红色、蓝色", "order": 1},
            {"name": "尺寸", "value": "20cm", "order": 2},
            {"name": "品牌", "value": "A", "order": 3},
            {"name": "品牌", "value": "A", "order": 4},
            {"name": "价格", "value": "销量", "order": 5},
            {"name": "产地", "value": "义乌", "order": 6},
            {"name": "颜色", "value": "尺码", "order": 7},
            {"name": "红色", "value": "M", "order": 8},
            {"name": "蓝色", "value": "L", "order": 9},
            {"name": "材质", "value": "不应保留", "order": 10},
        ]},
        {"search_rank": 3, "attributes": [{"name": "品牌", "value": "A"}]},
        {"search_rank": 4, "attributes": []},
    ]
    result = PeerAttributeNormalizer().normalize(json.dumps({"data": {"result": {"products": products}}}))
    assert result.peer_count == 2
    values = {(c.property_name, c.value_text) for c in result.candidates}
    assert ("尺寸", "20cm") in values
    assert ("产地", "义乌") in values
    assert not any(name in {"红色", "蓝色", "价格", "材质"} for name, _ in values)
    brand = next(c for c in result.candidates if c.property_name == "品牌")
    assert brand.occurrence_count == 2
    assert brand.attribute_row_count == 2
    assert result.products[0]["peer_id"] == "peer_01"


def test_jushuitan_preserves_real_dimensions_volume_and_base_price():
    result = JushuitanFactService().parse_product_facts("商品", {"datas": [{
        "sku_id": "A", "i_id": "P", "cost_price": "1.25", "base_price": "3",
        "l": "2", "w": "3", "h": "4", "volume": "24", "weight": "5",
    }]})
    assert result.product_code == "P"
    assert result.skus[0].sale_price == Decimal("3")
    assert result.skus[0].length_cm == Decimal("2")
    assert result.skus[0].volume == Decimal("24")


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity"])
def test_jushuitan_rejects_non_finite_numbers(value):
    with pytest.raises(ValueError):
        JushuitanFactService().parse_product_facts("商品", {"datas": [{"sku_id": "A", "cost_price": value}]})
