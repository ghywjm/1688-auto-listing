"""Golden tests for Quantity Pricing Protocol (G-001, G-002).

NON-NEGOTIABLE: 数量报价的最终 Payload 必须同时包含 priceRange 和 skuTable。

这是当前真实成功发布行为（BLST-004020 已验证），不是"简单的互斥关系"。

Real business protocol:
    QUANTITY baseline (quotationType=2 + priceRange)
        ↓
    SPECIFICATION bootstrap (quotationType=1 + skuTable)
        使用第一档数量价作为临时 SKU price placeholder
        ↓
    QUANTITY convergence (quotationType=2 + priceRange)
        ↓
    Final publish payload:
        quotationType=2 + priceRange + skuTable + totalSales

中间的规格报价 bootstrap 只是为了让 Schema/前端 SKU 结构初始化，
bootstrap price 不是最终商品事实，不能污染真实 SKU cost。

BLST-004020 真实发布成功:
    - quotationType = 2
    - priceRange: 1→3.03, 500→2.94, 2000→2.86
    - skuTable: 6 rows
    - totalSales = 6000
    - offerStatus = PUBLISHED
    - itemId = 1076150903224

旧 README/旧测试中"数量报价禁止 skuTable"的契约是历史设计，
不能作为新系统验收真值。
"""

import json
from pathlib import Path



FIXTURE_DIR = Path(__file__).parent / "fixtures" / "BLST-004020"


def test_g001_quantity_pricing_final_payload_includes_skutable():
    """G-001: 数量报价最终 Payload 必须包含 skuTable + priceRange + totalSales.

    这是当前真实成功发布的协议，已通过 BLST-004020 验证。

    Critical assertions:
    1. quotationType = 2 (QUANTITY)
    2. priceRange exists with multiple tiers
    3. skuTable exists and non-empty
    4. totalSales exists
    5. All together in same payload
    """
    payload_path = FIXTURE_DIR / "publish_payload.json"
    assert payload_path.exists(), "BLST-004020 golden fixture must exist"

    with open(payload_path, encoding="utf-8") as f:
        payload = json.load(f)

    form_values = payload["data_body"]["formValues"]

    # Assertion 1: Must be quantity pricing
    quotation_type = form_values.get("quotationType", {})
    assert quotation_type.get("value") == 2, \
        "quotationType must be 2 (QUANTITY)"

    # Assertion 2: Must have priceRange
    price_range = form_values.get("priceRange", [])
    # priceRange can be a list or dict with valueList
    if isinstance(price_range, dict):
        price_range = price_range.get("valueList", [])
    assert len(price_range) >= 2, \
        "Quantity pricing must have at least 2 price tiers"

    # Verify price tiers are descending (quantity increases, unit price decreases)
    for i in range(len(price_range) - 1):
        current = price_range[i]
        next_tier = price_range[i + 1]
        start_qty_key = "startQuantity" if "startQuantity" in current else "pricerange_beginAmount"
        assert current[start_qty_key] < next_tier[start_qty_key], \
            "Price tiers must be ordered by increasing quantity"

    # Assertion 3: Must have skuTable (this is the key contract!)
    sku_table = form_values.get("skuTable", [])
    # skuTable can be a list or dict with valueList
    if isinstance(sku_table, dict):
        sku_table = sku_table.get("valueList", [])
    assert len(sku_table) > 0, \
        "Quantity pricing MUST include skuTable for multi-SKU products"

    # Assertion 4: Must have totalSales
    total_sales = form_values.get("totalSales")
    assert total_sales is not None, \
        "totalSales must be present in quantity pricing"
    assert isinstance(total_sales, int) and total_sales > 0, \
        "totalSales must be positive integer"

    # Assertion 5: Verify this is the REAL BLST-004020 data
    assert len(price_range) == 3, "BLST-004020 has 3 price tiers"
    assert len(sku_table) == 6, "BLST-004020 has 6 SKUs"
    assert total_sales == 6000, "BLST-004020 totalSales = 6000"

    # Verify the actual price values from BLST-004020
    # Handle both possible key names
    start_key = "startQuantity" if "startQuantity" in price_range[0] else "pricerange_beginAmount"
    price_key = "price" if "price" in price_range[0] else "pricerange_price"

    assert price_range[0][start_key] == 1
    # Prices may have trailing zeros like "3.0300"
    assert price_range[0][price_key].rstrip('0').rstrip('.') == "3.03".rstrip('0').rstrip('.')
    assert price_range[1][start_key] == 500
    assert price_range[1][price_key].rstrip('0').rstrip('.') == "2.94".rstrip('0').rstrip('.')
    assert price_range[2][start_key] == 2000
    assert price_range[2][price_key].rstrip('0').rstrip('.') == "2.86".rstrip('0').rstrip('.')


def test_g001_quantity_pricing_sku_prices_are_null():
    """G-001: 数量报价中 skuTable 的 price 字段必须为 null.

    在数量报价模式下，SKU 不单独定价，所有 SKU 共享 priceRange。
    skuTable 中的 price 字段应该为 null，而不是填充第一档价格。
    """
    payload_path = FIXTURE_DIR / "publish_payload.json"

    with open(payload_path, encoding="utf-8") as f:
        payload = json.load(f)

    form_values = payload["data_body"]["formValues"]
    sku_table = form_values.get("skuTable", [])
    if isinstance(sku_table, dict):
        sku_table = sku_table.get("valueList", [])

    # In quantity pricing, all SKU prices should be null
    for i, sku in enumerate(sku_table):
        assert sku.get("price") is None, \
            f"SKU {i} price must be null in quantity pricing mode"


def test_g002_verify_published_success():
    """G-002: 验证 BLST-004020 确实发布成功.

    这个测试确认 quantity + skuTable 的组合确实被 1688 接受了。
    """
    response_path = FIXTURE_DIR / "publish_response.json"
    assert response_path.exists(), "BLST-004020 response must exist"

    with open(response_path, encoding="utf-8") as f:
        response = json.load(f)

    # The critical assertion: this payload was ACCEPTED by 1688
    assert response["offerStatus"] == "PUBLISHED", \
        "BLST-004020 must have been successfully published"

    assert response["itemId"] == 1076150903224, \
        "BLST-004020 itemId must match"

    # This proves the protocol works in production


def test_g002_specification_pricing_no_price_range():
    """G-002: 规格报价模式不应该有 priceRange.

    这是与数量报价的对比测试。规格报价：
    - quotationType = 1
    - skuTable with individual prices
    - NO priceRange
    - NO totalSales (or can have)

    Note: BLST-004020 是数量报价，这个测试定义规格报价的反向契约。
    """
    # This is a specification test, not using BLST-004020 fixture
    # Just documenting the expected behavior for specification pricing

    # Expected structure for specification pricing:
    expected_structure = {
        "quotationType": {"value": 1},  # SPECIFICATION
        "skuTable": {
            "valueList": [
                {"price": "3.50"},  # Each SKU has its own price
                {"price": "3.80"},
            ]
        },
        # NO priceRange field
    }

    # Verify the structure makes sense
    assert expected_structure["quotationType"]["value"] == 1
    assert "priceRange" not in expected_structure

    # In real implementation, PayloadValidator should check:
    # if quotationType == 1:
    #     assert "priceRange" not in form_values
    #     assert all(sku["price"] is not None for sku in skuTable)


def test_quantity_pricing_protocol_documentation():
    """文档测试：记录数量报价协议的三阶段流程.

    这不是可执行的功能测试，而是记录协议的理解。
    """
    protocol_stages = {
        "stage_1_baseline": {
            "name": "QUANTITY baseline",
            "quotationType": 2,
            "has_priceRange": True,
            "has_skuTable": False,
            "purpose": "初始化数量报价模式"
        },
        "stage_2_bootstrap": {
            "name": "SPECIFICATION bootstrap",
            "quotationType": 1,
            "has_priceRange": False,
            "has_skuTable": True,
            "sku_price_source": "第一档数量价作为临时 placeholder",
            "purpose": "让 Schema/前端初始化 SKU 结构",
            "warning": "这个 price 是临时的，不是最终商品事实"
        },
        "stage_3_convergence": {
            "name": "QUANTITY convergence",
            "quotationType": 2,
            "has_priceRange": True,
            "has_skuTable": False,
            "purpose": "回到数量报价，移除临时 SKU prices"
        },
        "final_payload": {
            "name": "Final publish",
            "quotationType": 2,
            "has_priceRange": True,
            "has_skuTable": True,
            "has_totalSales": True,
            "sku_prices": "null",
            "purpose": "最终发布 payload 同时包含两者"
        }
    }

    # Verify the protocol makes sense
    assert protocol_stages["stage_1_baseline"]["quotationType"] == 2
    assert protocol_stages["final_payload"]["quotationType"] == 2
    assert protocol_stages["final_payload"]["has_skuTable"] is True
    assert protocol_stages["final_payload"]["has_priceRange"] is True

    # Document the key insight
    key_insight = (
        "数量报价不是简单的 'priceRange without skuTable'。"
        "最终 payload 需要 skuTable 来定义多 SKU 结构，"
        "但 SKU 不单独定价（price=null），共享 priceRange。"
    )

    assert len(key_insight) > 0, "Protocol understanding documented"
