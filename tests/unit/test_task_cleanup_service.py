"""验证过期任务清理的预演、执行和发布保护。"""

from datetime import UTC, datetime, timedelta
from pathlib import Path
import sqlite3
from contextlib import closing

import pytest

from auto_listing.domain.errors import TaskNotFoundError
from auto_listing.domain.retention import TaskRetentionPolicy
from auto_listing.domain.task import TaskState
from auto_listing.services.task_cleanup_service import TaskCleanupService
from auto_listing.storage.artifact_store import ArtifactStore
from auto_listing.storage.sqlite_task_repository import SQLiteTaskRepository


def _expired_repository(tmp_path: Path) -> tuple[SQLiteTaskRepository, datetime]:
    """创建一个包含已过期活跃任务的测试仓储。"""
    now = datetime(2026, 7, 29, tzinfo=UTC)
    repository = SQLiteTaskRepository(
        tmp_path / ".state/tasks.sqlite3",
        retention_policy=TaskRetentionPolicy(active_ttl=timedelta(days=1)),
        clock=lambda: now - timedelta(days=2),
    )
    repository.create("TASK-OLD")
    return repository, now


def test_cleanup_dry_run_keeps_metadata_and_artifacts(tmp_path: Path) -> None:
    """默认预演只报告候选，不产生删除。"""
    repository, now = _expired_repository(tmp_path)
    artifacts = ArtifactStore(tmp_path)
    artifacts.write_json("TASK-OLD", "draft.json", {"ok": True})
    service = TaskCleanupService(repository, artifacts)

    report = service.run(now=now, dry_run=True)

    assert report.candidate_task_ids == ["TASK-OLD"]
    assert report.deleted_task_ids == []
    assert repository.load("TASK-OLD").state is TaskState.CREATED
    assert artifacts.exists("TASK-OLD", "draft.json")


def test_cleanup_deletes_expired_metadata_events_and_artifacts(tmp_path: Path) -> None:
    """确认执行后同时删除任务、级联状态事件、输出和输入目录。"""
    repository, now = _expired_repository(tmp_path)
    artifacts = ArtifactStore(tmp_path / "output")
    inputs = ArtifactStore(tmp_path / "inputs")
    artifacts.write_json("TASK-OLD", "draft.json", {"ok": True})
    inputs.write_json("TASK-OLD", "images/manifest.json", {"ok": True})
    service = TaskCleanupService(repository, artifacts, inputs)

    report = service.run(now=now, dry_run=False)

    assert report.deleted_task_ids == ["TASK-OLD"]
    assert (tmp_path / "output/TASK-OLD").exists() is False
    assert (tmp_path / "inputs/TASK-OLD").exists() is False
    with pytest.raises(TaskNotFoundError):
        repository.load("TASK-OLD")
    with closing(sqlite3.connect(repository.database_path)) as connection:
        event_count = connection.execute(
            "SELECT COUNT(*) FROM task_state_events WHERE task_id = ?",
            ("TASK-OLD",),
        ).fetchone()[0]
    assert event_count == 0


def test_manual_delete_removes_input_and_output_directories(tmp_path: Path) -> None:
    """人工删除必须同步清理任务输入和输出，不能留下孤儿目录。"""
    repository = SQLiteTaskRepository(tmp_path / ".state/tasks.sqlite3")
    task = repository.create("TASK-DELETE")
    outputs = ArtifactStore(tmp_path / "output")
    inputs = ArtifactStore(tmp_path / "inputs")
    outputs.write_json(task.task_id, "draft.json", {"ok": True})
    inputs.write_bytes(task.task_id, "main/main.jpg", b"image")

    deleted = TaskCleanupService(repository, outputs, inputs).delete_manual(
        task.task_id,
        expected_revision=task.revision,
    )

    assert deleted.task_id == task.task_id
    assert (tmp_path / "output" / task.task_id).exists() is False
    assert (tmp_path / "inputs" / task.task_id).exists() is False
    with pytest.raises(TaskNotFoundError):
        repository.load(task.task_id)


def test_cleanup_never_deletes_publish_unknown_even_with_manual_deadline(tmp_path: Path) -> None:
    """仓储层必须二次防御，禁止删除发布结果未知的任务。"""
    now = datetime(2026, 7, 29, tzinfo=UTC)
    repository = SQLiteTaskRepository(tmp_path / "tasks.sqlite3")
    task = repository.create("TASK-UNKNOWN")
    connection = sqlite3.connect(repository.database_path)
    try:
        connection.execute(
            "UPDATE listing_tasks SET state = ?, retention_until = ? WHERE task_id = ?",
            (
                TaskState.PUBLISH_UNKNOWN.value,
                (now - timedelta(days=1)).isoformat(),
                task.task_id,
            ),
        )
        connection.commit()
    finally:
        connection.close()

    report = TaskCleanupService(repository, ArtifactStore(tmp_path / "artifacts")).run(
        now=now,
        dry_run=False,
    )

    assert report.candidate_task_ids == []
    assert repository.load(task.task_id).state is TaskState.PUBLISH_UNKNOWN
