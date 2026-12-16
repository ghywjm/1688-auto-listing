"""把前端上传的图片物化为目录工作流可直接消费的输入目录。"""

from __future__ import annotations

import json
import hashlib
import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from auto_listing.domain.errors import InputSnapshotConflictError, WorkflowInputError
from auto_listing.domain.task_input import (
    INPUT_IMAGE_SLOTS,
    MEASUREMENT_SLOTS,
    InputSlot,
    TaskInputFile,
    TaskInputSnapshot,
    build_task_input_snapshot,
)
from auto_listing.services.input_image_service import _read_validated_image

_INPUT_REF_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")
_MIME_SUFFIXES = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}
_VIDEO_SLOTS = ("main_video", "intro_video")
_VIDEO_SUFFIXES = {
    ".mp4": "video/mp4",
    ".mov": "video/quicktime",
    ".avi": "video/x-msvideo",
}
_VIDEO_MAX_BYTES = 50 * 1024 * 1024
_SNAPSHOT_FILE_NAME = "input_snapshot.v1.json"


@dataclass(frozen=True, slots=True)
class UploadedInputImage:
    """表示一张待写入输入目录的上传图片。"""

    slot: str
    filename: str
    content: bytes


@dataclass(frozen=True, slots=True)
class UploadedInputVideo:
    """表示一个待写入任务输入快照的视频。"""

    slot: str
    filename: str
    content: bytes


@dataclass(frozen=True, slots=True)
class MaterializedInputDirectory:
    """表示一次上传后真实落盘的输入目录及其分槽计数。"""

    input_ref: str
    counts: dict[str, int]
    snapshot: TaskInputSnapshot
    created: bool


class InputUploadService:
    """在配置输入根目录内创建按槽位组织的商品图片目录。"""

    def __init__(self, root: Path) -> None:
        """保存规范化输入根目录，写入时按需创建商品子目录。"""
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def materialize(
        self,
        input_ref: str,
        images: list[UploadedInputImage],
        workflow_parameters: dict[str, object],
        *,
        album_name: str | None = None,
        videos: list[UploadedInputVideo] | None = None,
    ) -> MaterializedInputDirectory:
        """校验并原子保存全部输入，相同内容重放时复用既有快照。"""
        reference = input_ref.strip()
        if not _INPUT_REF_PATTERN.fullmatch(reference):
            raise WorkflowInputError("输入目录引用只能包含字母、数字、下划线、短横线")
        if not images:
            raise WorkflowInputError("至少需要上传一张图片")

        validated: list[tuple[str, str, str, bytes, str]] = []
        for index, image in enumerate(images):
            if image.slot not in INPUT_IMAGE_SLOTS:
                raise WorkflowInputError(f"不支持的图片槽位：{image.slot}")
            content, mime_type = _validate_upload(image, index)
            suffix = _MIME_SUFFIXES[mime_type]
            validated.append((image.slot, suffix, mime_type, content, image.filename))

        counts: dict[str, int] = {
            slot: 0 for slot in (*INPUT_IMAGE_SLOTS, *_VIDEO_SLOTS)
        }
        for slot, _, _, _, _ in validated:
            counts[slot] += 1
        if counts["main"] < 1:
            raise WorkflowInputError("商品原图至少需要一张")

        indexes = {slot: 0 for slot in INPUT_IMAGE_SLOTS}
        planned_files: list[tuple[InputSlot, str, str, bytes, str]] = []
        for slot, suffix, media_type, content, original_name in validated:
            relative_path = f"{slot}/{indexes[slot]:04d}{suffix}"
            planned_files.append(
                (
                    cast(InputSlot, slot),
                    relative_path,
                    media_type,
                    content,
                    original_name,
                )
            )
            indexes[slot] += 1

        seen_video_slots: set[str] = set()
        for video in videos or []:
            if video.slot not in _VIDEO_SLOTS:
                raise WorkflowInputError(f"不支持的视频槽位：{video.slot}")
            if video.slot in seen_video_slots:
                raise WorkflowInputError(f"视频槽位最多一个文件：{video.slot}")
            seen_video_slots.add(video.slot)
            content, suffix, media_type = _validate_video(video)
            name = "main" if video.slot == "main_video" else "intro"
            planned_files.append(
                (
                    cast(InputSlot, video.slot),
                    f"videos/{name}{suffix}",
                    media_type,
                    content,
                    video.filename,
                )
            )
            counts[video.slot] += 1

        snapshot = build_task_input_snapshot(
            task_id=reference,
            album_name=album_name,
            workflow_parameters=workflow_parameters,
            files=[
                TaskInputFile(
                    slot=slot,
                    relative_path=relative_path,
                    original_name=original_name or Path(relative_path).name,
                    media_type=media_type,
                    size_bytes=len(content),
                    sha256=hashlib.sha256(content).hexdigest(),
                )
                for slot, relative_path, media_type, content, original_name in planned_files
            ],
        )
        target = self.root / reference
        if target.is_symlink():
            raise WorkflowInputError("输入目录不能是符号链接")
        if target.exists():
            return self._existing_result(target, reference, counts, snapshot)

        temporary = Path(
            tempfile.mkdtemp(prefix=f".{reference}-", dir=self.root)
        )
        try:
            for _, relative_path, _, content, _ in planned_files:
                path = temporary / relative_path
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content)
            (temporary / "workflow.json").write_text(
                json.dumps(
                    workflow_parameters,
                    ensure_ascii=False,
                    indent=2,
                    sort_keys=True,
                ),
                encoding="utf-8",
            )
            (temporary / _SNAPSHOT_FILE_NAME).write_text(
                snapshot.model_dump_json(indent=2),
                encoding="utf-8",
            )
            try:
                os.replace(temporary, target)
            except OSError:
                if target.is_dir():
                    return self._existing_result(
                        target,
                        reference,
                        counts,
                        snapshot,
                    )
                raise
        finally:
            if temporary.exists():
                shutil.rmtree(temporary)
        return MaterializedInputDirectory(
            input_ref=reference,
            counts=counts,
            snapshot=snapshot,
            created=True,
        )

    @staticmethod
    def _existing_result(
        target: Path,
        reference: str,
        counts: dict[str, int],
        expected: TaskInputSnapshot,
    ) -> MaterializedInputDirectory:
        """校验既有输入快照是否与本次重放完全一致。"""
        snapshot_path = target / _SNAPSHOT_FILE_NAME
        if not snapshot_path.is_file():
            raise WorkflowInputError(f"输入目录已存在但缺少快照：{reference}")
        try:
            existing = TaskInputSnapshot.model_validate_json(
                snapshot_path.read_text(encoding="utf-8")
            )
        except (OSError, ValueError) as exc:
            raise WorkflowInputError(f"既有输入快照无法读取：{reference}") from exc
        if existing.snapshot_sha256 != expected.snapshot_sha256:
            raise InputSnapshotConflictError(
                f"任务 {reference} 的输入快照不一致，禁止覆盖"
            )
        return MaterializedInputDirectory(
            input_ref=reference,
            counts=counts,
            snapshot=existing,
            created=False,
        )


def _validate_upload(image: UploadedInputImage, index: int) -> tuple[bytes, str]:
    """复用目录工作流的图片校验规则，拒绝非图片和空内容。"""
    if not image.content:
        raise WorkflowInputError(f"上传图片为空：{image.filename or index}")
    content, mime = _decode_in_memory(image, index)
    if image.slot in MEASUREMENT_SLOTS:
        if mime not in {"image/jpeg", "image/png"}:
            raise WorkflowInputError("实测图只支持 JPG 或 PNG")
        from auto_listing.services.image_processing_service import fit_image_to_limit

        content, suffix, _ = fit_image_to_limit(content)
        if suffix:
            mime = "image/jpeg"
    return content, mime


def _decode_in_memory(image: UploadedInputImage, index: int) -> tuple[bytes, str]:
    """在临时文件中借用既有严格校验，避免重复实现格式判定。"""
    from tempfile import TemporaryDirectory

    with TemporaryDirectory(prefix="auto-listing-upload-") as workspace:
        probe = Path(workspace) / f"{index:04d}"
        probe.write_bytes(image.content)
        return _read_validated_image(probe, label="上传")


def _validate_video(video: UploadedInputVideo) -> tuple[bytes, str, str]:
    """按扩展名、空内容和大小限制校验一个上传视频。"""
    suffix = Path(video.filename).suffix.lower()
    media_type = _VIDEO_SUFFIXES.get(suffix)
    if media_type is None:
        raise WorkflowInputError(f"视频文件格式不受支持：{video.filename}")
    if not video.content:
        raise WorkflowInputError(f"视频文件为空：{video.filename}")
    if len(video.content) > _VIDEO_MAX_BYTES:
        raise WorkflowInputError(f"视频文件超过 50 MiB：{video.filename}")
    return video.content, suffix, media_type
