"""通过任务目录原子保存内部商品草稿并实施 revision 乐观锁。"""

from __future__ import annotations

import os
import tempfile
import threading
from datetime import UTC, datetime
from pathlib import Path

from auto_listing.domain.draft import ProductDraft
from auto_listing.domain.errors import (
    DraftAlreadyExistsError,
    DraftNotFoundError,
    InvalidJobIdError,
    RevisionConflictError,
)
from auto_listing.storage.job_store import SAFE_JOB_ID_PATTERN


class DraftStore:
    """在每个任务的 draft.json 中安全保存可编辑内部商品草稿。"""

    def __init__(self, root: Path) -> None:
        """初始化输出根目录和进程内任务锁集合。"""
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self._locks: dict[str, threading.RLock] = {}
        self._locks_guard = threading.Lock()

    def create(self, draft: ProductDraft) -> ProductDraft:
        """首次创建 draft.json，文件已存在时拒绝覆盖人工修改。"""
        self._validate_job_id(draft.job_id)
        with self._lock_for(draft.job_id):
            path = self._draft_file(draft.job_id)
            if path.exists():
                raise DraftAlreadyExistsError(f"任务 {draft.job_id} 的草稿已经存在")
            if draft.revision != 0:
                raise RevisionConflictError("新草稿 revision 必须从 0 开始")
            self._write_draft(draft)
            return draft

    def load(self, job_id: str) -> ProductDraft:
        """读取并验证指定任务的内部商品草稿。"""
        self._validate_job_id(job_id)
        with self._lock_for(job_id):
            path = self._draft_file(job_id)
            if not path.is_file():
                raise DraftNotFoundError(f"任务 {job_id} 尚未初始化商品草稿")
            return ProductDraft.model_validate_json(path.read_text(encoding="utf-8"))

    def save(self, draft: ProductDraft, expected_revision: int) -> ProductDraft:
        """仅在 revision 匹配时保存草稿，并由存储层递增版本。"""
        self._validate_job_id(draft.job_id)
        with self._lock_for(draft.job_id):
            current = self.load(draft.job_id)
            if current.revision != expected_revision:
                raise RevisionConflictError(
                    "草稿 revision 已变化："
                    f"期望 {expected_revision}，实际 {current.revision}"
                )
            updated = draft.model_copy(
                update={
                    "revision": current.revision + 1,
                    "created_at": current.created_at,
                    "updated_at": datetime.now(UTC),
                }
            )
            self._write_draft(updated)
            return updated

    def _validate_job_id(self, job_id: str) -> None:
        """校验任务标识只包含安全字符，阻止路径逃逸。"""
        if not SAFE_JOB_ID_PATTERN.fullmatch(job_id):
            raise InvalidJobIdError(
                "任务标识只能包含英文字母、数字、短横线和下划线"
            )

    def _draft_file(self, job_id: str) -> Path:
        """返回任务目录中固定的内部草稿文件路径。"""
        return self.root / job_id / "draft.json"

    def _lock_for(self, job_id: str) -> threading.RLock:
        """取得任务专属可重入锁并保证锁对象初始化安全。"""
        with self._locks_guard:
            return self._locks.setdefault(job_id, threading.RLock())

    def _write_draft(self, draft: ProductDraft) -> None:
        """写入同目录临时文件并原子替换 draft.json。"""
        target = self._draft_file(draft.job_id)
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=target.parent,
                prefix="draft-",
                suffix=".tmp",
                delete=False,
            ) as temporary_file:
                temporary_path = Path(temporary_file.name)
                temporary_file.write(draft.model_dump_json(indent=2))
                temporary_file.flush()
                os.fsync(temporary_file.fileno())
            os.replace(temporary_path, target)
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)
