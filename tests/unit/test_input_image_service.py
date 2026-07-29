"""验证 Coze 本地图片目录的发现、排序和数量约束。"""

from pathlib import Path

import pytest

from auto_listing.domain.errors import WorkflowInputError
from auto_listing.services.input_image_service import discover_coze_input_images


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
