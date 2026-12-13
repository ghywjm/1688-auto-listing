"""验证商品属性和销售规格仅受正数选项上限约束。"""

from datetime import UTC, datetime

import pytest

from auto_listing.domain.draft import DraftAttribute, DraftSaleProperty, DraftSaleValue
from auto_listing.domain.listing_review import WorkingProduct
from auto_listing.services.listing_review_service import ListingReviewService


@pytest.mark.parametrize("max_items, exceeds_limit", [(0, False), (1, True), (2, False)])
def test_option_count_is_limited_only_by_positive_max_items(max_items, exceeds_limit):
    """零上限表示不限制，正数上限按实际选项数校验。"""
    now = datetime.now(UTC)
    product = WorkingProduct(
        job_id="option-limits",
        created_at=now,
        updated_at=now,
        attributes={
            "p-287": DraftAttribute(
                name="p-287",
                property_id=287,
                label="材质",
                ui_type="checkbox",
                field_type="enum",
                required=False,
                rules={"maxItems": max_items},
                value=[1, 2],
            )
        },
        sale_properties={
            "p-3216": DraftSaleProperty(
                name="p-3216",
                property_id=3216,
                label="颜色",
                required=False,
                support_img=False,
                rules={"maxItems": max_items},
                values=[
                    DraftSaleValue(value=1, text="红色"),
                    DraftSaleValue(value=2, text="蓝色"),
                ],
            )
        },
    )
    service = ListingReviewService(None, None, None)

    issues = service._validate(product)

    count_issue_fields = {issue.field for issue in issues if "超过平台允许的" in issue.message}
    assert count_issue_fields == (
        {"attributes.p-287", "sale_properties.p-3216"} if exceeds_limit else set()
    )
