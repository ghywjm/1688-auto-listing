"""发现并校验 Coze 与百炼工作流使用的本地图片目录。"""

from __future__ import annotations

import base64
import hashlib
import os
import stat
from dataclasses import dataclass, field as dataclass_field
from io import BytesIO
from pathlib import Path, PureWindowsPath
from tempfile import TemporaryDirectory

from PIL import Image, UnidentifiedImageError

from auto_listing.domain.directory_workflows import DirectoryInputFile
from auto_listing.domain.errors import WorkflowInputError

_SUPPORTED_IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}
_BAILIAN_IMAGE_MIME_TYPES = {
    "JPEG": "image/jpeg",
    "PNG": "image/png",
    "WEBP": "image/webp",
}
_BAILIAN_IMAGE_MAX_BYTES = 20 * 1024 * 1024
_VIDEO_MIME_TYPES = {
    ".mp4": "video/mp4",
    ".mov": "video/quicktime",
    ".avi": "video/x-msvideo",
}
_VIDEO_MAX_BYTES = 50 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class PreparedBailianMainImages:
    """绑定百炼内存图片参数与同一次读取生成的文件证据。"""

    image_urls: list[str]
    files: list[DirectoryInputFile]


@dataclass(frozen=True, slots=True)
class PreparedCozeInputImages:
    """绑定 Coze 本地上传参数与其对应的文件证据。"""

    parameters: dict[str, object]
    files: list[DirectoryInputFile]
    _workspace: TemporaryDirectory[str] = dataclass_field(repr=False)

    def cleanup(self) -> None:
        """释放只在本次 Coze 上传期间存在的私有图片副本。"""
        self._workspace.cleanup()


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

    def resolve_file(self, input_ref: str) -> Path:
        """验证相对引用不会逃逸，并返回输入根目录内存在的普通文件。"""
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
            raise WorkflowInputError("输入文件引用必须是输入根目录内的安全相对路径")

        candidate = self.root / relative
        _ensure_no_symlink_components(candidate, self.root)
        resolved = candidate.resolve()
        if not resolved.is_relative_to(self.root):
            raise WorkflowInputError("输入文件引用解析后逃逸输入根目录")
        if not resolved.is_file():
            raise WorkflowInputError(f"工作流输入文件不存在：{input_ref}")
        return resolved


def read_local_video(path: Path) -> tuple[bytes, str]:
    """一次性读取并校验本地视频文件，返回原始字节和可信 MIME。"""
    suffix = path.suffix.lower()
    mime_type = _VIDEO_MIME_TYPES.get(suffix)
    if mime_type is None:
        raise WorkflowInputError(f"视频文件格式不受支持：{path.name}")
    descriptor: int | None = None
    try:
        flags = (
            os.O_RDONLY
            | getattr(os, "O_CLOEXEC", 0)
            | getattr(os, "O_NOFOLLOW", 0)
        )
        descriptor = os.open(path, flags)
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise OSError("输入视频不是普通文件")
        with os.fdopen(descriptor, "rb") as stream:
            descriptor = None
            content = stream.read()
    except OSError as exc:
        raise WorkflowInputError(f"视频文件不可读取：{path}") from exc
    finally:
        if descriptor is not None:
            os.close(descriptor)
    if not content:
        raise WorkflowInputError(f"视频文件为空：{path.name}")
    if len(content) > _VIDEO_MAX_BYTES:
        raise WorkflowInputError(f"视频文件超过 50 MiB：{path.name}")
    return content, mime_type


def discover_coze_input_images(root: Path) -> dict[str, object]:
    """按稳定目录映射发现图片，并返回 Coze 正式输入字段。"""
    root = Path(root).resolve()
    if not root.is_dir():
        raise WorkflowInputError(f"Coze 图片输入目录不存在：{root}")

    result: dict[str, object] = {}

    # main_image: 主图 + SKU 图
    main_paths = _discover_images(root / "main", trusted_root=root)
    sku_paths = _discover_images(root / "sku", trusted_root=root)
    main_image_paths = main_paths + sku_paths
    if not main_image_paths:
        raise WorkflowInputError(
            f"Coze 图片字段 main_image 至少需要一张图片：{root / 'main'} 或 {root / 'sku'}"
        )
    result["main_image"] = [str(path) for path in main_image_paths]

    # moban: 模板图
    templates = _discover_images(root / "moban", trusted_root=root)
    if len(templates) != 1:
        raise WorkflowInputError(
            f"Coze 图片字段 moban 必须恰好包含一张非空图片，当前为 "
            f"{len(templates)} 张：{root / 'moban'}"
        )
    result["moban"] = str(templates[0])

    # detail_image: 详情图
    detail_paths = _discover_images(root / "detail_image", trusted_root=root)
    if detail_paths:
        result["detail_image"] = [str(path) for path in detail_paths]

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
    return prepare_bailian_main_images(root).image_urls


def prepare_bailian_main_images(root: Path) -> PreparedBailianMainImages:
    """从同一批受控文件内容生成百炼参数和可迁移审计清单。"""
    root = Path(root).resolve()
    encoded_images: list[str] = []
    files: list[DirectoryInputFile] = []
    for path in discover_bailian_main_images(root):
        content, mime_type = _read_validated_image(
            path,
            label="百炼标题",
            max_bytes=_BAILIAN_IMAGE_MAX_BYTES,
        )
        encoded = base64.b64encode(content).decode("ascii")
        encoded_images.append(f"data:{mime_type};base64,{encoded}")
        files.append(_build_input_file(root, path, content, mime_type))
    return PreparedBailianMainImages(image_urls=encoded_images, files=files)


def prepare_coze_input_images(root: Path) -> PreparedCozeInputImages:
    """发现 Coze 上传参数并为实际上传文件生成内容清单。"""
    root = Path(root).resolve()
    parameters = discover_coze_input_images(root)
    workspace = TemporaryDirectory(prefix="auto-listing-coze-")
    workspace_root = Path(workspace.name)
    copied_parameters = dict(parameters)
    files: list[DirectoryInputFile] = []
    try:
        value = parameters["main_image"]
        if not isinstance(value, list):
            raise WorkflowInputError("Coze 图片字段 main_image 必须是文件路径数组")
        copied_paths: list[str] = []
        for index, item in enumerate(value):
            source = Path(str(item))
            copied_path, evidence = _copy_validated_image(
                root,
                source,
                workspace_root,
                "main_image",
                index,
            )
            copied_paths.append(str(copied_path))
            files.append(evidence)
        copied_parameters["main_image"] = copied_paths

        template = parameters["moban"]
        if not isinstance(template, str):
            raise WorkflowInputError("Coze 图片字段 moban 必须是单个文件路径")
        copied_template, evidence = _copy_validated_image(
            root,
            Path(template),
            workspace_root,
            "moban",
            0,
        )
        copied_parameters["moban"] = str(copied_template)
        files.append(evidence)
    except Exception:
        workspace.cleanup()
        raise

    return PreparedCozeInputImages(
        parameters=copied_parameters,
        files=files,
        _workspace=workspace,
    )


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
            raise WorkflowInputError(f"工作流输入路径不得包含可能逃逸的符号链接：{current}")


def _read_validated_image(
    path: Path,
    *,
    label: str,
    max_bytes: int | None = None,
) -> tuple[bytes, str]:
    """一次性读取并验证图片内容，返回原始字节和可信 MIME。"""
    descriptor: int | None = None
    try:
        flags = (
            os.O_RDONLY
            | getattr(os, "O_CLOEXEC", 0)
            | getattr(
                os,
                "O_NOFOLLOW",
                0,
            )
        )
        descriptor = os.open(path, flags)
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise OSError("输入图片不是普通文件")
        with os.fdopen(descriptor, "rb") as stream:
            descriptor = None
            content = stream.read()
    except OSError as exc:
        raise WorkflowInputError(f"{label}图片不可读取：{path}") from exc
    finally:
        if descriptor is not None:
            os.close(descriptor)
    if max_bytes is not None and len(content) > max_bytes:
        raise WorkflowInputError(f"{label}图片超过 20 MiB：{path.name}")

    try:
        with Image.open(BytesIO(content)) as image:
            image_format = (image.format or "").upper()
            image.verify()
    except (OSError, UnidentifiedImageError) as exc:
        raise WorkflowInputError(f"{label}输入不是有效图片：{path.name}") from exc

    mime_type = _BAILIAN_IMAGE_MIME_TYPES.get(image_format)
    if mime_type is None:
        raise WorkflowInputError(f"{label}图片格式不受支持：{path.name}")
    return content, mime_type


def _build_input_file(
    root: Path,
    path: Path,
    content: bytes,
    mime_type: str,
) -> DirectoryInputFile:
    """把受控文件转换成不含机器绝对路径的内容证据。"""
    return DirectoryInputFile(
        relative_path=path.relative_to(root).as_posix(),
        size_bytes=len(content),
        media_type=mime_type,
        sha256=hashlib.sha256(content).hexdigest(),
    )


def _copy_validated_image(
    root: Path,
    source: Path,
    workspace_root: Path,
    field_name: str,
    index: int,
) -> tuple[Path, DirectoryInputFile]:
    """把一次受控读取的字节同时用于清单和私有上传副本。"""
    content, mime_type = _read_validated_image(source, label="Coze 图片")
    suffix = source.suffix.lower()
    target = workspace_root / field_name / f"{index:04d}{suffix}"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)
    target.chmod(0o400)
    return target, _build_input_file(root, source, content, mime_type)
