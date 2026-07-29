"""验证 Coze 本地图片目录的发现、排序和数量约束。"""

import hashlib
from pathlib import Path

import pytest
from PIL import Image

import auto_listing.services.input_image_service as input_image_service
from auto_listing.domain.errors import WorkflowInputError
from auto_listing.services.input_image_service import (
    InputDirectoryResolver,
    discover_coze_input_images,
    encode_bailian_main_images,
    prepare_bailian_main_images,
    prepare_coze_input_images,
)


def _write_image(path: Path, content: bytes = b"image") -> Path:
    """创建一个测试图片文件。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def _valid_tree(root: Path) -> None:
    """创建满足最小输入要求的目录树。"""
    _write_image(root / "main" / "01.jpg")
    _write_image(root / "detail_image" / "01.png")
    _write_image(root / "comimage" / "01.webp")
    _write_image(root / "moban" / "template.jpeg")


def _write_valid_png(path: Path, color: str = "white") -> Path:
    """创建内容和扩展名一致的 PNG 测试图片。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (2, 2), color).save(path)
    return path


def test_discover_coze_input_images_recurses_filters_and_sorts(tmp_path: Path) -> None:
    """递归发现支持格式并按相对路径稳定排序。"""
    root = tmp_path / "product"
    _write_image(root / "main" / "B.JPG")
    _write_image(root / "main" / "nested" / "a.jpeg")
    _write_image(root / "main" / "nested" / "ignored.gif")
    _write_image(root / "detail_image" / "Z.PNG")
    _write_image(root / "detail_image" / "a.webp")
    _write_image(root / "comimage" / "only.jpg")
    _write_image(root / "sku" / "02.WEBP")
    _write_image(root / "sku" / "nested" / "01.png")
    template = _write_image(root / "moban" / "template.JPEG")

    assert discover_coze_input_images(root) == {
        "main_image": [
            str(root / "main" / "B.JPG"),
            str(root / "main" / "nested" / "a.jpeg"),
        ],
        "detail_image": [
            str(root / "detail_image" / "a.webp"),
            str(root / "detail_image" / "Z.PNG"),
        ],
        "comimage": [str(root / "comimage" / "only.jpg")],
        "sku_info": [
            str(root / "sku" / "02.WEBP"),
            str(root / "sku" / "nested" / "01.png"),
        ],
        "moban": str(template),
    }


def test_discover_allows_missing_optional_sku_directory(tmp_path: Path) -> None:
    """SKU 图片目录允许缺失并转换为空数组。"""
    root = tmp_path / "product"
    _valid_tree(root)

    assert discover_coze_input_images(root)["sku_info"] == []


@pytest.mark.parametrize("folder", ["main", "detail_image", "comimage"])
def test_discover_requires_each_required_array(
    tmp_path: Path,
    folder: str,
) -> None:
    """任一必需图片分类为空时必须在提交前失败。"""
    root = tmp_path / "product"
    _valid_tree(root)
    next((root / folder).iterdir()).unlink()

    with pytest.raises(WorkflowInputError, match=folder):
        discover_coze_input_images(root)


def test_discover_requires_exactly_one_nonempty_template(tmp_path: Path) -> None:
    """模板目录必须恰好存在一张非空图片。"""
    root = tmp_path / "product"
    _valid_tree(root)
    (root / "moban" / "template.jpeg").write_bytes(b"")

    with pytest.raises(WorkflowInputError, match="moban"):
        discover_coze_input_images(root)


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


def test_discover_rejects_symlinked_category_directory(tmp_path: Path) -> None:
    """分类目录不得通过符号链接读取输入目录之外的图片。"""
    root = tmp_path / "product"
    outside = tmp_path / "outside"
    _valid_tree(root)
    (root / "main" / "01.jpg").unlink()
    (root / "main").rmdir()
    _write_image(outside / "01.jpg")
    (root / "main").symlink_to(outside, target_is_directory=True)

    with pytest.raises(WorkflowInputError, match="符号链接"):
        discover_coze_input_images(root)


def test_discover_rejects_symlinked_image_file(tmp_path: Path) -> None:
    """图片文件不得通过符号链接读取输入目录之外的内容。"""
    root = tmp_path / "product"
    outside = _write_image(tmp_path / "outside" / "secret.jpg")
    _valid_tree(root)
    (root / "main" / "01.jpg").unlink()
    (root / "main" / "linked.jpg").symlink_to(outside)

    with pytest.raises(WorkflowInputError, match="符号链接"):
        discover_coze_input_images(root)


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


def test_prepare_coze_images_builds_manifest_for_exact_remote_files(
    tmp_path: Path,
) -> None:
    """Coze 清单必须覆盖实际上传的全部图片且不含绝对路径。"""
    root = tmp_path / "product"
    paths = [
        _write_valid_png(root / "main" / "main.png", "red"),
        _write_valid_png(root / "detail_image" / "detail.png", "green"),
        _write_valid_png(root / "comimage" / "common.png", "blue"),
        _write_valid_png(root / "sku" / "sku.png", "yellow"),
        _write_valid_png(root / "moban" / "template.png", "black"),
    ]

    prepared = prepare_coze_input_images(root)
    remote_paths = [
        Path(str(prepared.parameters["main_image"][0])),
        Path(str(prepared.parameters["detail_image"][0])),
        Path(str(prepared.parameters["comimage"][0])),
        Path(str(prepared.parameters["sku_info"][0])),
        Path(str(prepared.parameters["moban"])),
    ]

    try:
        assert remote_paths != paths
        assert all(path.is_file() for path in remote_paths)
        assert [item.relative_path for item in prepared.files] == [
            "main/main.png",
            "detail_image/detail.png",
            "comimage/common.png",
            "sku/sku.png",
            "moban/template.png",
        ]
        assert all(not item.relative_path.startswith("/") for item in prepared.files)
        assert all(item.media_type == "image/png" for item in prepared.files)

        Image.new("RGB", (2, 2), "purple").save(paths[0])
        assert hashlib.sha256(remote_paths[0].read_bytes()).hexdigest() == (
            prepared.files[0].sha256
        )
        assert remote_paths[0].read_bytes() != paths[0].read_bytes()
    finally:
        prepared.cleanup()

    assert all(not path.exists() for path in remote_paths)


def test_prepare_coze_images_rejects_symlink_swap_before_controlled_read(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """发现后被替换成符号链接的源文件不得进入清单或临时副本。"""
    root = tmp_path / "product"
    _write_valid_png(root / "main" / "main.png")
    _write_valid_png(root / "detail_image" / "detail.png")
    _write_valid_png(root / "comimage" / "common.png")
    _write_valid_png(root / "moban" / "template.png")
    outside = _write_valid_png(tmp_path / "outside" / "secret.png", "black")
    original_discover = input_image_service.discover_coze_input_images

    def discover_then_swap(directory: Path) -> dict[str, object]:
        """先完成正常发现，再模拟攻击者把主图换成外部链接。"""
        parameters = original_discover(directory)
        source = root / "main" / "main.png"
        source.unlink()
        source.symlink_to(outside)
        return parameters

    monkeypatch.setattr(
        input_image_service,
        "discover_coze_input_images",
        discover_then_swap,
    )

    with pytest.raises(WorkflowInputError, match="符号链接|不可读取"):
        prepare_coze_input_images(root)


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
