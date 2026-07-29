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


def test_sanitize_artifact_value_redacts_entire_noncanonical_data_url_text() -> None:
    """百分号编码、换行和混合文本中的图片载荷都不得残留可恢复片段。"""
    values_and_secrets = [
        (
            "echo=data:image/png;base64,%51%55%46%42%51%51%3D%3D;tail",
            "%51%55%46%42",
        ),
        (
            "echo=data:image/png;base64,QUFB\nQkJC\nQ0ND;tail",
            "QkJC",
        ),
        (
            'prefix {"image":"data:image/png;base64,QUFBQQ=="} suffix',
            "prefix",
        ),
    ]

    for value, secret_fragment in values_and_secrets:
        sanitized = str(sanitize_artifact_value(value))

        assert sanitized.startswith("[image-data-redacted ")
        assert secret_fragment not in sanitized
        assert "tail" not in sanitized
