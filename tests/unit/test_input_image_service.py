"""验证本地商品素材的安全读取。"""

import hashlib
from pathlib import Path

import pytest
from PIL import Image

import auto_listing.services.input_image_service as input_image_service
from auto_listing.domain.errors import WorkflowInputError
from auto_listing.services.input_image_service import (
    InputDirectoryResolver,
    encode_bailian_main_images,
    prepare_bailian_main_images,
    read_local_video,
)


def _write_image(path: Path, content: bytes = b"image") -> Path:
    """创建一个测试图片文件。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def _valid_tree(root: Path) -> None:
    """创建满足最小输入要求的目录树。"""
    _write_image(root / "sku" / "01.jpg")
    _write_image(root / "moban" / "template.jpeg")


def _write_valid_png(path: Path, color: str = "white") -> Path:
    """创建内容和扩展名一致的 PNG 测试图片。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (2, 2), color).save(path)
    return path








def test_resolve_input_directory_stays_under_root(tmp_path: Path) -> None:
    """安全引用应解析到输入根目录中的真实目录。"""
    directory = tmp_path / "inputs" / "nested" / "product"
    directory.mkdir(parents=True)

    resolved = InputDirectoryResolver(tmp_path / "inputs").resolve("nested/product")

    assert resolved == directory


@pytest.mark.parametrize(
    "value",
    ["", ".", "../escape", "nested/../../escape", "/tmp/escape", r"C:\escape"],
)
def test_resolve_input_directory_rejects_unsafe_reference(
    tmp_path: Path,
    value: str,
) -> None:
    """空值、绝对路径、盘符和父级跳转都必须被拒绝。"""
    with pytest.raises(WorkflowInputError, match="输入目录引用"):
        InputDirectoryResolver(tmp_path / "inputs").resolve(value)


def test_resolve_input_directory_rejects_symlink_escape(tmp_path: Path) -> None:
    """解析后逃逸根目录的符号链接必须被拒绝。"""
    input_root = tmp_path / "inputs"
    outside = tmp_path / "outside"
    input_root.mkdir()
    outside.mkdir()
    (input_root / "linked").symlink_to(outside, target_is_directory=True)

    with pytest.raises(WorkflowInputError, match="逃逸"):
        InputDirectoryResolver(input_root).resolve("linked")


def test_resolve_input_directory_rejects_symlink_inside_root(tmp_path: Path) -> None:
    """即使目标仍在输入根目录内，引用路径也不得经过符号链接。"""
    input_root = tmp_path / "inputs"
    product = input_root / "product"
    product.mkdir(parents=True)
    (input_root / "linked").symlink_to(product, target_is_directory=True)

    with pytest.raises(WorkflowInputError, match="符号链接"):
        InputDirectoryResolver(input_root).resolve("linked")


def test_resolve_input_directory_requires_existing_directory(tmp_path: Path) -> None:
    """安全但不存在的引用应返回清晰错误。"""
    with pytest.raises(WorkflowInputError, match="不存在"):
        InputDirectoryResolver(tmp_path / "inputs").resolve("missing")






def test_encode_bailian_images_as_data_urls(tmp_path: Path) -> None:
    """本地主图应在内存中转换成匹配真实格式的 Data URL。"""
    root = tmp_path / "product"
    path = root / "main" / "main.png"
    path.parent.mkdir(parents=True)
    Image.new("RGB", (2, 2), "white").save(path)

    encoded = encode_bailian_main_images(root)

    assert len(encoded) == 1
    assert encoded[0].startswith("data:image/png;base64,")


def test_prepare_bailian_images_builds_portable_content_manifest(
    tmp_path: Path,
) -> None:
    """百炼请求和审计清单必须来自同一次受控读取。"""
    root = tmp_path / "product"
    path = _write_valid_png(root / "main" / "main.png")

    prepared = prepare_bailian_main_images(root)

    assert prepared.image_urls[0].startswith("data:image/png;base64,")
    assert len(prepared.files) == 1
    assert prepared.files[0].relative_path == "main/main.png"
    assert prepared.files[0].size_bytes == path.stat().st_size
    assert prepared.files[0].media_type == "image/png"
    assert prepared.files[0].sha256 == hashlib.sha256(path.read_bytes()).hexdigest()






def test_encode_bailian_images_rejects_invalid_content(tmp_path: Path) -> None:
    """伪装成图片扩展名的无效内容必须在远程提交前失败。"""
    root = tmp_path / "product"
    _write_image(root / "main" / "main.jpg", b"not-an-image")

    with pytest.raises(WorkflowInputError, match="有效图片"):
        encode_bailian_main_images(root)


def test_encode_bailian_images_rejects_oversize(tmp_path: Path) -> None:
    """超过百炼本地图片上限的文件不得编码进请求。"""
    root = tmp_path / "product"
    _write_image(
        root / "main" / "main.jpg",
        b"x" * (20 * 1024 * 1024 + 1),
    )

    with pytest.raises(WorkflowInputError, match="20 MiB"):
        encode_bailian_main_images(root)


def test_resolve_file_returns_existing_file_under_root(tmp_path: Path) -> None:
    """安全引用应解析到输入根目录中的真实文件。"""
    video = tmp_path / "inputs" / "videos" / "main.mp4"
    video.parent.mkdir(parents=True)
    video.write_bytes(b"video-bytes")

    resolved = InputDirectoryResolver(tmp_path / "inputs").resolve_file("videos/main.mp4")

    assert resolved == video


@pytest.mark.parametrize(
    "value",
    ["", "../escape.mp4", "nested/../../escape.mp4", "/tmp/escape.mp4", r"C:\escape.mp4"],
)
def test_resolve_file_rejects_unsafe_reference(tmp_path: Path, value: str) -> None:
    """空值、绝对路径、盘符和父级跳转都必须被拒绝。"""
    with pytest.raises(WorkflowInputError, match="输入文件引用"):
        InputDirectoryResolver(tmp_path / "inputs").resolve_file(value)


def test_resolve_file_rejects_symlink_escape(tmp_path: Path) -> None:
    """解析后逃逸根目录的符号链接必须被拒绝。"""
    input_root = tmp_path / "inputs"
    outside = tmp_path / "outside" / "secret.mp4"
    input_root.mkdir()
    outside.parent.mkdir(parents=True)
    outside.write_bytes(b"video-bytes")
    (input_root / "linked.mp4").symlink_to(outside)

    with pytest.raises(WorkflowInputError, match="逃逸"):
        InputDirectoryResolver(input_root).resolve_file("linked.mp4")


def test_resolve_file_requires_existing_file(tmp_path: Path) -> None:
    """安全但不存在的引用应返回清晰错误。"""
    with pytest.raises(WorkflowInputError, match="不存在"):
        InputDirectoryResolver(tmp_path / "inputs").resolve_file("missing.mp4")


def test_resolve_file_rejects_directory(tmp_path: Path) -> None:
    """引用一个目录而非文件时必须拒绝。"""
    directory = tmp_path / "inputs" / "videos"
    directory.mkdir(parents=True)

    with pytest.raises(WorkflowInputError, match="不存在"):
        InputDirectoryResolver(tmp_path / "inputs").resolve_file("videos")


def test_read_local_video_returns_bytes_and_mime(tmp_path: Path) -> None:
    """支持格式的视频文件必须原样读取并返回可信 MIME。"""
    video = tmp_path / "main.mp4"
    video.write_bytes(b"video-bytes")

    content, mime_type = read_local_video(video)

    assert content == b"video-bytes"
    assert mime_type == "video/mp4"


def test_read_local_video_rejects_unsupported_extension(tmp_path: Path) -> None:
    """不受支持的扩展名必须在上传前明确拒绝。"""
    video = tmp_path / "main.webm"
    video.write_bytes(b"video-bytes")

    with pytest.raises(WorkflowInputError, match="格式不受支持"):
        read_local_video(video)


def test_read_local_video_rejects_empty_file(tmp_path: Path) -> None:
    """空视频文件必须在上传前明确拒绝。"""
    video = tmp_path / "main.mp4"
    video.write_bytes(b"")

    with pytest.raises(WorkflowInputError, match="为空"):
        read_local_video(video)


def test_read_local_video_rejects_oversize(tmp_path: Path) -> None:
    """超过 50 MiB 的视频文件必须在上传前明确拒绝。"""
    video = tmp_path / "main.mp4"
    video.write_bytes(b"x" * (50 * 1024 * 1024 + 1))

    with pytest.raises(WorkflowInputError, match="50 MiB"):
        read_local_video(video)
