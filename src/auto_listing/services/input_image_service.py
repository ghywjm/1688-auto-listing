"""发现并校验 Coze 与百炼工作流使用的本地图片目录。"""

from __future__ import annotations

import base64
from io import BytesIO
from pathlib import Path, PureWindowsPath

from PIL import Image, UnidentifiedImageError

from auto_listing.domain.errors import WorkflowInputError

_SUPPORTED_IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}
_BAILIAN_IMAGE_MIME_TYPES = {
    "JPEG": "image/jpeg",
    "PNG": "image/png",
    "WEBP": "image/webp",
}
_BAILIAN_IMAGE_MAX_BYTES = 20 * 1024 * 1024
_ARRAY_DIRECTORIES = {
    "main_image": "main",
    "detail_image": "detail_image",
    "comimage": "comimage",
    "sku_info": "sku",
}
_REQUIRED_ARRAY_FIELDS = {"main_image", "detail_image", "comimage"}


class InputDirectoryResolver:
    """把外部输入引用安全地解析到配置的项目输入根目录内。"""

    def __init__(self, root: Path) -> None:
        """保存规范化输入根目录，不隐式创建用户源数据目录。"""
        self.root = Path(root).resolve()

    def resolve(self, input_ref: str) -> Path:
        """验证相对引用不会逃逸，并返回存在的真实输入目录。"""
        value = input_ref.strip()
        relative = Path(value)
        windows = PureWindowsPath(value)
        if (
            not value
            or relative.is_absolute()
            or windows.is_absolute()
            or bool(windows.drive)
            or ".." in relative.parts
            or ".." in windows.parts
        ):
            raise WorkflowInputError("输入目录引用必须是输入根目录内的安全相对路径")

        candidate = self.root / relative
        _ensure_no_symlink_components(candidate, self.root)
        resolved = candidate.resolve()
        if resolved == self.root:
            raise WorkflowInputError("输入目录引用不能直接指向输入根目录")
        if not resolved.is_relative_to(self.root):
            raise WorkflowInputError("输入目录引用解析后逃逸输入根目录")
        if not resolved.is_dir():
            raise WorkflowInputError(f"工作流输入目录不存在：{input_ref}")
        return resolved


def discover_coze_input_images(root: Path) -> dict[str, object]:
    """按稳定目录映射发现图片，并返回 Coze 正式输入字段。"""
    root = Path(root).resolve()
    if not root.is_dir():
        raise WorkflowInputError(f"Coze 图片输入目录不存在：{root}")

    result: dict[str, object] = {}
    for field, directory_name in _ARRAY_DIRECTORIES.items():
        paths = _discover_images(root / directory_name, trusted_root=root)
        if field in _REQUIRED_ARRAY_FIELDS and not paths:
            raise WorkflowInputError(
                f"Coze 图片字段 {field} 至少需要一张图片：{root / directory_name}"
            )
        result[field] = [str(path) for path in paths]

    templates = _discover_images(root / "moban", trusted_root=root)
    if len(templates) != 1:
        raise WorkflowInputError(
            f"Coze 图片字段 moban 必须恰好包含一张非空图片，当前为 "
            f"{len(templates)} 张：{root / 'moban'}"
        )
    result["moban"] = str(templates[0])
    return result


def discover_bailian_main_images(root: Path) -> list[Path]:
    """发现百炼标题使用的 main 图片并校验至少一张。"""
    root = Path(root).resolve()
    if not root.is_dir():
        raise WorkflowInputError(f"百炼图片输入目录不存在：{root}")
    paths = _discover_images(root / "main", trusted_root=root)
    if not paths:
        raise WorkflowInputError(f"百炼标题至少需要一张主图：{root / 'main'}")
    return paths


def encode_bailian_main_images(root: Path) -> list[str]:
    """验证本地主图并在内存中编码为百炼可接收的 Base64 Data URL。"""
    encoded_images: list[str] = []
    for path in discover_bailian_main_images(root):
        try:
            content = path.read_bytes()
        except OSError as exc:
            raise WorkflowInputError(f"百炼标题图片不可读取：{path}") from exc
        if len(content) > _BAILIAN_IMAGE_MAX_BYTES:
            raise WorkflowInputError(f"百炼标题图片超过 20 MiB：{path.name}")

        try:
            with Image.open(BytesIO(content)) as image:
                image_format = (image.format or "").upper()
                image.verify()
        except (OSError, UnidentifiedImageError) as exc:
            raise WorkflowInputError(f"百炼标题输入不是有效图片：{path.name}") from exc

        mime_type = _BAILIAN_IMAGE_MIME_TYPES.get(image_format)
        if mime_type is None:
            raise WorkflowInputError(f"百炼标题图片格式不受支持：{path.name}")
        encoded = base64.b64encode(content).decode("ascii")
        encoded_images.append(f"data:{mime_type};base64,{encoded}")
    return encoded_images


def _discover_images(directory: Path, *, trusted_root: Path) -> list[Path]:
    """递归发现支持格式的非空可读文件并稳定排序。"""
    trusted_root = Path(trusted_root).resolve()
    directory = Path(directory)
    _ensure_no_symlink_components(directory, trusted_root)
    if not directory.is_dir():
        return []

    paths: list[Path] = []
    for path in directory.rglob("*"):
        _ensure_no_symlink_components(path, trusted_root)
        if path.is_file() and path.suffix.lower() in _SUPPORTED_IMAGE_SUFFIXES:
            paths.append(path)
    paths.sort(key=lambda path: path.relative_to(directory).as_posix().casefold())
    for path in paths:
        try:
            with path.open("rb") as stream:
                if not stream.read(1):
                    raise WorkflowInputError(f"工作流图片文件为空：{path}")
        except OSError as exc:
            raise WorkflowInputError(f"工作流图片文件不可读取：{path}：{exc}") from exc
    return paths


def _ensure_no_symlink_components(path: Path, trusted_root: Path) -> None:
    """拒绝受信根目录之外的路径及其任意符号链接组件。"""
    try:
        relative = path.relative_to(trusted_root)
    except ValueError as exc:
        raise WorkflowInputError(f"工作流图片路径逃逸输入目录：{path}") from exc

    current = trusted_root
    for part in relative.parts:
        current /= part
        if current.is_symlink():
            raise WorkflowInputError(
                f"工作流输入路径不得包含可能逃逸的符号链接：{current}"
            )
