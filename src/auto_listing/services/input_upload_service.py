"""把前端上传的图片物化为目录工作流可直接消费的输入目录。"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from auto_listing.domain.errors import WorkflowInputError
from auto_listing.services.input_image_service import _read_validated_image

_INPUT_REF_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")
_MIME_SUFFIXES = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}
_SLOT_DIRECTORIES = ("sku", "moban", "detail_image", "main")


@dataclass(frozen=True, slots=True)
class UploadedInputImage:
    """表示一张待写入输入目录的上传图片。"""

    slot: str
    filename: str
    content: bytes


@dataclass(frozen=True, slots=True)
class MaterializedInputDirectory:
    """表示一次上传后真实落盘的输入目录及其分槽计数。"""

    input_ref: str
    counts: dict[str, int]


class InputUploadService:
    """在配置输入根目录内创建按槽位组织的商品图片目录。"""

    def __init__(self, root: Path) -> None:
        """保存规范化输入根目录，写入时按需创建商品子目录。"""
        self.root = Path(root).resolve()

    def materialize(
        self,
        input_ref: str,
        images: list[UploadedInputImage],
        workflow_parameters: dict[str, object],
    ) -> MaterializedInputDirectory:
        """校验全部图片后一次性写入目录，并生成 workflow.json。"""
        reference = input_ref.strip()
        if not _INPUT_REF_PATTERN.fullmatch(reference):
            raise WorkflowInputError("输入目录引用只能包含字母、数字、下划线、短横线")
        if not images:
            raise WorkflowInputError("至少需要上传一张图片")

        validated: list[tuple[str, str, bytes]] = []
        for index, image in enumerate(images):
            if image.slot not in _SLOT_DIRECTORIES:
                raise WorkflowInputError(f"不支持的图片槽位：{image.slot}")
            content, mime_type = _validate_upload(image, index)
            suffix = _MIME_SUFFIXES[mime_type]
            validated.append((image.slot, suffix, content))

        counts: dict[str, int] = {slot: 0 for slot in _SLOT_DIRECTORIES}
        for slot, _, _ in validated:
            counts[slot] += 1
        if counts["sku"] < 1:
            raise WorkflowInputError("SKU 图至少需要一张")
        if counts["moban"] != 1:
            raise WorkflowInputError(
                f"模板图必须恰好一张，当前为 {counts['moban']} 张"
            )
        if counts["main"] < 1:
            raise WorkflowInputError("百炼标题主图至少需要一张")

        target = self.root / reference
        if target.exists():
            raise WorkflowInputError(f"输入目录已存在，请更换任务 ID：{reference}")

        indexes = {slot: 0 for slot in _SLOT_DIRECTORIES}
        for slot, suffix, content in validated:
            slot_directory = target / slot
            slot_directory.mkdir(parents=True, exist_ok=True)
            path = slot_directory / f"{indexes[slot]:04d}{suffix}"
            path.write_bytes(content)
            indexes[slot] += 1

        (target / "workflow.json").write_text(
            json.dumps(workflow_parameters, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return MaterializedInputDirectory(input_ref=reference, counts=counts)


def _validate_upload(image: UploadedInputImage, index: int) -> tuple[bytes, str]:
    """复用目录工作流的图片校验规则，拒绝非图片和空内容。"""
    if not image.content:
        raise WorkflowInputError(f"上传图片为空：{image.filename or index}")
    return _decode_in_memory(image, index)


def _decode_in_memory(image: UploadedInputImage, index: int) -> tuple[bytes, str]:
    """在临时文件中借用既有严格校验，避免重复实现格式判定。"""
    from tempfile import TemporaryDirectory

    with TemporaryDirectory(prefix="auto-listing-upload-") as workspace:
        probe = Path(workspace) / f"{index:04d}"
        probe.write_bytes(image.content)
        return _read_validated_image(probe, label="上传")
