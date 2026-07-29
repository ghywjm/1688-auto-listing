"""将 Coze 临时图片 URL 立即下载为任务本地图片资产。"""

from __future__ import annotations

import httpx

from auto_listing.domain.draft import DraftImages
from auto_listing.services.image_processing_service import download_and_fit_image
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
            image_bytes, suffix, compression = download_and_fit_image(source_url, http_client)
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
