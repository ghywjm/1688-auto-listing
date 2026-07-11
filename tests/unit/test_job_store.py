"""验证任务目录持久化、原子更新和并发版本保护。"""

from pathlib import Path

import pytest

from auto_listing.domain.errors import InvalidJobIdError, RevisionConflictError
from auto_listing.storage.job_store import JobStore


def test_create_and_load_job(tmp_path: Path) -> None:
    """验证任务创建后可以从独立目录完整读取。"""
    store = JobStore(tmp_path)
    created = store.create("JOB-001")

    loaded = store.load("JOB-001")

    assert loaded == created
    assert (tmp_path / "JOB-001" / "job.json").is_file()


def test_save_rejects_stale_revision(tmp_path: Path) -> None:
    """验证旧页面不能覆盖已经更新的任务记录。"""
    store = JobStore(tmp_path)
    original = store.create("JOB-001")
    first_copy = store.load("JOB-001")
    second_copy = store.load("JOB-001")
    saved = store.save(first_copy, expected_revision=original.revision)

    assert saved.revision == 1
    with pytest.raises(RevisionConflictError, match="revision"):
        store.save(second_copy, expected_revision=original.revision)


def test_job_store_rejects_path_traversal_id(tmp_path: Path) -> None:
    """验证任务标识不能利用路径片段逃逸输出目录。"""
    store = JobStore(tmp_path)

    with pytest.raises(InvalidJobIdError):
        store.create("../escape")


def test_save_uses_replace_without_leaving_temp_files(tmp_path: Path) -> None:
    """验证原子保存完成后不会残留任务临时文件。"""
    store = JobStore(tmp_path)
    record = store.create("JOB-001")

    store.save(record, expected_revision=record.revision)

    job_directory = tmp_path / "JOB-001"
    assert list(job_directory.glob("*.tmp")) == []
    assert JobStore(tmp_path).load("JOB-001").revision == 1
