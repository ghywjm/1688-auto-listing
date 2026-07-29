"""清理 AI 任务产物中只应存在于内存和远程请求里的图片载荷。"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping, Sequence

_IMAGE_DATA_URL_PATTERN = re.compile(
    r"data:image/[a-z0-9.+-]+(?:;[a-z0-9.+-]+=[^;,]*)*;"
    r"base64,[a-z0-9+/=_-]*",
    flags=re.IGNORECASE,
)


def sanitize_artifact_value(value: object) -> object:
    """递归替换图片 Data URL，同时保留稳定摘要供审计和幂等比较。"""
    if isinstance(value, str):
        return _sanitize_text(value)
    if isinstance(value, Mapping):
        return {
            _sanitize_text(key) if isinstance(key, str) else key: sanitize_artifact_value(item)
            for key, item in value.items()
        }
    if isinstance(value, Sequence) and not isinstance(value, (bytes, bytearray)):
        return [sanitize_artifact_value(item) for item in value]
    return value


def _sanitize_text(value: str) -> str:
    """清理一段可能混有图片 Data URL 的文本。"""
    return _IMAGE_DATA_URL_PATTERN.sub(_redacted_image_reference, value)


def _redacted_image_reference(match: re.Match[str]) -> str:
    """用不可逆摘要替代单个图片 Data URL。"""
    value = match.group(0)
    digest = hashlib.sha256(value.encode("utf-8")).hexdigest()
    return f"[image-data-redacted sha256={digest} characters={len(value)}]"
