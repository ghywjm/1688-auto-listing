"""验证百炼标题本地图片上传、URL 转换和断点复用。"""

from pathlib import Path

from auto_listing.services.title_image_asset_service import TitleImageAssetService
from auto_listing.storage.artifact_store import ArtifactStore


class FakeAlbumClient:
    """记录标题图片上传调用并返回可访问的测试图片 URL。"""

    def __init__(self) -> None:
        """初始化上传次数和可预测的相册返回值。"""
        self.calls: list[tuple[str, str, bytes]] = []

    def upload_photo(
        self, album_name: str, file_name: str, image_bytes: bytes
    ) -> tuple[str, str]:
        """记录上传请求并返回一条 HTTPS 图片地址。"""
        self.calls.append((album_name, file_name, image_bytes))
        return str(len(self.calls)), f"https://cbu01.alicdn.com/title-{len(self.calls)}.jpg"


def test_prepare_uploads_main_images_and_persists_mapping(tmp_path: Path) -> None:
    """首次准备将 main 图片上传，并在任务目录保存可恢复映射。"""
    image_root = tmp_path / "inputs" / "TEST-001-images"
    main_directory = image_root / "main"
    main_directory.mkdir(parents=True)
    (main_directory / "b.jpg").write_bytes(b"second-image")
    (main_directory / "a.jpg").write_bytes(b"first-image")
    album = FakeAlbumClient()
    artifacts = ArtifactStore(tmp_path / "output")
    service = TitleImageAssetService(artifacts, album, "1688自动上架")

    urls = service.prepare("JOB-1", image_root)

    assert urls == [
        "https://cbu01.alicdn.com/title-1.jpg",
        "https://cbu01.alicdn.com/title-2.jpg",
    ]
    assert [call[1].startswith("title-1-") for call in album.calls] == [True, False]
    assert [call[1].startswith("title-2-") for call in album.calls] == [False, True]
    saved = artifacts.read_json("JOB-1", "title_image_uploads.json")
    assert isinstance(saved, dict)
    assert len(saved["uploads"]) == 2


def test_prepare_reuses_matching_sha256_without_reuploading(tmp_path: Path) -> None:
    """同一任务重跑且图片未变化时，直接复用已持久化的相册 URL。"""
    image_root = tmp_path / "images"
    main_directory = image_root / "main"
    main_directory.mkdir(parents=True)
    (main_directory / "a.jpg").write_bytes(b"same-image")
    album = FakeAlbumClient()
    service = TitleImageAssetService(ArtifactStore(tmp_path / "output"), album, "1688自动上架")

    first_urls = service.prepare("JOB-2", image_root)
    second_urls = service.prepare("JOB-2", image_root)

    assert second_urls == first_urls
    assert len(album.calls) == 1


def test_prepare_normalizes_protocol_relative_album_url(tmp_path: Path) -> None:
    """相册返回双斜杠 URL 时补齐 HTTPS 后才能传给百炼。"""
    image_root = tmp_path / "images"
    main_directory = image_root / "main"
    main_directory.mkdir(parents=True)
    (main_directory / "a.jpg").write_bytes(b"image")

    class RelativeUrlAlbumClient(FakeAlbumClient):
        """返回协议相对 URL，模拟历史相册接口响应。"""

        def upload_photo(
            self, album_name: str, file_name: str, image_bytes: bytes
        ) -> tuple[str, str]:
            """记录调用并返回未携带协议的图片地址。"""
            self.calls.append((album_name, file_name, image_bytes))
            return "1", "//cbu01.alicdn.com/title.jpg"

    service = TitleImageAssetService(
        ArtifactStore(tmp_path / "output"), RelativeUrlAlbumClient(), "1688自动上架"
    )

    assert service.prepare("JOB-3", image_root) == [
        "https://cbu01.alicdn.com/title.jpg"
    ]
