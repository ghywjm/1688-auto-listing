"""验证 SQLite 新任务仓储的持久化、乐观锁和状态事件原子性。"""

from datetime import UTC, datetime, timedelta
from pathlib import Path
import sqlite3

import pytest

from auto_listing.domain.errors import (
    InvalidJobIdError,
    RevisionConflictError,
    TaskDeletionNotAllowedError,
    TaskNotFoundError,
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
    assert loaded.auto_publish is True
    assert SQLiteTaskRepository(database).schema_version == 3


def test_sqlite_task_repository_persists_bound_shop(tmp_path: Path) -> None:
    """新任务绑定的店铺必须跨进程保留，不得回退到全局店铺。"""
    database = tmp_path / "tasks.sqlite3"

    created = SQLiteTaskRepository(database).create(
        "TASK-SHOP-A",
        shop_id="shop-a",
    )

    assert created.shop_id == "shop-a"
    assert SQLiteTaskRepository(database).load("TASK-SHOP-A").shop_id == "shop-a"


def test_sqlite_task_repository_rejects_bound_shop_change(tmp_path: Path) -> None:
    """任务创建后任何 CAS 保存都不得更换店铺。"""
    repository = SQLiteTaskRepository(tmp_path / "tasks.sqlite3")
    created = repository.create("TASK-SHOP-LOCKED", shop_id="shop-a")

    with pytest.raises(RevisionConflictError, match="店铺不可修改"):
        repository.save(
            created.model_copy(update={"shop_id": "shop-b"}),
            expected_revision=created.revision,
        )

    assert repository.load("TASK-SHOP-LOCKED").shop_id == "shop-a"


def test_sqlite_task_repository_persists_manual_publish_policy(tmp_path: Path) -> None:
    """显式关闭自动发布的新任务必须跨进程保留策略。"""
    database = tmp_path / "tasks.sqlite3"
    repository = SQLiteTaskRepository(database)

    repository.create("TASK-MANUAL", auto_publish=False)

    loaded = SQLiteTaskRepository(database).load("TASK-MANUAL")
    assert loaded.auto_publish is False
    assert loaded.automation_failure_count == 0
    assert loaded.automation_halted is False


def test_sqlite_task_repository_migrates_v1_tasks_to_manual_publish(tmp_path: Path) -> None:
    """schema v1 历史任务升级后不得被意外自动发布。"""
    database = tmp_path / "tasks.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """
            CREATE TABLE listing_tasks (
                task_id TEXT PRIMARY KEY,
                state TEXT NOT NULL,
                revision INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                retention_until TEXT,
                active_payload_sha256 TEXT,
                published_item_id TEXT,
                last_error TEXT,
                album_name TEXT
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE task_state_events (
                event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id TEXT NOT NULL,
                from_state TEXT,
                to_state TEXT NOT NULL,
                revision INTEGER NOT NULL,
                occurred_at TEXT NOT NULL
            )
            """
        )
        now = datetime(2026, 8, 22, tzinfo=UTC).isoformat()
        connection.execute(
            """
            INSERT INTO listing_tasks (
                task_id, state, revision, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?)
            """,
            ("OLD-TASK", TaskState.READY_FOR_PUBLISH.value, 0, now, now),
        )
        connection.execute("PRAGMA user_version = 1")

    repository = SQLiteTaskRepository(database)

    assert repository.schema_version == 3
    assert repository.load("OLD-TASK").auto_publish is False
    assert repository.load("OLD-TASK").shop_id is None


def test_sqlite_task_repository_migrates_v2_tasks_without_guessing_shop(
    tmp_path: Path,
) -> None:
    """schema v2 历史任务升级后 shop_id 必须为空，禁止猜测默认店铺。"""
    database = tmp_path / "tasks.sqlite3"
    repository = SQLiteTaskRepository(database)
    repository.create("OLD-V2")
    with sqlite3.connect(database) as connection:
        connection.execute("PRAGMA user_version = 2")
        connection.execute("ALTER TABLE listing_tasks DROP COLUMN shop_id")

    migrated = SQLiteTaskRepository(database)

    assert migrated.schema_version == 3
    assert migrated.load("OLD-V2").shop_id is None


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


def test_state_transition_resets_persisted_automation_failures(tmp_path: Path) -> None:
    """成功进入下一阶段时必须清除上一阶段的失败和暂停标记。"""
    repository = SQLiteTaskRepository(tmp_path / "tasks.sqlite3")
    created = repository.create("TASK-1")
    failed = repository.save(
        created.model_copy(
            update={
                "automation_failure_count": 3,
                "automation_halted": True,
                "last_error": "上一阶段失败",
            }
        ),
        expected_revision=created.revision,
    )

    advanced = repository.save(
        failed.model_copy(update={"state": TaskState.CONTEXT_READY}),
        expected_revision=failed.revision,
    )

    assert advanced.automation_failure_count == 0
    assert advanced.automation_halted is False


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


def test_sqlite_task_repository_lists_filtered_tasks_and_total(tmp_path: Path) -> None:
    """任务分页查询应组合任务 ID 与状态筛选，并返回筛选后的总数。"""
    now = datetime(2026, 8, 15, tzinfo=UTC)
    repository = SQLiteTaskRepository(tmp_path / "tasks.sqlite3", clock=lambda: now)
    repository.create("TASK-A")
    task_b = repository.create("TASK-B")
    repository.create("OTHER")
    repository.save(
        task_b.model_copy(update={"state": TaskState.CONTEXT_READY}),
        expected_revision=task_b.revision,
    )

    tasks, total = repository.list_tasks(
        task_id_query="task",
        state=TaskState.CONTEXT_READY,
        limit=20,
        offset=0,
    )

    assert total == 1
    assert [task.task_id for task in tasks] == ["TASK-B"]


def test_sqlite_task_repository_paginates_with_stable_newest_first_order(
    tmp_path: Path,
) -> None:
    """更新时间相同时应以任务 ID 稳定排序，分页不得重复或遗漏。"""
    current = datetime(2026, 8, 15, tzinfo=UTC)

    def clock() -> datetime:
        """返回测试控制的当前时间。"""
        return current

    repository = SQLiteTaskRepository(tmp_path / "tasks.sqlite3", clock=clock)
    repository.create("TASK-B")
    repository.create("TASK-A")
    current += timedelta(minutes=1)
    repository.create("TASK-C")

    first, total = repository.list_tasks(limit=2, offset=0)
    second, _ = repository.list_tasks(limit=2, offset=2)

    assert total == 3
    assert [task.task_id for task in first] == ["TASK-C", "TASK-A"]
    assert [task.task_id for task in second] == ["TASK-B"]


@pytest.mark.parametrize(
    "state",
    [
        TaskState.CREATED,
        TaskState.WORKFLOW_FAILED,
        TaskState.DRAFT_READY,
        TaskState.READY_FOR_PUBLISH,
        TaskState.PUBLISH_REJECTED,
    ],
)
def test_sqlite_task_repository_manually_deletes_only_quiescent_unpublished_states(
    tmp_path: Path,
    state: TaskState,
) -> None:
    """手动删除必须原子删除允许状态的任务及其审计事件。"""
    repository = SQLiteTaskRepository(tmp_path / "tasks.sqlite3")
    task = repository.create("TASK-DELETE")
    with repository._connect() as connection:
        connection.execute(
            "UPDATE listing_tasks SET state = ? WHERE task_id = ?",
            (state.value, task.task_id),
        )
        connection.commit()

    deleted = repository.delete_manual(task.task_id, expected_revision=task.revision)

    assert deleted.state is state
    with pytest.raises(TaskNotFoundError):
        repository.load(task.task_id)
    with repository._connect() as connection:
        event_count = connection.execute(
            "SELECT COUNT(*) FROM task_state_events WHERE task_id = ?",
            (task.task_id,),
        ).fetchone()[0]
    assert event_count == 0


@pytest.mark.parametrize(
    "state",
    [
        TaskState.CONTEXT_READY,
        TaskState.WORKFLOWS_RUNNING,
        TaskState.RESULTS_READY,
        TaskState.ASSET_PREPARING,
        TaskState.PUBLISHING,
        TaskState.PUBLISH_UNKNOWN,
        TaskState.PUBLISHED,
    ],
)
def test_sqlite_task_repository_rejects_manual_delete_for_protected_states(
    tmp_path: Path,
    state: TaskState,
) -> None:
    """运行中、发布未知和已发布状态必须在仓储层阻断删除。"""
    repository = SQLiteTaskRepository(tmp_path / "tasks.sqlite3")
    task = repository.create("TASK-PROTECTED")
    with repository._connect() as connection:
        connection.execute(
            "UPDATE listing_tasks SET state = ? WHERE task_id = ?",
            (state.value, task.task_id),
        )
        connection.commit()

    with pytest.raises(TaskDeletionNotAllowedError, match=state.value):
        repository.delete_manual(task.task_id, expected_revision=task.revision)

    assert repository.load(task.task_id).state is state


def test_sqlite_task_repository_rejects_stale_manual_delete_revision(tmp_path: Path) -> None:
    """确认删除后任务若已变化，旧 revision 不得删除新事实。"""
    repository = SQLiteTaskRepository(tmp_path / "tasks.sqlite3")
    task = repository.create("TASK-CHANGED")
    with repository._connect() as connection:
        connection.execute(
            "UPDATE listing_tasks SET revision = 1 WHERE task_id = ?",
            (task.task_id,),
        )
        connection.commit()

    with pytest.raises(RevisionConflictError, match="期望 0，实际 1"):
        repository.delete_manual(task.task_id, expected_revision=task.revision)

    assert repository.load(task.task_id).revision == 1
