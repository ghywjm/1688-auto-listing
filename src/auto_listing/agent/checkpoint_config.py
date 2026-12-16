"""LangGraph 检查点与业务数据使用同一个数据库后端。"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from auto_listing.services.node_event_recorder import node_event_config
from auto_listing.storage.database import Database, Postgres


class CheckpointConfig:
    """管理可跨进程恢复的 LangGraph 检查点。"""

    def __init__(self, db_path: Database = "data/checkpoints/agent_checkpoints.sqlite3"):
        """初始化当前对象所需的依赖和状态。"""
        self.db_path = db_path if isinstance(db_path, Postgres) else Path(db_path)
        if isinstance(self.db_path, Path):
            self.db_path.parent.mkdir(parents=True, exist_ok=True)

    @asynccontextmanager
    async def open_checkpoint_saver(self) -> AsyncIterator[AsyncSqliteSaver | AsyncPostgresSaver]:
        """使用受限的应用连接创建检查点，调用结束时关闭连接。"""
        if isinstance(self.db_path, Postgres):
            async with AsyncPostgresSaver.from_conn_string(self.db_path.connection_dsn) as saver:
                yield saver
            return
        async with AsyncSqliteSaver.from_conn_string(str(self.db_path)) as saver:
            await saver.conn.execute("PRAGMA journal_mode=WAL")
            await saver.conn.execute("PRAGMA busy_timeout=30000")
            await saver.conn.commit()
            await saver.setup()
            yield saver

    def get_thread_id(self, session_id: str) -> str:
        """为一次上架父图生成稳定的 LangGraph thread_id。"""
        return f"session_{session_id}"

    def get_checkpoint_config(self, session_id: str) -> dict[str, Any]:
        """生成 invoke/astream 使用的 LangGraph 配置。"""
        return {
            "configurable": {
                "thread_id": self.get_thread_id(session_id),
            }
        }


@asynccontextmanager
async def create_checkpointed_graph(
    graph_builder: Any,
    session_id: str,
    *,
    checkpoint_config: CheckpointConfig,
    **compile_kwargs: Any,
) -> AsyncIterator[tuple[Any, dict[str, Any]]]:
    """编译带检查点的 Graph，并保持连接覆盖整个调用周期。"""
    manager = checkpoint_config
    async with manager.open_checkpoint_saver() as checkpointer:
        compiled_graph = graph_builder.compile(
            checkpointer=checkpointer,
            **compile_kwargs,
        )
        config = manager.get_checkpoint_config(session_id)
        config.update(node_event_config())
        yield compiled_graph, config
