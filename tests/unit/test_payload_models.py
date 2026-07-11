"""验证相册上传计划与最终发布参数的领域数据契约。"""

import pytest
from pydantic import ValidationError

from auto_listing.domain.payload import (
    ImageRole,
    PublishPayload,
    UploadPlanEntry,
)


def test_upload_plan_entry_records_role_source_and_sha256() -> None:
    """验证上传计划条目保存固定图片角色、来源地址和 SHA-256 摘要。"""
    entry = UploadPlanEntry(
        role=ImageRole.MAIN,
        position=0,
        source_url="https://example.com/main.jpg",
        sha256="a" * 64,
        size_bytes=123,
        media_type="image/jpeg",
    )

    assert entry.role is ImageRole.MAIN
    assert entry.sha256 == "a" * 64


def test_publish_payload_rejects_sensitive_top_level_fields() -> None:
    """验证最终发布参数模型拒绝令牌、密钥和签名等敏感顶层字段。"""
    with pytest.raises(ValidationError):
        PublishPayload.model_validate(
            {
                "cat_id": 125748004,
                "scene": "popular",
                "data_body": {"title": "空气炸锅纸"},
                "access_token": "secret-token",
            }
        )
