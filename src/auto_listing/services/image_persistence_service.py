"""将 Coze 临时图片 URL 立即下载为任务本地图片资产。"""

from __future__ import annotations

from pathlib import PurePosixPath
from urllib.parse import urlparse
from io import BytesIO

import httpx
from PIL import Image, UnidentifiedImageError

from auto_listing.domain.draft import DraftImages
from auto_listing.domain.errors import AssetValidationError
from auto_listing.storage.artifact_store import ArtifactStore


def persist_image_groups(
    job_id: str,
    images: DraftImages,
    artifact_store: ArtifactStore,
    http_client: httpx.Client,
) -> DraftImages:
    """下载三类图片并返回指向任务本地文件的同顺序分组。"""
    groups: dict[str, list[str]] = {}
    for prefix, urls in (
        ("main", images.main_images),
        ("detail", images.detail_images),
        ("sku", images.sku_images),
    ):
        local_paths: list[str] = []
        for index, source_url in enumerate(urls, start=1):
            image_bytes, suffix, compression = _download_image(source_url, http_client)
            relative_path = f"images/original/{prefix}-{index:02d}{suffix}"
            artifact_store.write_bytes(job_id, relative_path, image_bytes)
            local_paths.append(relative_path)
            if compression is not None:
                artifact_store.write_json(
                    job_id,
                    f"images/compression/{prefix}-{index:02d}.json",
                    compression,
                )
        groups[prefix] = local_paths
    result = DraftImages(
        image_urls_id=images.image_urls_id,
        main_images=groups["main"],
        detail_images=groups["detail"],
        sku_images=groups["sku"],
    )
    artifact_store.write_json(job_id, "images/local_groups.json", result.model_dump())
    return result


def _download_image(
    source_url: str, http_client: httpx.Client
) -> tuple[bytes, str, dict[str, object] | None]:
    """下载并验证一张临时图片，返回内容和安全的文件扩展名。"""
    try:
        response = http_client.get(source_url, timeout=30.0)
        response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        raise AssetValidationError(f"图片本地化下载失败：HTTP {exc.response.status_code}") from exc
    except httpx.HTTPError as exc:
        raise AssetValidationError("图片本地化下载失败：网络请求异常") from exc
    content_type = response.headers.get("content-type", "").split(";", 1)[0].lower()
    if not content_type.startswith("image/"):
        raise AssetValidationError("图片本地化下载失败：响应不是图片")
    if not response.content:
        raise AssetValidationError("图片本地化下载失败：图片内容为空")
    compressed, suffix, details = _fit_image_to_limit(response.content)
    if details is not None:
        return compressed, suffix, details
    suffix = PurePosixPath(urlparse(source_url).path).suffix.lower()
    return (
        response.content,
        suffix if suffix in {".jpg", ".jpeg", ".png", ".webp"} else ".png",
        None,
    )


def _fit_image_to_limit(image_bytes: bytes) -> tuple[bytes, str, dict[str, object] | None]:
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
        raise AssetValidationError("图片本地化下载失败：图片格式损坏，无法压缩") from exc
    working = background
    for scale_round in range(8):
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
    raise AssetValidationError("图片本地化下载失败：压缩后仍超过单张 2MB 限制")
