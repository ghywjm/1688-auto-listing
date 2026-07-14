"""将百炼标题所需的本地主图上传到 1688 相册并生成 HTTP(S) URL。"""

from __future__ import annotations

import hashlib
from pathlib import Path
from urllib.parse import urlparse

from auto_listing.domain.errors import AssetValidationError
from auto_listing.services.asset_service import AlbumClientProtocol
from auto_listing.services.input_image_service import discover_bailian_main_images
from auto_listing.storage.artifact_store import ArtifactStore
from auto_listing.storage.title_image_store import TitleImageStore


class TitleImageAssetService:
    """准备百炼标题输入图片，并按 SHA-256 避免相册重复上传。"""

    def __init__(
        self,
        artifact_store: ArtifactStore,
        album_client: AlbumClientProtocol,
        album_name: str,
    ) -> None:
        """保存任务产物、相册上传客户端和目标相册名称。"""
        self.artifact_store = artifact_store
        self.album_client = album_client
        self.album_name = album_name
        self.store = TitleImageStore(artifact_store)

    def prepare(self, job_id: str, image_root: Path) -> list[str]:
        """上传或复用 main 图片，返回百炼可访问的稳定 URL 列表。"""
        root = Path(image_root)
        paths = discover_bailian_main_images(root)
        uploads = self.store.load(job_id)
        by_sha256 = {item["sha256"]: item for item in uploads}
        urls: list[str] = []
        for position, path in enumerate(paths, start=1):
            try:
                image_bytes = path.read_bytes()
            except OSError as exc:
                raise AssetValidationError(f"读取百炼标题图片失败：{path}") from exc
            sha256 = hashlib.sha256(image_bytes).hexdigest()
            record = by_sha256.get(sha256)
            if record is None:
                file_name = self._file_name(path, sha256, position)
                try:
                    image_id, image_url = self.album_client.upload_photo(
                        self.album_name, file_name, image_bytes
                    )
                except Exception as exc:
                    raise AssetValidationError(f"标题图片上传失败：{path.name}") from exc
                normalized_url = self._normalize_http_url(image_url)
                record = {
                    "source_relative_path": path.relative_to(root).as_posix(),
                    "sha256": sha256,
                    "file_name": file_name,
                    "image_id": str(image_id),
                    "image_url": normalized_url,
                }
                uploads.append(record)
                by_sha256[sha256] = record
                self.store.save(job_id, uploads)
            urls.append(record["image_url"])
        return urls

    @staticmethod
    def _file_name(path: Path, sha256: str, position: int) -> str:
        """生成带内容摘要的短文件名，避免不同目录同名图片覆盖。"""
        suffix = path.suffix.lower() or ".jpg"
        return f"title-{position}-{sha256[:12]}{suffix}"[:30]

    @staticmethod
    def _normalize_http_url(value: str) -> str:
        """验证相册返回 URL，兼容历史接口的相对 img/ibank 路径。"""
        normalized = value.strip()
        if normalized.startswith("//"):
            normalized = f"https:{normalized}"
        elif normalized.startswith("img/ibank/"):
            normalized = f"https://cbu01.alicdn.com/{normalized}"
        parsed = urlparse(normalized)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise AssetValidationError("1688 相册返回的图片 URL 不是 HTTP(S) 地址")
        return normalized
