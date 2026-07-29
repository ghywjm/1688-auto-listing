"""验证 Coze 临时图片被立即保存为任务本地资产。"""

from pathlib import Path
from io import BytesIO

import httpx
import pytest
from PIL import Image

from auto_listing.domain.draft import DraftImages
from auto_listing.domain.errors import AssetValidationError
from auto_listing.services.image_persistence_service import (
    persist_image_groups,
)
from auto_listing.services.image_processing_service import fit_image_to_limit
from auto_listing.storage.artifact_store import ArtifactStore


def test_persist_image_groups_saves_role_ordered_local_files(tmp_path: Path) -> None:
    """三类图片应按原有分组顺序下载并写入 local_groups.json。"""
    artifacts = ArtifactStore(tmp_path)
    images = DraftImages(
        image_urls_id=["1", "1", "1"],
        main_images=["https://93.184.216.34/main.png"],
        detail_images=["https://93.184.216.34/detail.png"],
        sku_images=["https://93.184.216.34/sku.png"],
    )
    client = httpx.Client(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200, content=b"image-bytes", headers={"content-type": "image/png"}
            )
        )
    )

    result = persist_image_groups("TEST-001", images, artifacts, client)

    assert result.main_images == ["images/original/main-01.png"]
    assert result.detail_images == ["images/original/detail-01.png"]
    assert result.sku_images == ["images/original/sku-01.png"]
    assert artifacts.exists("TEST-001", "images/original/main-01.png")
    assert artifacts.read_json("TEST-001", "images/local_groups.json") == result.model_dump()


def test_persist_image_groups_rejects_unavailable_source_url(tmp_path: Path) -> None:
    """临时 URL 返回 404 时应阻断草稿，而不是留下破图链接。"""
    artifacts = ArtifactStore(tmp_path)
    images = DraftImages(
        image_urls_id=["1", "0", "0"],
        main_images=["https://93.184.216.34/a.png"],
    )
    client = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(404)))

    with pytest.raises(AssetValidationError, match="HTTP 404"):
        persist_image_groups("TEST-001", images, artifacts, client)


def test_persist_image_groups_rejects_private_network_source(tmp_path: Path) -> None:
    """临时图片本地化同样必须复用安全下载策略，不能绕过 SSRF 防护。"""
    artifacts = ArtifactStore(tmp_path)
    images = DraftImages(
        image_urls_id=["1", "0", "0"],
        main_images=["http://localhost/private.png"],
    )
    client = httpx.Client(
        transport=httpx.MockTransport(lambda _: pytest.fail("本机地址不应发起请求"))
    )

    with pytest.raises(AssetValidationError, match="公网"):
        persist_image_groups("TEST-001", images, artifacts, client)


def test_fit_image_to_limit_compresses_oversized_image_to_jpeg() -> None:
    """超过 2MB 的图片应自动压缩为合格 JPEG，而不是直接拒绝。"""
    image = Image.effect_noise((2400, 2400), 120).convert("RGB")
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    assert len(buffer.getvalue()) > 2 * 1024 * 1024

    result, suffix, details = fit_image_to_limit(buffer.getvalue())

    assert suffix == ".jpg"
    assert len(result) <= 2 * 1024 * 1024
    assert details is not None
