"""验证 SQLite 新任务仓储的持久化、乐观锁和状态事件原子性。"""

from pathlib import Path

import pytest

from auto_listing.domain.errors import (
    InvalidJobIdError,
    RevisionConflictError,
)
from auto_listing.domain.task import TaskState, transition_task_state
from auto_listing.storage.sqlite_task_repository import SQLiteTaskRepository


def test_sqlite_task_repository_persists_task_across_instances(tmp_path: Path) -> None:
    """任务写入后应可由新的仓储实例读取，支持进程重启恢复。"""
    database = tmp_path / "state/tasks.sqlite3"
    created = SQLiteTaskRepository(database).create("TASK-1")

    loaded = SQLiteTaskRepository(database).load("TASK-1")

    assert loaded == created
    assert loaded.state is TaskState.CREATED
    assert SQLiteTaskRepository(database).schema_version == 1


def test_sqlite_task_repository_uses_revision_compare_and_swap(tmp_path: Path) -> None:
    """两个并发读者只能有一个以相同 revision 成功保存。"""
    repository = SQLiteTaskRepository(tmp_path / "tasks.sqlite3")
    first = repository.create("TASK-1")
    stale = repository.load("TASK-1")
    advanced = first.model_copy(
        update={
            "state": transition_task_state(first.state, TaskState.CONTEXT_READY),
        }
    )

    saved = repository.save(advanced, expected_revision=first.revision)

    assert saved.revision == 1
    with pytest.raises(RevisionConflictError, match="期望 0，实际 1"):
        repository.save(stale, expected_revision=stale.revision)


def test_sqlite_task_repository_records_state_event_in_same_save(tmp_path: Path) -> None:
    """状态变更与事件必须同事务提交，并共享保存后的 revision。"""
    repository = SQLiteTaskRepository(tmp_path / "tasks.sqlite3")
    task = repository.create("TASK-1")
    advanced = task.model_copy(
        update={
            "state": transition_task_state(task.state, TaskState.CONTEXT_READY),
        }
    )

    saved = repository.save(advanced, expected_revision=task.revision)
    events = repository.list_state_events("TASK-1")

    assert [(event.from_state, event.to_state, event.revision) for event in events] == [
        (None, TaskState.CREATED, 0),
        (TaskState.CREATED, TaskState.CONTEXT_READY, saved.revision),
    ]


def test_sqlite_task_repository_rejects_unsafe_task_id(tmp_path: Path) -> None:
    """数据库主键同样必须阻断路径片段和不稳定外部标识。"""
    repository = SQLiteTaskRepository(tmp_path / "tasks.sqlite3")

    with pytest.raises(InvalidJobIdError):
        repository.create("../escape")
