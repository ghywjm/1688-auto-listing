"""在选定的数据库内按事务保存任务、版本和状态事件。"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from auto_listing.domain.errors import (
    RevisionConflictError,
    TaskAlreadyExistsError,
    TaskDeletionNotAllowedError,
    TaskNotFoundError,
)
from auto_listing.domain.identifiers import validate_task_id
from auto_listing.domain.retention import TaskRetentionPolicy
from auto_listing.domain.task import (
    ListingTask,
    TaskState,
    TaskStateEvent,
    create_listing_task,
    manual_task_delete_block_reason,
    transition_task_state,
)
from auto_listing.storage.database import (
    Database,
    Postgres,
    connect_repository,
    is_integrity_error,
    is_postgres,
    is_unique_violation,
)

SCHEMA_VERSION = 3
PROTECTED_CLEANUP_STATES = (TaskState.PUBLISHING, TaskState.PUBLISH_UNKNOWN)


class SQLiteTaskRepository:
    """以短连接事务提供可跨进程恢复的任务状态仓储。"""

    def __init__(
        self,
        database_path: Database,
        *,
        retention_policy: TaskRetentionPolicy | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        """初始化数据库目录、WAL 模式和第一版表结构。"""
        self.database = database_path if is_postgres(database_path) else Path(database_path).resolve()
        self.database_path = self.database
        self.retention_policy = retention_policy or TaskRetentionPolicy()
        self.clock = clock or (lambda: datetime.now(UTC))
        if not is_postgres(self.database):
            Path(self.database_path).parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    @property
    def schema_version(self) -> int:
        """返回当前 SQLite user_version，供迁移与健康检查使用。"""
        with closing(self._connect()) as connection:
            if is_postgres(self.database):
                row = connection.execute(
                    "SELECT version FROM listing_schema_version ORDER BY version DESC LIMIT 1"
                ).fetchone()
                return int(row["version"]) if row is not None else 0
            row = connection.execute("PRAGMA user_version").fetchone()
        return int(row[0])

    def create(
        self,
        task_id: str,
        *,
        auto_publish: bool = True,
        shop_id: str = "jumiao",
    ) -> ListingTask:
        """创建任务并在同一事务写入 CREATED 初始事件。"""
        self._validate_task_id(task_id)
        task = create_listing_task(
            task_id,
            self._utc_datetime(self.clock()),
            auto_publish=auto_publish,
            shop_id=shop_id,
        )
        task = self.retention_policy.apply(task, now=task.created_at)
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """
                INSERT INTO listing_tasks (
                    task_id, state, revision, created_at, updated_at,
                    retention_until, active_payload_sha256, published_item_id, last_error, album_name,
                    auto_publish, automation_failure_count, automation_halted, shop_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
        except Exception as exc:
            connection.rollback()
            if is_integrity_error(exc):
                if is_unique_violation(exc):
                    raise TaskAlreadyExistsError(f"任务 {task_id} 已经存在") from exc
                raise ValueError(f"店铺 {task.shop_id} 不存在") from exc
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
            if current.shop_id != task.shop_id:
                raise ValueError("不能变更任务所属店铺")
            if current.revision != expected_revision:
                raise RevisionConflictError(
                    f"任务 revision 已变化：期望 {expected_revision}，实际 {current.revision}"
                )
            state_changed = task.state is not current.state
            if state_changed:
                transition_task_state(current.state, task.state)
            saved_at = self._utc_datetime(self.clock())
            update_values: dict[str, object] = {
                    "revision": current.revision + 1,
                    "created_at": current.created_at,
                    "updated_at": saved_at,
            }
            if state_changed:
                update_values.update(
                    {
                        "automation_failure_count": 0,
                        "automation_halted": False,
                    }
                )
            updated = task.model_copy(update=update_values)
            updated = self.retention_policy.apply(updated, now=saved_at)
            cursor = connection.execute(
                """
                UPDATE listing_tasks
                SET state = ?, revision = ?, created_at = ?, updated_at = ?,
                    retention_until = ?, active_payload_sha256 = ?,
                    published_item_id = ?, last_error = ?, album_name = ?,
                    auto_publish = ?, automation_failure_count = ?, automation_halted = ?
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
                    updated.album_name,
                    updated.auto_publish,
                    updated.automation_failure_count,
                    updated.automation_halted,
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
                occurred_at=row["occurred_at"],
            )
            for row in rows
        ]

    def list_tasks(
        self,
        *,
        shop_id: str | None = None,
        task_id_query: str | None = None,
        state: TaskState | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[ListingTask], int]:
        """按筛选条件分页读取任务，更新时间相同则按任务 ID 稳定排序。"""
        if not 1 <= limit <= 100:
            raise ValueError("任务分页大小必须在 1 到 100 之间")
        if offset < 0:
            raise ValueError("任务分页偏移量不能小于零")
        clauses: list[str] = []
        parameters: list[object] = []
        if shop_id is not None:
            clauses.append("shop_id = ?")
            parameters.append(shop_id)
        normalized_query = (task_id_query or "").strip()
        if normalized_query:
            escaped = normalized_query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            operator = "ILIKE" if is_postgres(self.database) else "LIKE"
            clauses.append(f"task_id {operator} ? ESCAPE '\\'")
            parameters.append(f"%{escaped}%")
        if state is not None:
            clauses.append("state = ?")
            parameters.append(state.value)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with closing(self._connect()) as connection:
            total_row = connection.execute(
                f"SELECT COUNT(*) AS total FROM listing_tasks {where_sql}",  # noqa: S608
                parameters,
            ).fetchone()
            rows = connection.execute(
                f"""
                SELECT * FROM listing_tasks
                {where_sql}
                ORDER BY updated_at DESC, task_id ASC
                LIMIT ? OFFSET ?
                """,  # noqa: S608
                [*parameters, limit, offset],
            ).fetchall()
        total = int(total_row["total"])
        return [self._task_from_row(row) for row in rows], total

    def list_expired(
        self, now: datetime, *, limit: int = 100, shop_id: str | None = None
    ) -> list[ListingTask]:
        """按最早截止时间读取可清理任务，并排除发布保护状态。"""
        if not 1 <= limit <= 1000:
            raise ValueError("清理批次大小必须在 1 到 1000 之间")
        cutoff = self._utc_text(now)
        owner = " AND shop_id = ?" if shop_id is not None else ""
        with closing(self._connect()) as connection:
            rows = connection.execute(
                f"""
                SELECT *
                FROM listing_tasks
                WHERE retention_until IS NOT NULL
                  AND retention_until <= ?
                  AND state NOT IN (?, ?){owner}
                ORDER BY retention_until, task_id
                LIMIT ?
                """,
                (
                    cutoff,
                    PROTECTED_CLEANUP_STATES[0].value,
                    PROTECTED_CLEANUP_STATES[1].value,
                    *((shop_id,) if shop_id is not None else ()),
                    limit,
                ),
            ).fetchall()
        return [self._task_from_row(row) for row in rows]

    def delete_expired(self, task_id: str, now: datetime, *, shop_id: str | None = None) -> bool:
        """原子删除仍满足期限且非发布保护状态的任务。"""
        self._validate_task_id(task_id)
        cutoff = self._utc_text(now)
        owner = " AND shop_id = ?" if shop_id is not None else ""
        with closing(self._connect()) as connection:
            with connection:
                cursor = connection.execute(
                    f"""
                    DELETE FROM listing_tasks
                    WHERE task_id = ?
                      AND retention_until IS NOT NULL
                      AND retention_until <= ?
                      AND state NOT IN (?, ?){owner}
                    """,
                    (
                        task_id,
                        cutoff,
                        PROTECTED_CLEANUP_STATES[0].value,
                        PROTECTED_CLEANUP_STATES[1].value,
                        *((shop_id,) if shop_id is not None else ()),
                    ),
                )
        return cursor.rowcount == 1

    def delete_manual(self, task_id: str, *, expected_revision: int) -> ListingTask:
        """按 revision 和允许状态原子删除任务，事件由外键级联清理。"""
        self._validate_task_id(task_id)
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT * FROM listing_tasks WHERE task_id = ?",
                (task_id,),
            ).fetchone()
            if row is None:
                raise TaskNotFoundError(f"任务 {task_id} 不存在")
            current = self._task_from_row(row)
            if current.revision != expected_revision:
                raise RevisionConflictError(
                    f"任务 revision 已变化：期望 {expected_revision}，实际 {current.revision}"
                )
            block_reason = manual_task_delete_block_reason(current.state)
            if block_reason is not None:
                raise TaskDeletionNotAllowedError(f"{block_reason}（{current.state.value}）")
            cursor = connection.execute(
                "DELETE FROM listing_tasks WHERE task_id = ? AND revision = ? AND state = ?",
                (task_id, expected_revision, current.state.value),
            )
            if cursor.rowcount != 1:
                raise RevisionConflictError("任务在删除期间发生变化")
            connection.commit()
            return current
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _initialize(self) -> None:
        """幂等创建并升级 schema v2，并启用外键和 WAL。"""
        if is_postgres(self.database):
            return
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
                        last_error TEXT,
                        album_name TEXT,
                        auto_publish INTEGER NOT NULL DEFAULT 0 CHECK (auto_publish IN (0, 1)),
                        automation_failure_count INTEGER NOT NULL DEFAULT 0
                            CHECK (automation_failure_count >= 0),
                    automation_halted INTEGER NOT NULL DEFAULT 0
                            CHECK (automation_halted IN (0, 1)),
                    shop_id TEXT NOT NULL DEFAULT 'jumiao'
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
                connection.execute(
                    "CREATE INDEX IF NOT EXISTS idx_listing_tasks_retention "
                    "ON listing_tasks(retention_until, state)"
                )
                columns = {
                    str(row[1])
                    for row in connection.execute("PRAGMA table_info(listing_tasks)").fetchall()
                }
                if "auto_publish" not in columns:
                    connection.execute(
                        "ALTER TABLE listing_tasks ADD COLUMN "
                        "auto_publish INTEGER NOT NULL DEFAULT 0 "
                        "CHECK (auto_publish IN (0, 1))"
                    )
                if "automation_failure_count" not in columns:
                    connection.execute(
                        "ALTER TABLE listing_tasks ADD COLUMN "
                        "automation_failure_count INTEGER NOT NULL DEFAULT 0 "
                        "CHECK (automation_failure_count >= 0)"
                    )
                if "automation_halted" not in columns:
                    connection.execute(
                        "ALTER TABLE listing_tasks ADD COLUMN "
                        "automation_halted INTEGER NOT NULL DEFAULT 0 "
                        "CHECK (automation_halted IN (0, 1))"
                    )
                if "shop_id" not in columns:
                    connection.execute(
                        "ALTER TABLE listing_tasks ADD COLUMN shop_id TEXT NOT NULL DEFAULT 'jumiao'"
                    )
                connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    def _connect(self):
        """创建启用外键、超时和字典行访问的短连接。"""
        connection = connect_repository(self.database)
        if isinstance(self.database, Postgres):
            return connection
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
            task.album_name,
            task.auto_publish,
            task.automation_failure_count,
            task.automation_halted,
            task.shop_id,
        )

    @staticmethod
    def _task_from_row(row: sqlite3.Row) -> ListingTask:
        """把 SQLite 行严格转换回任务聚合。"""
        return ListingTask(
            task_id=str(row["task_id"]),
            shop_id=str(row["shop_id"]),
            state=TaskState(str(row["state"])),
            revision=int(row["revision"]),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            retention_until=row["retention_until"],
            active_payload_sha256=row["active_payload_sha256"],
            published_item_id=row["published_item_id"],
            last_error=row["last_error"],
            album_name=row["album_name"] if "album_name" in row.keys() else None,
            auto_publish=bool(row["auto_publish"]) if "auto_publish" in row.keys() else False,
            automation_failure_count=(
                int(row["automation_failure_count"])
                if "automation_failure_count" in row.keys()
                else 0
            ),
            automation_halted=(
                bool(row["automation_halted"])
                if "automation_halted" in row.keys()
                else False
            ),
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
        validate_task_id(task_id)

    @staticmethod
    def _utc_text(value: datetime) -> str:
        """将带时区时间归一化为可安全字典序比较的 UTC 文本。"""
        return SQLiteTaskRepository._utc_datetime(value).isoformat()

    @staticmethod
    def _utc_datetime(value: datetime) -> datetime:
        """校验并把任务时间归一化为 UTC。"""
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("任务时间必须包含时区")
        return value.astimezone(UTC)
