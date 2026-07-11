"""验证销售属性笛卡尔积和既有 SKU 人工字段保留。"""

from auto_listing.domain.draft import DraftSaleProperty, DraftSaleValue, DraftSku
from auto_listing.services.sku_service import generate_skus


def _sale_properties() -> dict[str, DraftSaleProperty]:
    """创建颜色和容量两组销售属性选择。"""
    return {
        "p-2": DraftSaleProperty(
            name="p-2",
            property_id=2,
            label="颜色",
            required=True,
            support_img=True,
            values=[
                DraftSaleValue(value="silver", text="银色"),
                DraftSaleValue(value="black", text="黑色"),
            ],
        ),
        "p-3": DraftSaleProperty(
            name="p-3",
            property_id=3,
            label="容量",
            required=True,
            support_img=False,
            values=[DraftSaleValue(value="500", text="500ml")],
        ),
    }


def test_generate_skus_builds_stable_cartesian_product() -> None:
    """验证销售属性按 property_id 排序生成稳定组合与空商业字段。"""
    skus = generate_skus(_sale_properties(), existing=[])

    assert [sku.combination_key for sku in skus] == [
        'p-2="silver"|p-3="500"',
        'p-2="black"|p-3="500"',
    ]
    assert skus[0].sale_values == {"p-2": "silver", "p-3": "500"}
    assert skus[0].price is None
    assert skus[0].stock is None


def test_generate_skus_preserves_manual_fields_for_same_combination() -> None:
    """验证重新选择销售属性后相同组合保留人工价格库存和编码。"""
    existing = [
        DraftSku(
            combination_key='p-2="silver"|p-3="500"',
            sale_values={"p-2": "silver", "p-3": "500"},
            price="29.90",
            stock=100,
            sku_code="CUP-S-500",
            image_url="https://example.com/silver.jpg",
        )
    ]

    skus = generate_skus(_sale_properties(), existing=existing)

    assert skus[0].price == "29.90"
    assert skus[0].stock == 100
    assert skus[0].sku_code == "CUP-S-500"
    assert skus[0].image_url == "https://example.com/silver.jpg"
    assert skus[1].price is None


def test_generate_skus_returns_empty_when_required_sale_value_missing() -> None:
    """验证任一必填销售属性未选择时不生成不完整 SKU。"""
    properties = _sale_properties()
    properties["p-3"] = properties["p-3"].model_copy(update={"values": []})

    assert generate_skus(properties, existing=[]) == []
