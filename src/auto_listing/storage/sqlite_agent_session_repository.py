"""Agent Session 数据库 Schema 和 Repository。

会话数据可保存在独立的 SQLite 文件或 PostgreSQL 的上架专用 schema。
"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from pydantic_core import to_jsonable_python
from auto_listing.storage.database import Database, connect_repository, is_postgres
from auto_listing.domain.assistant import (
    AssistantAction,
    AssistantActionStatus,
    AssistantIntent,
)
from auto_listing.domain.agent_session import (
    AgentEvent,
    AgentMessage,
    AgentSession,
    PendingInteraction,
    TaskCommitIntent,
)
from auto_listing.domain.agent_run import AgentRun, AgentRunStatus
from auto_listing.domain.errors import InvalidStateTransitionError


# Database Schema SQL
AGENT_SESSION_SCHEMA = """
-- Agent Sessions 表
CREATE TABLE IF NOT EXISTS agent_sessions (
    session_id TEXT PRIMARY KEY,
    shop_id TEXT NOT NULL DEFAULT 'jumiao',
    status TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 0,
    goal_json TEXT,  -- JSON serialized ListingGoal
    product_context_json TEXT,  -- JSON serialized ProductContext
    active_task_id TEXT,
    last_error TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    metadata_json TEXT  -- JSON serialized metadata
);

CREATE INDEX IF NOT EXISTS idx_agent_sessions_status ON agent_sessions(status);
CREATE INDEX IF NOT EXISTS idx_agent_sessions_active_task ON agent_sessions(active_task_id);
CREATE INDEX IF NOT EXISTS idx_agent_sessions_updated_at ON agent_sessions(updated_at);

-- Agent Messages 表
CREATE TABLE IF NOT EXISTS agent_messages (
    message_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at TEXT NOT NULL,
    metadata_json TEXT,
    FOREIGN KEY (session_id) REFERENCES agent_sessions(session_id)
);

CREATE INDEX IF NOT EXISTS idx_agent_messages_session ON agent_messages(session_id, created_at);

-- Agent Interactions 表
CREATE TABLE IF NOT EXISTS agent_interactions (
    interaction_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    type TEXT NOT NULL,
    status TEXT NOT NULL,
    reason_code TEXT NOT NULL,
    message TEXT NOT NULL,
    options_json TEXT,  -- JSON serialized options
    answer_json TEXT,  -- JSON serialized answer
    created_at TEXT NOT NULL,
    resolved_at TEXT,
    FOREIGN KEY (session_id) REFERENCES agent_sessions(session_id)
);

CREATE INDEX IF NOT EXISTS idx_agent_interactions_session ON agent_interactions(session_id, created_at);
CREATE INDEX IF NOT EXISTS idx_agent_interactions_status ON agent_interactions(status);

-- Agent Session Tasks 关联表
CREATE TABLE IF NOT EXISTS agent_session_tasks (
    session_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (session_id, task_id),
    FOREIGN KEY (session_id) REFERENCES agent_sessions(session_id)
);

CREATE INDEX IF NOT EXISTS idx_agent_session_tasks_session ON agent_session_tasks(session_id);
CREATE INDEX IF NOT EXISTS idx_agent_session_tasks_task ON agent_session_tasks(task_id);

-- Task Commit Intents 表
CREATE TABLE IF NOT EXISTS agent_task_commit_intents (
    intent_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    execution_input_sha256 TEXT NOT NULL,
    execution_input_json TEXT,
    album_name TEXT,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    completed_at TEXT,
    last_error TEXT,
    FOREIGN KEY (session_id) REFERENCES agent_sessions(session_id)
);

CREATE INDEX IF NOT EXISTS idx_commit_intents_session ON agent_task_commit_intents(session_id);
CREATE INDEX IF NOT EXISTS idx_commit_intents_status ON agent_task_commit_intents(status);

CREATE TABLE IF NOT EXISTS agent_events (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES agent_sessions(session_id)
);

CREATE INDEX IF NOT EXISTS idx_agent_events_session
ON agent_events(session_id, event_id);

CREATE TABLE IF NOT EXISTS agent_runs (
    run_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    status TEXT NOT NULL,
    input_json TEXT NOT NULL,
    result_json TEXT,
    started_at TEXT NOT NULL,
    completed_at TEXT,
    error TEXT,
    FOREIGN KEY (session_id) REFERENCES agent_sessions(session_id)
);

CREATE INDEX IF NOT EXISTS idx_agent_runs_status ON agent_runs(status);
CREATE INDEX IF NOT EXISTS idx_agent_runs_session ON agent_runs(session_id, started_at);

CREATE TABLE IF NOT EXISTS agent_assistant_actions (
    action_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    task_id TEXT,
    intent TEXT NOT NULL,
    capability TEXT,
    arguments_json TEXT NOT NULL,
    session_revision INTEGER NOT NULL,
    task_revision INTEGER,
    idempotency_key TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    resolved_at TEXT,
    result_json TEXT,
    FOREIGN KEY (session_id) REFERENCES agent_sessions(session_id)
);

CREATE INDEX IF NOT EXISTS idx_agent_assistant_actions_session
ON agent_assistant_actions(session_id, created_at, action_id);

CREATE INDEX IF NOT EXISTS idx_agent_assistant_actions_status
ON agent_assistant_actions(status, expires_at);
"""


class SQLiteAgentSessionRepository:
    """持久化会话、提交意图和运行事件，兼容原有 SQLite 调用方。"""

    def __init__(self, db_path: Database) -> None:
        """初始化 Repository 并创建表结构。"""
        self.database = db_path if is_postgres(db_path) else Path(db_path).resolve()
        self.db_path = None if is_postgres(self.database) else self.database
        if not is_postgres(self.database):
            self._ensure_schema()

    def _connect(self):
        """打开当前后端的短连接事务。"""
        return connect_repository(self.database)

    def _ensure_schema(self) -> None:
        """确保数据库 Schema 存在。"""
        assert self.db_path is not None
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.db_path) as conn:
            conn.executescript(AGENT_SESSION_SCHEMA)
            if "shop_id" not in {
                row[1] for row in conn.execute("PRAGMA table_info(agent_sessions)")
            }:
                conn.execute(
                    "ALTER TABLE agent_sessions ADD COLUMN shop_id TEXT NOT NULL DEFAULT 'jumiao'"
                )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_agent_sessions_shop_updated "
                "ON agent_sessions(shop_id, updated_at)"
            )
            columns = {
                str(row[1])
                for row in conn.execute("PRAGMA table_info(agent_task_commit_intents)").fetchall()
            }
            if "execution_input_json" not in columns:
                conn.execute(
                    "ALTER TABLE agent_task_commit_intents ADD COLUMN execution_input_json TEXT"
                )
            if "album_name" not in columns:
                conn.execute("ALTER TABLE agent_task_commit_intents ADD COLUMN album_name TEXT")
            conn.commit()

    def save(self, session: AgentSession) -> None:
        """保存 Session，使用 CAS 防止并发冲突。

        如果 Session 已存在且 revision 不匹配，抛出 InvalidStateTransitionError。
        """
        with self._connect() as conn:
            # 检查是否存在
            cursor = conn.execute(
                "SELECT revision, shop_id FROM agent_sessions WHERE session_id = ?",
                (session.session_id,),
            )
            row = cursor.fetchone()

            if row is not None:
                if row["shop_id"] != session.shop_id:
                    raise InvalidStateTransitionError(f"会话 {session.session_id} 不能变更所属店铺")
                # 存在：检查 revision
                existing_revision = row["revision"]
                if existing_revision != session.revision:
                    raise InvalidStateTransitionError(
                        f"Session {session.session_id} revision mismatch: "
                        f"expected {session.revision}, got {existing_revision}"
                    )
                # CAS 成功，更新并增加 revision
                new_revision = session.revision + 1
                cursor = conn.execute(
                    """
                    UPDATE agent_sessions
                    SET status = ?,
                        revision = ?,
                        goal_json = ?,
                        product_context_json = ?,
                        active_task_id = ?,
                        last_error = ?,
                        updated_at = ?,
                        metadata_json = ?
                    WHERE session_id = ? AND revision = ?
                    """,
                    (
                        session.status.value,
                        new_revision,
                        json.dumps(session.goal.model_dump(mode="json")) if session.goal else None,
                        json.dumps(session.product_context.model_dump(mode="json")),
                        session.active_task_id,
                        session.last_error,
                        datetime.now(UTC).isoformat(),
                        json.dumps(session.metadata),
                        session.session_id,
                        session.revision,
                    ),
                )
                if cursor.rowcount != 1:
                    raise InvalidStateTransitionError(
                        f"Session {session.session_id} revision changed while saving"
                    )
            else:
                # 不存在：插入
                conn.execute(
                    """
                    INSERT INTO agent_sessions (
                        session_id, shop_id, status, revision, goal_json, product_context_json,
                        active_task_id, last_error, created_at, updated_at, metadata_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        session.session_id,
                        session.shop_id,
                        session.status.value,
                        session.revision,
                        json.dumps(session.goal.model_dump(mode="json")) if session.goal else None,
                        json.dumps(session.product_context.model_dump(mode="json")),
                        session.active_task_id,
                        session.last_error,
                        session.created_at.isoformat(),
                        session.updated_at.isoformat(),
                        json.dumps(session.metadata),
                    ),
                )
            conn.commit()

    def load(self, session_id: str) -> AgentSession:
        """加载 Session，不存在时抛出 KeyError。"""
        with self._connect() as conn:
            cursor = conn.execute(
                """
                SELECT * FROM agent_sessions
                WHERE session_id = ?
                """,
                (session_id,),
            )
            row = cursor.fetchone()

        if row is None:
            raise KeyError(f"AgentSession {session_id} not found")

        return self._row_to_session(row)

    def exists(self, session_id: str) -> bool:
        """检查 Session 是否存在。"""
        with self._connect() as conn:
            cursor = conn.execute(
                "SELECT 1 FROM agent_sessions WHERE session_id = ?",
                (session_id,),
            )
            return cursor.fetchone() is not None

    def list_sessions(
        self, limit: int = 100, *, shop_id: str | None = None, active_only: bool = False
    ) -> list[AgentSession]:
        """按店铺和活跃状态筛选，最近更新的会话优先。"""
        conditions = []
        parameters: list[object] = []
        if shop_id is not None:
            conditions.append("shop_id = ?")
            parameters.append(shop_id)
        if active_only:
            conditions.append(
                "status IN ('ACTIVE', 'WAITING_FOR_USER', 'WAITING_EXTERNAL', 'EXECUTING', 'REVIEW_REQUIRED')"
            )
        where = " WHERE " + " AND ".join(conditions) if conditions else ""
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM agent_sessions{where} ORDER BY updated_at DESC, session_id DESC LIMIT ?",
                (*parameters, limit),
            ).fetchall()
        return [self._row_to_session(row) for row in rows]

    def list_active_sessions(
        self, limit: int = 100, *, shop_id: str | None = None
    ) -> list[AgentSession]:
        """列出活跃会话，保留原有默认查询范围。"""
        return self.list_sessions(limit, shop_id=shop_id, active_only=True)

    def find_session_by_task_id(
        self, task_id: str, *, shop_id: str | None = None
    ) -> AgentSession | None:
        """按关联任务读取最近 Session，包含已完成、失败和停止的历史记录。"""
        owner = " AND shop_id = ?" if shop_id is not None else ""
        with self._connect() as conn:
            row = conn.execute(
                f"""
                SELECT * FROM agent_sessions
                WHERE active_task_id = ?{owner}
                ORDER BY updated_at DESC, session_id DESC
                LIMIT 1
                """,
                (task_id, shop_id) if shop_id is not None else (task_id,),
            ).fetchone()
        return self._row_to_session(row) if row is not None else None

    def list_unstarted_source_sessions(
        self, source: str, *, shop_id: str | None = None
    ) -> list[AgentSession]:
        """读取已保存输入、尚未产生 Run 的来源 Session。"""
        owner = " AND sessions.shop_id = ?" if shop_id is not None else ""
        with self._connect() as conn:
            source_expression = (
                "sessions.metadata_json ->> 'source'"
                if is_postgres(self.database)
                else "json_extract(sessions.metadata_json, '$.source')"
            )
            rows = conn.execute(
                f"""
                SELECT sessions.* FROM agent_sessions AS sessions
                WHERE {source_expression} = ?{owner}
                  AND NOT EXISTS (
                    SELECT 1 FROM agent_runs WHERE session_id = sessions.session_id
                  )
                ORDER BY sessions.created_at, sessions.session_id
                """,
                (source, shop_id) if shop_id is not None else (source,),
            ).fetchall()
        return [self._row_to_session(row) for row in rows]

    def _row_to_session(self, row: sqlite3.Row) -> AgentSession:
        """将数据库行转换为 AgentSession 对象。"""
        from auto_listing.domain.agent_session import (
            AgentSessionStatus,
            ListingGoal,
            ProductContext,
        )

        goal_data = json.loads(row["goal_json"]) if row["goal_json"] else None
        context_data = json.loads(row["product_context_json"])
        metadata_data = json.loads(row["metadata_json"]) if row["metadata_json"] else {}

        return AgentSession(
            session_id=row["session_id"],
            shop_id=row["shop_id"],
            status=AgentSessionStatus(row["status"]),
            revision=row["revision"],
            goal=ListingGoal(**goal_data) if goal_data else None,
            product_context=ProductContext(**context_data),
            active_task_id=row["active_task_id"],
            last_error=row["last_error"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            metadata=metadata_data,
        )

    def save_message(self, message: AgentMessage) -> None:
        """保存消息到数据库。"""
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO agent_messages (
                    message_id, session_id, role, content, created_at, metadata_json
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    message.message_id,
                    message.session_id,
                    message.role,
                    message.content,
                    message.created_at.isoformat(),
                    json.dumps(message.metadata),
                ),
            )
            conn.commit()

    def list_messages(self, session_id: str, limit: int = 100) -> list[AgentMessage]:
        """列出 Session 的消息（按时间升序）。"""
        with self._connect() as conn:
            cursor = conn.execute(
                """
                SELECT message_id, session_id, role, content, created_at, metadata_json
                FROM agent_messages
                WHERE session_id = ?
                ORDER BY created_at ASC, message_id ASC
                LIMIT ?
                """,
                (session_id, limit),
            )
            rows = cursor.fetchall()

        return [
            AgentMessage(
                message_id=row["message_id"],
                session_id=row["session_id"],
                role=row["role"],
                content=row["content"],
                created_at=row["created_at"],
                metadata=json.loads(row["metadata_json"]) if row["metadata_json"] else {},
            )
            for row in rows
        ]

    def save_interaction(self, interaction: PendingInteraction) -> None:
        """保存 Interaction。"""
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO agent_interactions (
                    interaction_id, session_id, type, status, reason_code, message,
                    options_json, answer_json, created_at, resolved_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(interaction_id) DO UPDATE SET
                    session_id=excluded.session_id, type=excluded.type,
                    status=excluded.status, reason_code=excluded.reason_code,
                    message=excluded.message, options_json=excluded.options_json,
                    answer_json=excluded.answer_json, created_at=excluded.created_at,
                    resolved_at=excluded.resolved_at
                """,
                (
                    interaction.interaction_id,
                    interaction.session_id,
                    interaction.type.value,
                    interaction.status.value,
                    interaction.reason_code,
                    interaction.message,
                    json.dumps(interaction.options),
                    json.dumps(interaction.answer) if interaction.answer else None,
                    interaction.created_at.isoformat(),
                    interaction.resolved_at.isoformat() if interaction.resolved_at else None,
                ),
            )
            conn.commit()

    def get_pending_interactions(self, session_id: str) -> list[PendingInteraction]:
        """获取 Session 的待处理 Interactions。"""
        from auto_listing.domain.agent_session import (
            PendingInteractionStatus,
            PendingInteractionType,
        )

        with self._connect() as conn:
            cursor = conn.execute(
                """
                SELECT interaction_id, session_id, type, status, reason_code, message,
                       options_json, answer_json, created_at, resolved_at
                FROM agent_interactions
                WHERE session_id = ? AND status = 'PENDING'
                ORDER BY created_at ASC
                """,
                (session_id,),
            )
            rows = cursor.fetchall()

        return [
            PendingInteraction(
                interaction_id=row["interaction_id"],
                session_id=row["session_id"],
                type=PendingInteractionType(row["type"]),
                status=PendingInteractionStatus(row["status"]),
                reason_code=row["reason_code"],
                message=row["message"],
                options=json.loads(row["options_json"]) if row["options_json"] else [],
                answer=json.loads(row["answer_json"]) if row["answer_json"] else None,
                created_at=row["created_at"],
                resolved_at=row["resolved_at"],
            )
            for row in rows
        ]

    def save_commit_intent(self, intent: TaskCommitIntent) -> None:
        """保存 Task Commit Intent。"""
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO agent_task_commit_intents (
                    intent_id, session_id, task_id, execution_input_sha256,
                    execution_input_json, album_name, status, created_at,
                    completed_at, last_error
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(intent_id) DO NOTHING
                """,
                (
                    intent.intent_id,
                    intent.session_id,
                    intent.task_id,
                    intent.execution_input_sha256,
                    intent.execution_input_json,
                    intent.album_name,
                    intent.status,
                    intent.created_at.isoformat(),
                    intent.completed_at.isoformat() if intent.completed_at else None,
                    intent.last_error,
                ),
            )
            conn.commit()

    def load_commit_intent(self, intent_id: str) -> TaskCommitIntent | None:
        """按 ID 读取 Task Commit Intent。"""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_task_commit_intents WHERE intent_id = ?",
                (intent_id,),
            ).fetchone()
        return self._row_to_commit_intent(row) if row is not None else None

    def list_commit_intents(self, session_id: str) -> list[TaskCommitIntent]:
        """按创建顺序列出 Session 的提交意图。"""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM agent_task_commit_intents
                WHERE session_id = ?
                ORDER BY created_at, intent_id
                """,
                (session_id,),
            ).fetchall()
        return [self._row_to_commit_intent(row) for row in rows]

    def list_pending_commit_intents(self, *, shop_id: str | None = None) -> list[TaskCommitIntent]:
        """列出所有尚未完成、可在重启后续跑的提交意图。"""
        owner = " AND sessions.shop_id = ?" if shop_id is not None else ""
        with self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT intents.* FROM agent_task_commit_intents AS intents
                JOIN agent_sessions AS sessions ON sessions.session_id = intents.session_id
                WHERE intents.status = 'PENDING'{owner}
                ORDER BY intents.created_at, intents.intent_id
                """,
                (shop_id,) if shop_id is not None else (),
            ).fetchall()
        return [self._row_to_commit_intent(row) for row in rows]

    def update_commit_intent(self, intent: TaskCommitIntent) -> None:
        """更新提交意图，禁止通过更新改变其归属和输入。"""
        with self._connect() as conn:
            cursor = conn.execute(
                """
                UPDATE agent_task_commit_intents
                SET status = ?, completed_at = ?, last_error = ?
                WHERE intent_id = ? AND session_id = ? AND task_id = ?
                  AND execution_input_sha256 = ?
                """,
                (
                    intent.status,
                    intent.completed_at.isoformat() if intent.completed_at else None,
                    intent.last_error,
                    intent.intent_id,
                    intent.session_id,
                    intent.task_id,
                    intent.execution_input_sha256,
                ),
            )
            if cursor.rowcount != 1:
                raise KeyError(f"TaskCommitIntent {intent.intent_id} not found")
            conn.commit()

    def link_session_task(self, session_id: str, task_id: str) -> None:
        """关联 Session 和 Task。"""
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO agent_session_tasks (session_id, task_id, created_at)
                VALUES (?, ?, ?)
                ON CONFLICT(session_id, task_id) DO NOTHING
                """,
                (session_id, task_id, datetime.now(UTC).isoformat()),
            )
            conn.commit()

    def list_session_tasks(self, session_id: str) -> list[str]:
        """按关联时间稳定列出 Session 的 Task ID。"""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT task_id FROM agent_session_tasks
                WHERE session_id = ?
                ORDER BY created_at, task_id
                """,
                (session_id,),
            ).fetchall()
        return [str(row["task_id"]) for row in rows]

    def append_event(
        self,
        session_id: str,
        event_type: str,
        payload: dict[str, object] | None = None,
    ) -> AgentEvent:
        """以数据库自增序号追加一条可恢复事件。"""
        created_at = datetime.now(UTC)
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO agent_events (
                    session_id, event_type, payload_json, created_at
                ) VALUES (?, ?, ?, ?) RETURNING event_id
                """,
                (
                    session_id,
                    event_type,
                    json.dumps(payload or {}, ensure_ascii=False),
                    created_at.isoformat(),
                ),
            )
            event_id = int(cursor.fetchone()["event_id"])
            conn.commit()
        event_payload = json.loads(json.dumps(payload or {}, ensure_ascii=False))
        return AgentEvent(
            event_id=event_id,
            session_id=session_id,
            event_type=event_type,
            payload=event_payload,
            created_at=created_at,
        )

    def list_events(
        self, session_id: str, limit: int = 200, after_event_id: int = 0
    ) -> list[AgentEvent]:
        """按事件序号读取 Session 事件。"""
        if not 1 <= limit <= 1000:
            raise ValueError("事件读取数量必须在 1 到 1000 之间")
        if after_event_id < 0:
            raise ValueError("事件游标不能为负数")
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT event_id, session_id, event_type, payload_json, created_at
                FROM agent_events
                WHERE session_id = ? AND event_id > ?
                ORDER BY event_id
                LIMIT ?
                """,
                (session_id, after_event_id, limit),
            ).fetchall()
        return [
            AgentEvent(
                event_id=int(row["event_id"]),
                session_id=row["session_id"],
                event_type=row["event_type"],
                payload=json.loads(row["payload_json"]),
                created_at=row["created_at"],
            )
            for row in rows
        ]

    def save_agent_run(self, run: AgentRun) -> None:
        """持久化 run 的输入、状态与结果。"""
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO agent_runs (
                    run_id, session_id, status, input_json, result_json,
                    started_at, completed_at, error
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(run_id) DO UPDATE SET
                    status = excluded.status,
                    input_json = excluded.input_json,
                    result_json = excluded.result_json,
                    completed_at = excluded.completed_at,
                    error = excluded.error
                """,
                (
                    run.run_id,
                    run.session_id,
                    run.status.value,
                    json.dumps(run.input_data, ensure_ascii=False, default=str),
                    (
                        json.dumps(
                            to_jsonable_python(run.result),
                            ensure_ascii=False,
                        )
                        if run.result is not None
                        else None
                    ),
                    run.started_at.isoformat(),
                    run.completed_at.isoformat() if run.completed_at else None,
                    run.error,
                ),
            )
            conn.commit()

    def load_agent_run(self, run_id: str) -> AgentRun | None:
        """按 ID 读取一条 Agent run。"""
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM agent_runs WHERE run_id = ?", (run_id,)).fetchone()
        return self._row_to_agent_run(row) if row is not None else None

    def latest_agent_run(self, session_id: str) -> AgentRun | None:
        """读取一个 Session 最近一次 Agent run，包含已完成和等待用户的结果。"""
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM agent_runs
                WHERE session_id = ?
                ORDER BY started_at DESC, run_id DESC
                LIMIT 1
                """,
                (session_id,),
            ).fetchone()
        return self._row_to_agent_run(row) if row is not None else None

    def list_agent_runs(self, session_id: str) -> list[AgentRun]:
        """按时间倒序读取一个 Session 的全部 Agent run。"""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM agent_runs
                WHERE session_id = ?
                ORDER BY started_at DESC, run_id DESC
                """,
                (session_id,),
            ).fetchall()
        return [self._row_to_agent_run(row) for row in rows]

    def list_runnable_agent_runs(self, *, shop_id: str | None = None) -> list[AgentRun]:
        """读取进程中断后应续跑的 PENDING/RUNNING/外部等待 run。"""
        owner = " AND sessions.shop_id = ?" if shop_id is not None else ""
        with self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT runs.* FROM agent_runs AS runs
                JOIN agent_sessions AS sessions ON sessions.session_id = runs.session_id
                WHERE runs.status IN ('PENDING', 'RUNNING', 'WAITING_EXTERNAL'){owner}
                ORDER BY runs.started_at, runs.run_id
                """,
                (shop_id,) if shop_id is not None else (),
            ).fetchall()
        return [self._row_to_agent_run(row) for row in rows]

    def delete_agent_run(self, run_id: str) -> None:
        """删除 run 记录。"""
        with self._connect() as conn:
            conn.execute("DELETE FROM agent_runs WHERE run_id = ?", (run_id,))
            conn.commit()

    def save_assistant_action(self, action: AssistantAction) -> None:
        """按动作 ID 和幂等键幂等保存助手动作。"""
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO agent_assistant_actions (
                    action_id, session_id, task_id, intent, capability,
                    arguments_json, session_revision, task_revision,
                    idempotency_key, status, expires_at, created_at,
                    resolved_at, result_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT DO NOTHING
                """,
                (
                    action.action_id,
                    action.session_id,
                    action.task_id,
                    action.intent.value,
                    action.capability,
                    json.dumps(action.arguments, ensure_ascii=False),
                    action.session_revision,
                    action.task_revision,
                    action.idempotency_key,
                    action.status.value,
                    action.expires_at.isoformat(),
                    action.created_at.isoformat(),
                    action.resolved_at.isoformat() if action.resolved_at else None,
                    (
                        json.dumps(action.result, ensure_ascii=False)
                        if action.result is not None
                        else None
                    ),
                ),
            )
            conn.commit()

    def load_assistant_action(self, action_id: str) -> AssistantAction:
        """按 ID 读取助手动作。"""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_assistant_actions WHERE action_id = ?",
                (action_id,),
            ).fetchone()
        if row is None:
            raise KeyError(f"AssistantAction {action_id} not found")
        return self._row_to_assistant_action(row)

    def find_assistant_action_by_idempotency_key(
        self, idempotency_key: str
    ) -> AssistantAction | None:
        """按幂等键读取助手动作。"""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_assistant_actions WHERE idempotency_key = ?",
                (idempotency_key,),
            ).fetchone()
        return self._row_to_assistant_action(row) if row is not None else None

    def list_assistant_actions(self, session_id: str) -> list[AssistantAction]:
        """按创建顺序稳定列出 Session 的助手动作。"""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM agent_assistant_actions
                WHERE session_id = ?
                ORDER BY created_at, action_id
                """,
                (session_id,),
            ).fetchall()
        return [self._row_to_assistant_action(row) for row in rows]

    def claim_assistant_action(self, action_id: str) -> AssistantAction:
        """事务内把未过期 PENDING 动作原子转换为 EXECUTING。"""
        now = datetime.now(UTC)
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            lock_clause = " FOR UPDATE" if is_postgres(self.database) else ""
            row = conn.execute(
                "SELECT * FROM agent_assistant_actions WHERE action_id = ?" + lock_clause,
                (action_id,),
            ).fetchone()
            if row is None:
                raise KeyError(f"AssistantAction {action_id} not found")

            if row["status"] == AssistantActionStatus.PENDING.value:
                expires_at = self._row_to_assistant_action(row).expires_at
                if expires_at <= now:
                    conn.execute(
                        """
                        UPDATE agent_assistant_actions
                        SET status = ?, resolved_at = ?
                        WHERE action_id = ? AND status = ?
                        """,
                        (
                            AssistantActionStatus.EXPIRED.value,
                            now.isoformat(),
                            action_id,
                            AssistantActionStatus.PENDING.value,
                        ),
                    )
                else:
                    conn.execute(
                        """
                        UPDATE agent_assistant_actions
                        SET status = ?
                        WHERE action_id = ? AND status = ? AND expires_at > ?
                        """,
                        (
                            AssistantActionStatus.EXECUTING.value,
                            action_id,
                            AssistantActionStatus.PENDING.value,
                            now.isoformat(),
                        ),
                    )
            claimed = conn.execute(
                "SELECT * FROM agent_assistant_actions WHERE action_id = ?",
                (action_id,),
            ).fetchone()
            conn.commit()
        return self._row_to_assistant_action(claimed)

    def update_assistant_action(self, action: AssistantAction) -> None:
        """只更新动作状态、完成时间和执行结果。"""
        with self._connect() as conn:
            cursor = conn.execute(
                """
                UPDATE agent_assistant_actions
                SET status = ?, resolved_at = ?, result_json = ?
                WHERE action_id = ? AND session_id = ? AND idempotency_key = ?
                """,
                (
                    action.status.value,
                    action.resolved_at.isoformat() if action.resolved_at else None,
                    (
                        json.dumps(action.result, ensure_ascii=False)
                        if action.result is not None
                        else None
                    ),
                    action.action_id,
                    action.session_id,
                    action.idempotency_key,
                ),
            )
            if cursor.rowcount != 1:
                raise KeyError(f"AssistantAction {action.action_id} not found")
            conn.commit()

    @staticmethod
    def _row_to_agent_run(row: sqlite3.Row) -> AgentRun:
        """执行 _row_to_agent_run 对应的处理逻辑。"""
        return AgentRun(
            run_id=row["run_id"],
            session_id=row["session_id"],
            status=AgentRunStatus(row["status"]),
            input_data=json.loads(row["input_json"]),
            result=json.loads(row["result_json"]) if row["result_json"] else None,
            started_at=row["started_at"],
            completed_at=row["completed_at"],
            error=row["error"],
        )

    @staticmethod
    def _row_to_commit_intent(row: sqlite3.Row) -> TaskCommitIntent:
        """执行 _row_to_commit_intent 对应的处理逻辑。"""
        execution_input_json = row["execution_input_json"]
        if not execution_input_json:
            raise ValueError(f"提交意图 {row['intent_id']} 缺少执行输入")
        return TaskCommitIntent(
            intent_id=row["intent_id"],
            session_id=row["session_id"],
            task_id=row["task_id"],
            execution_input_sha256=row["execution_input_sha256"],
            execution_input_json=execution_input_json,
            album_name=row["album_name"],
            status=row["status"],
            created_at=row["created_at"],
            completed_at=row["completed_at"],
            last_error=row["last_error"],
        )

    @staticmethod
    def _row_to_assistant_action(row: sqlite3.Row) -> AssistantAction:
        """将数据库行转换为助手动作。"""
        return AssistantAction(
            action_id=row["action_id"],
            session_id=row["session_id"],
            task_id=row["task_id"],
            intent=AssistantIntent(row["intent"]),
            capability=row["capability"],
            arguments=json.loads(row["arguments_json"]),
            session_revision=int(row["session_revision"]),
            task_revision=(int(row["task_revision"]) if row["task_revision"] is not None else None),
            idempotency_key=row["idempotency_key"],
            status=AssistantActionStatus(row["status"]),
            expires_at=row["expires_at"],
            created_at=row["created_at"],
            resolved_at=row["resolved_at"],
            result=json.loads(row["result_json"]) if row["result_json"] else None,
        )
