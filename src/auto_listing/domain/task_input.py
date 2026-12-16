"""定义绑定任务参数与本地素材的不可变输入快照。"""

from __future__ import annotations

import hashlib
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from auto_listing.domain.agent_session import ListingExecutionInput


MEASUREMENT_SLOTS = ("measure_weight", "measure_dimensions")
INPUT_IMAGE_SLOTS = ("sku", "detail_image", "main", *MEASUREMENT_SLOTS)
InputSlot = Literal[
    "sku", "detail_image", "main", "measure_weight", "measure_dimensions",
    "main_video", "intro_video",
]


class TaskInputFile(BaseModel):
    """记录一个输入文件的安全位置和内容摘要。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    slot: str  # 历史不可变快照保留原始角色；不作为新增上传的允许列表。
    relative_path: str = Field(min_length=1)
    original_name: str = Field(min_length=1)
    media_type: str = Field(min_length=1)
    size_bytes: int = Field(gt=0)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class TaskInputSnapshot(BaseModel):
    """保存一次任务创建后不可覆盖的规范化输入。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    version: Literal[1] = 1
    task_id: str = Field(pattern=r"^[A-Za-z0-9_-]+$")
    album_name: str | None = None
    workflow_parameters: dict[str, object]
    files: list[TaskInputFile]
    snapshot_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class TaskInputSnapshotV2(BaseModel):
    """绑定 Agent 执行输入与全部本地素材的不可变快照。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    version: Literal[2] = 2
    task_id: str = Field(pattern=r"^[A-Za-z0-9_-]+$")
    album_name: str | None = None
    execution_input: ListingExecutionInput
    files: list[TaskInputFile]
    snapshot_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")

    def canonical_json(self) -> str:
        """返回用于摘要计算的规范 JSON，不包含摘要字段本身。"""
        return _canonical_json(
            {
                "version": self.version,
                "task_id": self.task_id,
                "album_name": self.album_name,
                "execution_input": self.execution_input.model_dump(mode="json"),
                "files": [item.model_dump(mode="json") for item in self.files],
            }
        )


def build_task_input_snapshot(
    *,
    task_id: str,
    album_name: str | None = None,
    workflow_parameters: dict[str, object],
    files: list[TaskInputFile],
) -> TaskInputSnapshot:
    """按稳定字段和顺序计算与输入内容绑定的 SHA-256。"""
    ordered_files = sorted(
        files,
        key=lambda item: (item.slot, item.relative_path, item.sha256),
    )
    canonical = {
        "version": 1,
        "task_id": task_id,
        "album_name": album_name,
        "workflow_parameters": workflow_parameters,
        "files": [item.model_dump(mode="json") for item in ordered_files],
    }
    encoded = _canonical_json(canonical).encode("utf-8")
    return TaskInputSnapshot(
        version=1,
        task_id=task_id,
        album_name=album_name,
        workflow_parameters=workflow_parameters,
        files=ordered_files,
        snapshot_sha256=hashlib.sha256(encoded).hexdigest(),
    )


def build_task_input_snapshot_v2(
    *,
    task_id: str,
    execution_input: ListingExecutionInput,
    files: list[TaskInputFile],
    album_name: str | None = None,
) -> TaskInputSnapshotV2:
    """按稳定文件顺序构建 Agent 任务输入快照。"""
    ordered_files = sorted(
        files,
        key=lambda item: (item.slot, item.relative_path, item.sha256),
    )
    snapshot = TaskInputSnapshotV2(
        task_id=task_id,
        album_name=album_name,
        execution_input=execution_input,
        files=ordered_files,
        snapshot_sha256="0" * 64,
    )
    return snapshot.model_copy(
        update={
            "snapshot_sha256": hashlib.sha256(
                snapshot.canonical_json().encode("utf-8")
            ).hexdigest()
        }
    )


def _canonical_json(value: object) -> str:
    """以 UTF-8 友好的稳定规则序列化结构化输入。"""
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
