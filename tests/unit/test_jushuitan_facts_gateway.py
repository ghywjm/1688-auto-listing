"""验证聚水潭 typed facts 适配器不经过本项目 HTTP 路由。"""

from unittest.mock import Mock

from auto_listing.adapters.jushuitan_facts_gateway import JushuitanFactsGatewayAdapter


def test_gateway_adapts_direct_client_result_to_typed_facts():
    """适配器应直接调用客户端并保留真实 SKU。"""
    client = Mock()
    client.query_skus_by_name.return_value = {
        "i_id": "PRODUCT-1",
        "datas": [{"sku_id": "SKU-1", "stock": 8}],
    }

    facts = JushuitanFactsGatewayAdapter(client).query_product_facts("手套")

    client.query_skus_by_name.assert_called_once_with("手套", exact_match=True)
    assert facts.product_code == "PRODUCT-1"
    assert facts.skus[0].sku_id == "SKU-1"
    assert facts.skus[0].stock == 8
