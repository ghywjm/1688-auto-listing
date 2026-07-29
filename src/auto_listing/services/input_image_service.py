"""发现并校验 Coze 与百炼工作流使用的本地图片目录。"""

from __future__ import annotations

from pathlib import Path

from auto_listing.domain.errors import WorkflowInputError

_SUPPORTED_IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}
_ARRAY_DIRECTORIES = {
    "main_image": "main",
    "detail_image": "detail_image",
    "comimage": "comimage",
    "sku_info": "sku",
}
_REQUIRED_ARRAY_FIELDS = {"main_image", "detail_image", "comimage"}


def discover_coze_input_images(root: Path) -> dict[str, object]:
    """按稳定目录映射发现图片，并返回 Coze 正式输入字段。"""
    root = Path(root)
    if not root.is_dir():
        raise WorkflowInputError(f"Coze 图片输入目录不存在：{root}")

    result: dict[str, object] = {}
    for field, directory_name in _ARRAY_DIRECTORIES.items():
        paths = _discover_images(root / directory_name)
        if field in _REQUIRED_ARRAY_FIELDS and not paths:
            raise WorkflowInputError(
                f"Coze 图片字段 {field} 至少需要一张图片：{root / directory_name}"
            )
        result[field] = [str(path) for path in paths]

    templates = _discover_images(root / "moban")
    if len(templates) != 1:
        raise WorkflowInputError(
            f"Coze 图片字段 moban 必须恰好包含一张非空图片，当前为 "
            f"{len(templates)} 张：{root / 'moban'}"
        )
    result["moban"] = str(templates[0])
    return result


def discover_bailian_main_images(root: Path) -> list[Path]:
    """发现百炼标题使用的 main 图片并校验至少一张。"""
    root = Path(root)
    if not root.is_dir():
        raise WorkflowInputError(f"百炼图片输入目录不存在：{root}")
    paths = _discover_images(root / "main")
    if not paths:
        raise WorkflowInputError(f"百炼标题至少需要一张主图：{root / 'main'}")
    return paths


def _discover_images(directory: Path) -> list[Path]:
    """递归发现支持格式的非空可读文件并稳定排序。"""
    if not directory.is_dir():
        return []
    paths = [
        path
        for path in directory.rglob("*")
        if path.is_file() and path.suffix.lower() in _SUPPORTED_IMAGE_SUFFIXES
    ]
    paths.sort(key=lambda path: path.relative_to(directory).as_posix().casefold())
    for path in paths:
        try:
            with path.open("rb") as stream:
                if not stream.read(1):
                    raise WorkflowInputError(f"工作流图片文件为空：{path}")
        except OSError as exc:
            raise WorkflowInputError(f"工作流图片文件不可读取：{path}：{exc}") from exc
    return paths
