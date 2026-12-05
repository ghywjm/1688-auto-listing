"""LangGraph SQLite checkpoint 配置和工厂。"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from auto_listing.services.node_event_recorder import node_event_config


class CheckpointConfig:
    """管理可跨进程恢复的 LangGraph SQLite checkpoint。"""

    def __init__(self, db_path: str | Path = "data/checkpoints/agent_checkpoints.sqlite3"):
        """初始化当前对象所需的依赖和状态。"""
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

    @asynccontextmanager
    async def open_checkpoint_saver(self) -> AsyncIterator[AsyncSqliteSaver]:
        """打开、初始化并在退出时关闭异步 SQLite saver。"""
        async with AsyncSqliteSaver.from_conn_string(str(self.db_path)) as saver:
            await saver.conn.execute("PRAGMA journal_mode=WAL")
            await saver.conn.execute("PRAGMA busy_timeout=30000")
            await saver.conn.commit()
            await saver.setup()
            yield saver

    def get_thread_id(self, session_id: str) -> str:
        """为一次标题能力执行生成稳定的 LangGraph thread_id。"""
        return f"session_{session_id}"

    def get_checkpoint_config(self, session_id: str) -> dict[str, Any]:
        """生成 invoke/astream 使用的 LangGraph 配置。"""
        return {
            "configurable": {
                "thread_id": self.get_thread_id(session_id),
            }
        }


_checkpoint_config: CheckpointConfig | None = None


def get_checkpoint_config() -> CheckpointConfig:
    """获取进程内共享的 checkpoint 配置。"""
    global _checkpoint_config
    if _checkpoint_config is None:
        _checkpoint_config = CheckpointConfig()
    return _checkpoint_config


@asynccontextmanager
async def create_checkpointed_graph(
    graph_builder: Any,
    session_id: str,
    *,
    checkpoint_config: CheckpointConfig | None = None,
    **compile_kwargs: Any,
) -> AsyncIterator[tuple[Any, dict[str, Any]]]:
    """编译带 SQLite checkpoint 的 Graph，并保持连接覆盖整个调用周期。"""
    manager = checkpoint_config or get_checkpoint_config()
    async with manager.open_checkpoint_saver() as checkpointer:
        compiled_graph = graph_builder.compile(
            checkpointer=checkpointer,
            **compile_kwargs,
        )
        config = manager.get_checkpoint_config(session_id)
        config.update(node_event_config(graph_builder.nodes))
        yield compiled_graph, config
