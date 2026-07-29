"""通过每任务独立目录原子保存和读取商品任务。"""

from __future__ import annotations

import os
import re
import tempfile
import threading
from datetime import UTC, datetime
from pathlib import Path

from auto_listing.domain.errors import (
    InvalidJobIdError,
    JobAlreadyExistsError,
    JobNotFoundError,
    RevisionConflictError,
)
from auto_listing.domain.models import JobRecord, create_job_record


SAFE_JOB_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")


class JobStore:
    """通过每任务独立目录原子保存和读取商品任务。"""

    def __init__(self, root: Path) -> None:
        """初始化任务根目录和进程内的任务锁集合。"""
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self._locks: dict[str, threading.RLock] = {}
        self._locks_guard = threading.Lock()

    def create(self, job_id: str) -> JobRecord:
        """创建新的任务目录和初始任务记录。"""
        self._validate_job_id(job_id)
        with self._lock_for(job_id):
            job_directory = self._job_directory(job_id)
            if job_directory.exists():
                raise JobAlreadyExistsError(f"任务 {job_id} 已经存在")
            job_directory.mkdir(parents=False)
            record = create_job_record(job_id)
            self._write_record(record)
            return record

    def restore_missing_record(self, job_id: str) -> JobRecord:
        """为保留产物但缺少 job.json 的既有目录安全重建初始任务记录。"""
        self._validate_job_id(job_id)
        with self._lock_for(job_id):
            job_directory = self._job_directory(job_id)
            job_file = self._job_file(job_id)
            if job_file.is_file():
                raise JobAlreadyExistsError(f"任务 {job_id} 已经存在")
            if not job_directory.is_dir():
                raise JobNotFoundError(f"任务 {job_id} 不存在")
            record = create_job_record(job_id)
            self._write_record(record)
            return record

    def load(self, job_id: str) -> JobRecord:
        """读取并验证指定任务记录。"""
        self._validate_job_id(job_id)
        with self._lock_for(job_id):
            job_file = self._job_file(job_id)
            if not job_file.is_file():
                raise JobNotFoundError(f"任务 {job_id} 不存在")
            return JobRecord.model_validate_json(job_file.read_text(encoding="utf-8"))

    def save(self, record: JobRecord, expected_revision: int) -> JobRecord:
        """在 revision 匹配时原子保存任务并返回新版本。"""
        self._validate_job_id(record.job_id)
        with self._lock_for(record.job_id):
            current = self.load(record.job_id)
            if current.revision != expected_revision:
                raise RevisionConflictError(
                    "任务 revision 已变化："
                    f"期望 {expected_revision}，实际 {current.revision}"
                )

            # revision 只由存储层递增，避免页面或业务模块自行覆盖并发版本。
            updated = record.model_copy(
                update={
                    "revision": current.revision + 1,
                    "updated_at": datetime.now(UTC),
                }
            )
            self._write_record(updated)
            return updated

    def _validate_job_id(self, job_id: str) -> None:
        """校验任务标识只包含安全字符，阻止路径穿越。"""
        if not SAFE_JOB_ID_PATTERN.fullmatch(job_id):
            raise InvalidJobIdError("任务标识只能包含英文字母、数字、短横线和下划线")

    def _job_directory(self, job_id: str) -> Path:
        """返回指定任务对应的绝对目录。"""
        return self.root / job_id

    def _job_file(self, job_id: str) -> Path:
        """返回指定任务的状态 JSON 文件路径。"""
        return self._job_directory(job_id) / "job.json"

    def _lock_for(self, job_id: str) -> threading.RLock:
        """返回任务专属的可重入锁并安全初始化锁对象。"""
        with self._locks_guard:
            return self._locks.setdefault(job_id, threading.RLock())

    def _write_record(self, record: JobRecord) -> None:
        """将任务先写入同目录临时文件，再原子替换正式文件。"""
        job_directory = self._job_directory(record.job_id)
        job_directory.mkdir(parents=True, exist_ok=True)
        temporary_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=job_directory,
                prefix="job-",
                suffix=".tmp",
                delete=False,
            ) as temporary_file:
                temporary_path = Path(temporary_file.name)
                temporary_file.write(record.model_dump_json(indent=2))
                temporary_file.flush()
                os.fsync(temporary_file.fileno())

            # os.replace 在同一文件系统内原子替换，避免中断留下半截 JSON。
            os.replace(temporary_path, self._job_file(record.job_id))
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)
