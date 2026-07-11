"""对最终 1688 发布参数执行主图和敏感数据等本地阻断校验。"""

from collections.abc import Mapping, Sequence

from auto_listing.domain.payload import PayloadValidationIssue, PublishPayload


SENSITIVE_MARKERS = ("access_token", "app_secret", "api_key", "signature", "authorization")


def validate_payload(payload: PublishPayload) -> list[PayloadValidationIssue]:
    """返回发布参数中所有可定位的阻断问题，不直接进行外部写操作。"""
    issues: list[PayloadValidationIssue] = []
    form_values = payload.data_body.get("formValues")
    if not isinstance(form_values, Mapping):
        issues.append(
            PayloadValidationIssue(
                code="FORM_VALUES_REQUIRED",
                field="data_body.formValues",
                message="发布参数缺少 formValues",
            )
        )
        return issues
    primary_picture = form_values.get("primaryPicture")
    image_list = primary_picture.get("imageList") if isinstance(primary_picture, Mapping) else None
    if not isinstance(image_list, list) or not image_list:
        issues.append(
            PayloadValidationIssue(
                code="PRIMARY_IMAGE_REQUIRED",
                field="data_body.formValues.primaryPicture.imageList",
                message="发布参数至少需要一张主图",
            )
        )
    if _contains_sensitive_value(payload.model_dump(mode="json")):
        issues.append(
            PayloadValidationIssue(
                code="SENSITIVE_VALUE",
                field="publish_payload",
                message="发布参数中不能包含 Token、密钥、签名或授权信息",
            )
        )
    return issues


def _contains_sensitive_value(value: object) -> bool:
    """递归识别对象键名或字符串内容中可能泄露的认证信息。"""
    if isinstance(value, Mapping):
        return any(
            any(marker in str(key).lower() for marker in SENSITIVE_MARKERS)
            or _contains_sensitive_value(item)
            for key, item in value.items()
        )
    if isinstance(value, Sequence) and not isinstance(value, str):
        return any(_contains_sensitive_value(item) for item in value)
    if isinstance(value, str):
        lowered = value.lower()
        return any(marker in lowered for marker in SENSITIVE_MARKERS)
    return False
