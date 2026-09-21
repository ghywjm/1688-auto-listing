"""验证数量报价、规格报价与真实 SKU 的兼容协议。"""

from decimal import Decimal

import pytest

from auto_listing.domain.draft import (
    DraftCategory,
    DraftPricing,
    DraftPricingMode,
    DraftSku,
    create_product_draft,
)
from auto_listing.domain.errors import DraftValidationError
from auto_listing.domain.operations import QuantityPriceRange
from auto_listing.services.pricing_sku_compatibility import (
    PricingSkuCompatibilityProtocol,
)


def _draft(*, mode: DraftPricingMode, ranges: list[QuantityPriceRange], price: str | None = None):
    """构造包含真实库存的最小测试草稿。"""
    return create_product_draft(
        "PRICE-1",
        DraftCategory(category_id=1829, name="成人帽", scene="popular", schema_hash="a" * 64),
        pricing=DraftPricing(mode=mode, quantity_ranges=ranges, total_sales=57897 * 4),
        skus=[
            DraftSku(
                combination_key="color=黑色",
                sale_values={"p-3216": "黑色"},
                price=price,
                stock=57897,
                sku_code="BLM-001",
                sku_id="BLM-001",
            )
        ],
    )


def test_quantity_pricing_protocol_accepts_three_ranges_and_sku_table():
    draft = _draft(
        mode=DraftPricingMode.QUANTITY,
        ranges=[
            QuantityPriceRange(begin_amount=1, unit_price=Decimal("8.24")),
            QuantityPriceRange(begin_amount=500, unit_price=Decimal("8.00")),
            QuantityPriceRange(begin_amount=2000, unit_price=Decimal("7.77")),
        ],
    )

    PricingSkuCompatibilityProtocol().validate(draft)


def test_quantity_pricing_protocol_rejects_missing_ranges_before_payload():
    draft = _draft(mode=DraftPricingMode.QUANTITY, ranges=[])

    with pytest.raises(DraftValidationError, match="数量报价必须包含至少一档价格"):
        PricingSkuCompatibilityProtocol().validate(draft)


def test_specification_pricing_protocol_requires_each_sku_price():
    draft = _draft(mode=DraftPricingMode.SPECIFICATION, ranges=[], price=None)

    with pytest.raises(DraftValidationError, match="规格报价 SKU BLM-001 缺少价格"):
        PricingSkuCompatibilityProtocol().validate(draft)
