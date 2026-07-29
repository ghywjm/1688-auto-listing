"""使用 SQLite 事务持久化新流水线任务、revision 和状态事件。"""

from __future__ import annotations

import re
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from auto_listing.domain.errors import (
    InvalidJobIdError,
    RevisionConflictError,
    TaskAlreadyExistsError,
    TaskNotFoundError,
)
from auto_listing.domain.task import (
    ListingTask,
    TaskState,
    TaskStateEvent,
    create_listing_task,
    transition_task_state,
)

SAFE_TASK_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")
SCHEMA_VERSION = 1


class SQLiteTaskRepository:
    """以短连接事务提供可跨进程恢复的任务状态仓储。"""

    def __init__(self, database_path: Path) -> None:
        """初始化数据库目录、WAL 模式和第一版表结构。"""
        self.database_path = Path(database_path).resolve()
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    @property
    def schema_version(self) -> int:
        """返回当前 SQLite user_version，供迁移与健康检查使用。"""
        with closing(self._connect()) as connection:
            row = connection.execute("PRAGMA user_version").fetchone()
        return int(row[0])

    def create(self, task_id: str) -> ListingTask:
        """创建任务并在同一事务写入 CREATED 初始事件。"""
        self._validate_task_id(task_id)
        task = create_listing_task(task_id)
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """
                INSERT INTO listing_tasks (
                    task_id, state, revision, created_at, updated_at,
                    retention_until, active_payload_sha256, published_item_id, last_error
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                self._task_values(task),
            )
            self._insert_event(
                connection,
                task_id=task.task_id,
                from_state=None,
                to_state=task.state,
                revision=task.revision,
                occurred_at=task.created_at,
            )
            connection.commit()
            return task
        except sqlite3.IntegrityError as exc:
            connection.rollback()
            raise TaskAlreadyExistsError(f"任务 {task_id} 已经存在") from exc
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def load(self, task_id: str) -> ListingTask:
        """读取并验证指定任务当前状态。"""
        self._validate_task_id(task_id)
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT * FROM listing_tasks WHERE task_id = ?",
                (task_id,),
            ).fetchone()
        if row is None:
            raise TaskNotFoundError(f"任务 {task_id} 不存在")
        return self._task_from_row(row)

    def save(self, task: ListingTask, expected_revision: int) -> ListingTask:
        """以 BEGIN IMMEDIATE 和 revision 条件更新原子保存任务与状态事件。"""
        self._validate_task_id(task.task_id)
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT * FROM listing_tasks WHERE task_id = ?",
                (task.task_id,),
            ).fetchone()
            if row is None:
                raise TaskNotFoundError(f"任务 {task.task_id} 不存在")
            current = self._task_from_row(row)
            if current.revision != expected_revision:
                raise RevisionConflictError(
                    f"任务 revision 已变化：期望 {expected_revision}，实际 {current.revision}"
                )
            if task.state is not current.state:
                transition_task_state(current.state, task.state)
            updated = task.model_copy(
                update={
                    "revision": current.revision + 1,
                    "created_at": current.created_at,
                    "updated_at": datetime.now(UTC),
                }
            )
            cursor = connection.execute(
                """
                UPDATE listing_tasks
                SET state = ?, revision = ?, created_at = ?, updated_at = ?,
                    retention_until = ?, active_payload_sha256 = ?,
                    published_item_id = ?, last_error = ?
                WHERE task_id = ? AND revision = ?
                """,
                (
                    updated.state.value,
                    updated.revision,
                    updated.created_at.isoformat(),
                    updated.updated_at.isoformat(),
                    updated.retention_until.isoformat() if updated.retention_until else None,
                    updated.active_payload_sha256,
                    updated.published_item_id,
                    updated.last_error,
                    updated.task_id,
                    expected_revision,
                ),
            )
            if cursor.rowcount != 1:
                raise RevisionConflictError("任务 revision 在保存期间发生变化")
            if updated.state is not current.state:
                self._insert_event(
                    connection,
                    task_id=updated.task_id,
                    from_state=current.state,
                    to_state=updated.state,
                    revision=updated.revision,
                    occurred_at=updated.updated_at,
                )
            connection.commit()
            return updated
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def list_state_events(self, task_id: str) -> list[TaskStateEvent]:
        """按数据库提交顺序读取任务状态事件。"""
        self._validate_task_id(task_id)
        self.load(task_id)
        with closing(self._connect()) as connection:
            rows = connection.execute(
                """
                SELECT event_id, task_id, from_state, to_state, revision, occurred_at
                FROM task_state_events
                WHERE task_id = ?
                ORDER BY event_id
                """,
                (task_id,),
            ).fetchall()
        return [
            TaskStateEvent(
                event_id=int(row["event_id"]),
                task_id=str(row["task_id"]),
                from_state=TaskState(str(row["from_state"])) if row["from_state"] else None,
                to_state=TaskState(str(row["to_state"])),
                revision=int(row["revision"]),
                occurred_at=datetime.fromisoformat(str(row["occurred_at"])),
            )
            for row in rows
        ]

    def _initialize(self) -> None:
        """幂等创建 schema v1，并启用外键和 WAL。"""
        with closing(self._connect()) as connection:
            with connection:
                connection.execute("PRAGMA journal_mode = WAL")
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS listing_tasks (
                        task_id TEXT PRIMARY KEY,
                        state TEXT NOT NULL,
                        revision INTEGER NOT NULL CHECK (revision >= 0),
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        retention_until TEXT,
                        active_payload_sha256 TEXT,
                        published_item_id TEXT,
                        last_error TEXT
                    )
                    """
                )
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS task_state_events (
                        event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                        task_id TEXT NOT NULL,
                        from_state TEXT,
                        to_state TEXT NOT NULL,
                        revision INTEGER NOT NULL CHECK (revision >= 0),
                        occurred_at TEXT NOT NULL,
                        FOREIGN KEY (task_id) REFERENCES listing_tasks(task_id) ON DELETE CASCADE
                    )
                    """
                )
                connection.execute(
                    "CREATE INDEX IF NOT EXISTS idx_task_state_events_task "
                    "ON task_state_events(task_id, event_id)"
                )
                connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    def _connect(self) -> sqlite3.Connection:
        """创建启用外键、超时和字典行访问的短连接。"""
        connection = sqlite3.connect(self.database_path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 10000")
        return connection

    @staticmethod
    def _task_values(task: ListingTask) -> tuple[object, ...]:
        """把任务模型转换为首次 INSERT 的稳定列顺序。"""
        return (
            task.task_id,
            task.state.value,
            task.revision,
            task.created_at.isoformat(),
            task.updated_at.isoformat(),
            task.retention_until.isoformat() if task.retention_until else None,
            task.active_payload_sha256,
            task.published_item_id,
            task.last_error,
        )

    @staticmethod
    def _task_from_row(row: sqlite3.Row) -> ListingTask:
        """把 SQLite 行严格转换回任务聚合。"""
        return ListingTask(
            task_id=str(row["task_id"]),
            state=TaskState(str(row["state"])),
            revision=int(row["revision"]),
            created_at=datetime.fromisoformat(str(row["created_at"])),
            updated_at=datetime.fromisoformat(str(row["updated_at"])),
            retention_until=(
                datetime.fromisoformat(str(row["retention_until"]))
                if row["retention_until"]
                else None
            ),
            active_payload_sha256=row["active_payload_sha256"],
            published_item_id=row["published_item_id"],
            last_error=row["last_error"],
        )

    @staticmethod
    def _insert_event(
        connection: sqlite3.Connection,
        *,
        task_id: str,
        from_state: TaskState | None,
        to_state: TaskState,
        revision: int,
        occurred_at: datetime,
    ) -> None:
        """在调用方事务中追加状态事件。"""
        connection.execute(
            """
            INSERT INTO task_state_events (
                task_id, from_state, to_state, revision, occurred_at
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (
                task_id,
                from_state.value if from_state else None,
                to_state.value,
                revision,
                occurred_at.isoformat(),
            ),
        )

    @staticmethod
    def _validate_task_id(task_id: str) -> None:
        """拒绝可能造成日志、路径或跨系统主键歧义的任务标识。"""
        if not SAFE_TASK_ID_PATTERN.fullmatch(task_id):
            raise InvalidJobIdError("任务标识只能包含英文字母、数字、短横线和下划线")
