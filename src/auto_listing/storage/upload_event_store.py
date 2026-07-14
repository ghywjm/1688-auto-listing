"""以 JSONL 方式记录每张图片的相册上传审计事件。"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from auto_listing.storage.job_store import SAFE_JOB_ID_PATTERN


class UploadEventStore:
    """将不含凭证的相册上传事件追加到对应任务目录。"""

    def __init__(self, root: Path) -> None:
        """保存任务输出根目录，并确保其存在。"""
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def append(self, job_id: str, *, event: str, role: str, index: int, **details: object) -> None:
        """追加一条上传生命周期事件，拒绝不安全任务标识。"""
        if not SAFE_JOB_ID_PATTERN.fullmatch(job_id):
            raise ValueError("任务标识不合法")
        value = {
            "at": datetime.now(UTC).isoformat(),
            "event": event,
            "role": role,
            "index": index,
            **details,
        }
        path = self.root / job_id / "upload_events.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(value, ensure_ascii=False) + "\n")
