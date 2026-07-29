"""安全下载远程图片并压缩到 1688 相册单图限制。"""

from __future__ import annotations

from io import BytesIO
from pathlib import PurePosixPath
from urllib.parse import urlparse

import httpx
from PIL import Image, UnidentifiedImageError

from auto_listing.domain.errors import AssetValidationError
from auto_listing.services.remote_image_service import download_remote_image

MAX_SOURCE_IMAGE_BYTES = 20 * 1024 * 1024


def download_and_fit_image(
    source_url: str,
    http_client: httpx.Client,
) -> tuple[bytes, str, dict[str, object] | None]:
    """下载并验证图片，返回满足相册限制的内容、扩展名和可选压缩信息。"""
    try:
        result = download_remote_image(
            source_url,
            http_client,
            max_bytes=MAX_SOURCE_IMAGE_BYTES,
            size_limit_message="图片下载失败：源图片超过 20MB 安全限制",
        )
    except AssetValidationError as exc:
        if str(exc).startswith("远程图片"):
            raise
        raise AssetValidationError(f"图片下载失败：{exc}") from exc
    compressed, suffix, details = fit_image_to_limit(result.content)
    if details is not None:
        return compressed, suffix, details
    suffix = PurePosixPath(urlparse(source_url).path).suffix.lower()
    return (
        result.content,
        suffix if suffix in {".jpg", ".jpeg", ".png", ".webp"} else ".png",
        None,
    )


def fit_image_to_limit(image_bytes: bytes) -> tuple[bytes, str, dict[str, object] | None]:
    """将超过 2MB 的图片转为 JPEG 并渐进压缩至 1688 相册限制内。"""
    limit = 2 * 1024 * 1024
    if len(image_bytes) <= limit:
        return image_bytes, "", None
    original_size = len(image_bytes)
    try:
        with Image.open(BytesIO(image_bytes)) as source:
            image = source.convert("RGBA")
            background = Image.new("RGB", image.size, "white")
            background.paste(image, mask=image.getchannel("A"))
    except (UnidentifiedImageError, OSError) as exc:
        raise AssetValidationError("图片格式损坏，无法压缩") from exc
    working = background
    for _ in range(8):
        for quality in (88, 82, 76, 70, 64, 58):
            buffer = BytesIO()
            working.save(buffer, format="JPEG", quality=quality, optimize=True)
            result = buffer.getvalue()
            if len(result) <= limit:
                return (
                    result,
                    ".jpg",
                    {
                        "original_size_bytes": original_size,
                        "compressed_size_bytes": len(result),
                        "quality": quality,
                        "width": working.width,
                        "height": working.height,
                    },
                )
        width = max(320, int(working.width * 0.85))
        height = max(320, int(working.height * 0.85))
        if (width, height) == working.size:
            break
        working = working.resize((width, height), Image.Resampling.LANCZOS)
    raise AssetValidationError("图片压缩后仍超过单张 2MB 限制")
