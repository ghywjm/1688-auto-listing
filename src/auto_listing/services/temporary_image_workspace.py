"""提供单轮 Payload 准备期间自动释放的图片临时工作区。"""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
from types import TracebackType

import httpx

from auto_listing.domain.draft import DraftImages
from auto_listing.services.image_processing_service import download_and_fit_image


class TemporaryImageWorkspace:
    """下载图片到系统临时目录，并在上下文退出时递归清理。"""

    def __init__(
        self,
        http_client: httpx.Client,
        *,
        base_directory: Path | None = None,
    ) -> None:
        """保存下载连接和可选测试临时目录，不立即创建文件。"""
        self.http_client = http_client
        self.base_directory = Path(base_directory).resolve() if base_directory else None
        self._temporary: TemporaryDirectory[str] | None = None
        self._root: Path | None = None

    @property
    def root(self) -> Path:
        """返回当前有效工作区根目录，未进入上下文时拒绝使用。"""
        if self._root is None:
            raise RuntimeError("图片临时工作区尚未进入上下文")
        return self._root

    def __enter__(self) -> TemporaryImageWorkspace:
        """创建本轮独占临时目录。"""
        if self._temporary is not None:
            raise RuntimeError("图片临时工作区不能重复进入")
        self._temporary = TemporaryDirectory(
            prefix="auto-listing-images-",
            dir=self.base_directory,
        )
        self._root = Path(self._temporary.name)
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """无论成功或异常都清理本轮全部图片。"""
        if self._temporary is not None:
            self._temporary.cleanup()
        self._temporary = None
        self._root = None

    def localize(self, images: DraftImages) -> DraftImages:
        """下载三类图片并返回相对当前临时根目录的同顺序路径。"""
        groups: dict[str, list[str]] = {}
        for prefix, urls in (
            ("main", images.main_images),
            ("detail", images.detail_images),
            ("sku", images.sku_images),
        ):
            paths: list[str] = []
            for index, source_url in enumerate(urls, start=1):
                content, suffix, _ = download_and_fit_image(source_url, self.http_client)
                relative_path = f"{prefix}-{index:02d}{suffix}"
                (self.root / relative_path).write_bytes(content)
                paths.append(relative_path)
            groups[prefix] = paths
        return DraftImages(
            image_urls_id=images.image_urls_id,
            main_images=groups["main"],
            detail_images=groups["detail"],
            sku_images=groups["sku"],
        )
