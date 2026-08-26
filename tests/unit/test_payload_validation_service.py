"""验证最终发布参数在进入可发布状态前的本地安全校验。"""

from auto_listing.domain.payload import PublishPayload
from auto_listing.services.payload_validation_service import validate_payload


def test_validate_payload_reports_missing_main_image_and_sensitive_value() -> None:
    """验证没有主图或嵌入凭证时会产生可定位的阻断问题。"""
    payload = PublishPayload(
        cat_id=1001,
        scene="popular",
        data_body={
            "formValues": {
                "primaryPicture": {"imageList": []},
                "title": "保温杯",
                "remark": "access_token=should-not-be-here",
            }
        },
    )

    issues = validate_payload(payload)

    assert {issue.code for issue in issues} == {"PRIMARY_IMAGE_REQUIRED", "SENSITIVE_VALUE"}


def test_validate_payload_rejects_mixed_or_invalid_quantity_pricing() -> None:
    """数量报价不得携带 skuTable，且价格阶梯必须非空递增。"""
    payload = PublishPayload(
        cat_id=1001,
        scene="cbu",
        data_body={
            "formValues": {
                "primaryPicture": {"imageList": [{"url": "img/ibank/main.jpg"}]},
                "quotationType": {"value": 2},
                "skuTable": [],
                "priceRange": [
                    {
                        "pricerange_beginAmount": 100,
                        "pricerange_price": "0.8000",
                    },
                    {
                        "pricerange_beginAmount": 1,
                        "pricerange_price": "0.9000",
                    },
                ],
                "totalSales": 10,
            }
        },
    )

    codes = {issue.code for issue in validate_payload(payload)}

    assert "QUANTITY_SKU_TABLE_FORBIDDEN" in codes
    assert "PRICE_RANGE_INVALID" in codes


def test_validate_payload_rejects_non_1688_image_urls() -> None:
    """最终主图、详情图和销售属性图必须来自 1688 正式相册。"""
    payload = PublishPayload(
        cat_id=1001,
        scene="cbu",
        data_body={
            "formValues": {
                "primaryPicture": {"imageList": [{"url": "https://example.com/main.jpg"}]},
                "description": {
                    "detailList": [
                        {"content": '<p><img src="https://example.com/detail.jpg" /></p>'}
                    ]
                },
                "saleProp": {
                    "p-1": [
                        {
                            "value": 1,
                            "text": "白色",
                            "imgUrl": "https://example.com/sku.jpg",
                        }
                    ]
                },
            }
        },
    )

    assert "IMAGE_URL_INVALID" in {issue.code for issue in validate_payload(payload)}
