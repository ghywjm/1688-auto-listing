"""定义绑定任务参数与本地素材的不可变输入快照。"""

from __future__ import annotations

import hashlib
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


InputSlot = Literal[
    "sku",
    "moban",
    "detail_image",
    "main",
    "main_video",
    "intro_video",
]


class TaskInputFile(BaseModel):
    """记录一个输入文件的安全位置和内容摘要。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    slot: InputSlot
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
    shop_id: str | None = None
    album_name: str | None = None
    workflow_parameters: dict[str, object]
    files: list[TaskInputFile]
    snapshot_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


def build_task_input_snapshot(
    *,
    task_id: str,
    shop_id: str | None = None,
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
        "shop_id": shop_id,
        "album_name": album_name,
        "workflow_parameters": workflow_parameters,
        "files": [item.model_dump(mode="json") for item in ordered_files],
    }
    encoded = json.dumps(
        canonical,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return TaskInputSnapshot(
        version=1,
        task_id=task_id,
        shop_id=shop_id,
        album_name=album_name,
        workflow_parameters=workflow_parameters,
        files=ordered_files,
        snapshot_sha256=hashlib.sha256(encoded).hexdigest(),
    )
