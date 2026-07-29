"""下载校验 Coze 图片、建立上传计划并以 SHA-256 复用 1688 相册引用。"""

from __future__ import annotations

import hashlib
import mimetypes
from collections.abc import Mapping
from pathlib import Path, PurePosixPath
from typing import Protocol
from urllib.parse import urlparse

import httpx

from auto_listing.domain.draft import DraftImages
from auto_listing.domain.errors import AssetValidationError
from auto_listing.domain.payload import (
    ImageRole,
    UploadPlan,
    UploadPlanEntry,
    UploadedImageReference,
)


class AlbumClientProtocol(Protocol):
    """声明资产服务调用 1688 相册上传所需的最小能力。"""

    def upload_photo(
        self, album_name: str, file_name: str, image_bytes: bytes
    ) -> tuple[str, str]:
        """上传图片并返回 1688 图片 ID 和 URL。"""
        ...


def build_upload_plan(
    job_id: str,
    images: DraftImages,
    http_client: httpx.Client,
    *,
    local_images: DraftImages | None = None,
    local_root: Path | None = None,
) -> UploadPlan:
    """优先读取已本地化图片，缺失时才下载远程 URL 并生成上传计划。"""
    entries: list[UploadPlanEntry] = []
    for role, urls, local_paths in (
        (ImageRole.MAIN, images.main_images, local_images.main_images if local_images else []),
        (ImageRole.DETAIL, images.detail_images, local_images.detail_images if local_images else []),
        (ImageRole.SKU, images.sku_images, local_images.sku_images if local_images else []),
    ):
        for position, source_url in enumerate(urls):
            local_path = local_paths[position] if len(local_paths) == len(urls) else None
            image_bytes, media_type = _load_image(
                source_url, local_path, local_root, http_client
            )
            entries.append(
                UploadPlanEntry(
                    role=role,
                    position=position,
                    source_url=source_url,
                    sha256=hashlib.sha256(image_bytes).hexdigest(),
                    size_bytes=len(image_bytes),
                    media_type=media_type,
                    file_name=_file_name_for(source_url, role, position),
                    local_path=local_path,
                )
            )
    return UploadPlan(job_id=job_id, entries=entries)


def upload_missing_images(
    plan: UploadPlan,
    album_name: str,
    album_client: AlbumClientProtocol,
    existing: Mapping[str, UploadedImageReference],
    http_client: httpx.Client,
    *,
    local_root: Path | None = None,
) -> dict[str, UploadedImageReference]:
    """上传未命中摘要缓存的计划图片，并返回合并后的相册引用。"""
    references = dict(existing)
    for entry in plan.entries:
        if entry.sha256 in references:
            continue
        image_bytes, _ = _load_image(
            entry.source_url, entry.local_path, local_root, http_client
        )
        actual_sha256 = hashlib.sha256(image_bytes).hexdigest()
        if actual_sha256 != entry.sha256:
            raise AssetValidationError("图片下载内容已变化，需重新准备上传计划")
        image_id, image_url = album_client.upload_photo(
            album_name,
            entry.file_name,
            image_bytes,
        )
        references[entry.sha256] = UploadedImageReference(
            sha256=entry.sha256,
            image_id=image_id,
            image_url=image_url,
        )
    return references


def _load_image(
    source_url: str,
    local_path: str | None,
    local_root: Path | None,
    http_client: httpx.Client,
) -> tuple[bytes, str]:
    """优先从受限任务目录读取本地化文件，否则下载远程图片。"""
    if local_path is None or local_root is None:
        return _download_image(source_url, http_client)
    root = local_root.resolve()
    path = (root / local_path).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise AssetValidationError(f"本地图片不存在：{local_path}")
    image_bytes = path.read_bytes()
    if not image_bytes:
        raise AssetValidationError(f"本地图片内容为空：{local_path}")
    if len(image_bytes) > 2 * 1024 * 1024:
        raise AssetValidationError(f"图片超过 1688 相册单张 2MB 限制：{local_path}")
    media_type = mimetypes.guess_type(path.name)[0] or "image/png"
    if not media_type.startswith("image/"):
        raise AssetValidationError(f"本地文件不是图片：{local_path}")
    return image_bytes, media_type


def _download_image(source_url: str, http_client: httpx.Client) -> tuple[bytes, str]:
    """下载一张远程图片并执行 HTTP、类型、非空和 2MB 限制校验。"""
    try:
        response = http_client.get(source_url, timeout=30.0)
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise AssetValidationError(f"图片下载失败：{source_url}") from exc
    media_type = response.headers.get("content-type", "").split(";", 1)[0].lower()
    if not media_type.startswith("image/"):
        raise AssetValidationError(f"图片响应不是图片：{source_url}")
    image_bytes = response.content
    if not image_bytes:
        raise AssetValidationError(f"图片内容为空：{source_url}")
    if len(image_bytes) > 2 * 1024 * 1024:
        raise AssetValidationError(f"图片超过 1688 相册单张 2MB 限制：{source_url}")
    return image_bytes, media_type


def _file_name_for(source_url: str, role: ImageRole, position: int) -> str:
    """从 URL 安全生成不超过相册接口名称限制的图片文件名。"""
    raw_name = PurePosixPath(urlparse(source_url).path).name
    suffix = Path(raw_name).suffix.lower() or ".jpg"
    return f"{role.value}-{position + 1}{suffix}"[:30]
