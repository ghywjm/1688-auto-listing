"""验证图片仅在单轮上传作用域内落盘并在退出时释放。"""

from pathlib import Path

import httpx
import pytest

from auto_listing.domain.draft import DraftImages
from auto_listing.services.temporary_image_workspace import TemporaryImageWorkspace


def test_temporary_image_workspace_cleans_files_after_context(tmp_path: Path) -> None:
    """正常完成上传轮次后，临时目录和其中图片必须全部消失。"""
    client = httpx.Client(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                200,
                content=b"image-bytes",
                headers={"content-type": "image/png"},
            )
        )
    )
    workspace = TemporaryImageWorkspace(client, base_directory=tmp_path)

    with workspace:
        localized = workspace.localize(
            DraftImages(
                image_urls_id=["1", "0", "0"],
                main_images=["https://93.184.216.34/main.png"],
            )
        )
        root = workspace.root
        assert (root / localized.main_images[0]).read_bytes() == b"image-bytes"

    assert root.exists() is False


def test_temporary_image_workspace_cleans_files_after_failure(tmp_path: Path) -> None:
    """上传轮次抛错时也必须清理临时目录。"""
    client = httpx.Client(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                200,
                content=b"image-bytes",
                headers={"content-type": "image/png"},
            )
        )
    )
    workspace = TemporaryImageWorkspace(client, base_directory=tmp_path)

    with pytest.raises(RuntimeError, match="模拟上传失败"):
        with workspace:
            root = workspace.root
            workspace.localize(
                DraftImages(
                    image_urls_id=["1", "0", "0"],
                    main_images=["https://93.184.216.34/main.png"],
                )
            )
            raise RuntimeError("模拟上传失败")

    assert root.exists() is False
