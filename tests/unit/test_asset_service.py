"""验证 Coze 图片下载校验、上传计划和断点续传相册引用复用。"""

import hashlib
from pathlib import Path

import httpx
import pytest

from auto_listing.domain.draft import DraftImages
from auto_listing.domain.errors import AssetValidationError
from auto_listing.domain.payload import ImageRole, UploadedImageReference
from auto_listing.services.asset_service import build_upload_plan, upload_missing_images


class FakeAlbumClient:
    """记录相册上传调用并返回可预测图片引用的测试替身。"""

    def __init__(self) -> None:
        """初始化空的上传调用记录。"""
        self.calls: list[tuple[str, str, bytes]] = []

    def upload_photo(self, album_name: str, file_name: str, image_bytes: bytes) -> tuple[str, str]:
        """记录上传并返回由调用序号组成的官方图片引用。"""
        self.calls.append((album_name, file_name, image_bytes))
        sequence = len(self.calls)
        return str(sequence), f"img/ibank/{sequence}.jpg"


def test_build_upload_plan_keeps_fixed_image_roles_and_sha256() -> None:
    """验证主图、详情图、SKU 图按固定顺序下载并得到稳定 SHA-256。"""
    image_bytes = b"not-a-real-image-but-a-valid-test-payload"

    def handler(request: httpx.Request) -> httpx.Response:
        """返回非空 JPEG 内容类型的测试图片字节。"""
        return httpx.Response(200, content=image_bytes, headers={"content-type": "image/jpeg"})

    plan = build_upload_plan(
        "JOB-1",
        DraftImages(
            image_urls_id=["1", "1", "1"],
            main_images=["https://example.com/main.jpg"],
            detail_images=["https://example.com/detail.jpg"],
            sku_images=["https://example.com/sku.jpg"],
        ),
        httpx.Client(transport=httpx.MockTransport(handler)),
    )

    assert [entry.role for entry in plan.entries] == [
        ImageRole.MAIN,
        ImageRole.DETAIL,
        ImageRole.SKU,
    ]
    assert plan.entries[0].sha256 == hashlib.sha256(image_bytes).hexdigest()


def test_build_upload_plan_rejects_non_image_response() -> None:
    """验证下载地址返回非图片内容类型时不能进入相册上传阶段。"""
    images = DraftImages(
        image_urls_id=["1", "0", "0"],
        main_images=["https://example.com/main.jpg"],
    )

    with pytest.raises(AssetValidationError, match="不是图片"):
        build_upload_plan(
            "JOB-1",
            images,
            httpx.Client(
                transport=httpx.MockTransport(
                    lambda _: httpx.Response(
                        200, content=b"text", headers={"content-type": "text/plain"}
                    )
                )
            ),
        )


def test_upload_missing_images_reuses_existing_sha256_reference() -> None:
    """验证恢复时相同摘要直接复用已上传相册引用，不重复上传。"""
    image_bytes = b"image-bytes"
    plan = build_upload_plan(
        "JOB-1",
        DraftImages(
            image_urls_id=["1", "0", "0"],
            main_images=["https://example.com/main.jpg"],
        ),
        httpx.Client(
            transport=httpx.MockTransport(
                lambda _: httpx.Response(
                    200, content=image_bytes, headers={"content-type": "image/jpeg"}
                )
            )
        ),
    )
    existing = {
        plan.entries[0].sha256: UploadedImageReference(
            sha256=plan.entries[0].sha256,
            image_id="already",
            image_url="img/ibank/already.jpg",
        )
    }
    album_client = FakeAlbumClient()

    references = upload_missing_images(
        plan,
        "自动上架",
        album_client,
        existing,
        httpx.Client(transport=httpx.MockTransport(lambda _: pytest.fail("不应重复下载"))),
    )

    assert references[plan.entries[0].sha256].image_id == "already"
    assert album_client.calls == []


def test_upload_plan_and_album_upload_reuse_localized_file(tmp_path: Path) -> None:
    """验证已本地化的图片不会在相册上传时重新访问临时 URL。"""
    local_path = tmp_path / "images/original/main-01.png"
    local_path.parent.mkdir(parents=True)
    image_bytes = b"local-image"
    local_path.write_bytes(image_bytes)
    images = DraftImages(
        image_urls_id=["1", "0", "0"],
        main_images=["https://expired.example/main.png"],
    )
    local_images = DraftImages(
        image_urls_id=["1", "0", "0"],
        main_images=["images/original/main-01.png"],
    )
    client = httpx.Client(transport=httpx.MockTransport(lambda _: pytest.fail("不应访问 Coze URL")))

    plan = build_upload_plan(
        "JOB-1", images, client, local_images=local_images, local_root=tmp_path
    )
    album_client = FakeAlbumClient()
    references = upload_missing_images(
        plan, "自动上架", album_client, {}, client, local_root=tmp_path
    )

    assert plan.entries[0].source_url == "https://expired.example/main.png"
    assert plan.entries[0].local_path == "images/original/main-01.png"
    assert references[plan.entries[0].sha256].image_id == "1"
    assert album_client.calls[0][2] == image_bytes
