"""验证 Coze 本地图片目录的发现、排序和数量约束。"""

from pathlib import Path

import pytest

from auto_listing.domain.errors import YamlRunnerError
from auto_listing.services.input_image_service import discover_coze_input_images


def _write_image(path: Path, content: bytes = b"image") -> Path:
    """创建一个非空测试图片文件。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def _valid_tree(root: Path) -> None:
    """创建满足最小数量要求的输入目录。"""
    _write_image(root / "main" / "01.jpg")
    _write_image(root / "detail_image" / "01.png")
    _write_image(root / "comimage" / "01.webp")
    _write_image(root / "moban" / "template.jpeg")


def test_discover_coze_input_images_recurses_filters_and_sorts(tmp_path: Path) -> None:
    """支持的图片递归发现并按相对路径不区分大小写稳定排序。"""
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

    result = discover_coze_input_images(root)

    assert result == {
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
    """SKU 文件夹允许不存在并转换为空数组。"""
    root = tmp_path / "product"
    _valid_tree(root)

    result = discover_coze_input_images(root)

    assert result["sku_info"] == []


@pytest.mark.parametrize(
    ("folder", "field"),
    [
        ("main", "main_image"),
        ("detail_image", "detail_image"),
        ("comimage", "comimage"),
    ],
)
def test_discover_requires_each_required_array(
    tmp_path: Path,
    folder: str,
    field: str,
) -> None:
    """任一必填图片分类为空时在提交前返回可定位错误。"""
    root = tmp_path / "product"
    _valid_tree(root)
    (root / folder / next((root / folder).iterdir()).name).unlink()

    with pytest.raises(YamlRunnerError, match=field):
        discover_coze_input_images(root)


@pytest.mark.parametrize("template_count", [0, 2])
def test_discover_requires_exactly_one_template(
    tmp_path: Path,
    template_count: int,
) -> None:
    """模板目录必须恰好包含一张支持格式的图片。"""
    root = tmp_path / "product"
    _valid_tree(root)
    (root / "moban" / "template.jpeg").unlink()
    for index in range(template_count):
        _write_image(root / "moban" / f"template-{index}.jpg")

    with pytest.raises(YamlRunnerError, match="moban"):
        discover_coze_input_images(root)


def test_discover_rejects_empty_image_file(tmp_path: Path) -> None:
    """零字节图片不能进入 Coze 上传队列。"""
    root = tmp_path / "product"
    _valid_tree(root)
    (root / "main" / "01.jpg").write_bytes(b"")

    with pytest.raises(YamlRunnerError, match="为空"):
        discover_coze_input_images(root)


def test_discover_rejects_missing_root(tmp_path: Path) -> None:
    """输入根目录不存在时返回明确错误。"""
    missing = tmp_path / "missing"

    with pytest.raises(YamlRunnerError, match="不存在"):
        discover_coze_input_images(missing)
