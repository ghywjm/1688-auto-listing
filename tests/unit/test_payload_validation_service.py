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
