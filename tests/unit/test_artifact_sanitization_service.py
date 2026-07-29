"""验证 AI 任务产物写盘前的递归敏感载荷清理。"""

import json

from auto_listing.services.artifact_sanitization_service import sanitize_artifact_value


def test_sanitize_artifact_value_redacts_nested_image_data_urls() -> None:
    """字典、数组和长文本中的图片 Data URL 都不得残留。"""
    data_url = "data:image/png;base64,QUFBQQ=="
    value = {
        "direct": data_url,
        "nested": [{"message": f"echo={data_url}"}],
        "normal_url": "https://example.com/image.png",
    }

    sanitized = sanitize_artifact_value(value)
    serialized = json.dumps(sanitized)

    assert "data:image" not in serialized
    assert "base64" not in serialized
    assert "image-data-redacted" in serialized
    assert "sha256=" in serialized
    assert sanitized["normal_url"] == "https://example.com/image.png"


def test_sanitize_artifact_value_keeps_stable_content_fingerprint() -> None:
    """相同图片载荷应得到相同摘要，不同载荷应可审计地区分。"""
    first = sanitize_artifact_value("data:image/png;base64,QUFB")
    repeated = sanitize_artifact_value("data:image/png;base64,QUFB")
    changed = sanitize_artifact_value("data:image/png;base64,QkJC")

    assert first == repeated
    assert first != changed
