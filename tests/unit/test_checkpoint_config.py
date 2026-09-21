"""测试 LangGraph Checkpoint 配置。"""

from typing import TypedDict

import pytest
from langgraph.graph import END, START, StateGraph

from auto_listing.agent.checkpoint_config import (
    CheckpointConfig,
    create_checkpointed_graph,
    get_checkpoint_config,
)


@pytest.fixture
def checkpoint_config(tmp_path):
    """创建 CheckpointConfig fixture。"""
    db_path = tmp_path / "checkpoints" / "test.sqlite3"
    return CheckpointConfig(db_path=db_path)


def test_checkpoint_config_initialization(checkpoint_config):
    """测试 CheckpointConfig 初始化。"""
    assert checkpoint_config.db_path.name == "test.sqlite3"
    assert checkpoint_config.db_path.parent.exists()


@pytest.mark.asyncio
async def test_failed_node_resumes_without_rerunning_completed_nodes(checkpoint_config):
    """验证 test_failed_node_resumes_without_rerunning_completed_nodes 对应的业务约束。"""
    class State(TypedDict):
        """说明 State 的职责。"""
        value: int

    calls = {"node_14": 0, "node_15": 0}
    fail_node_15 = True

    def node_14(state):
        """执行 node_14 对应的处理逻辑。"""
        calls["node_14"] += 1
        return {"value": state["value"] + 1}

    def node_15(state):
        """执行 node_15 对应的处理逻辑。"""
        nonlocal fail_node_15
        calls["node_15"] += 1
        if fail_node_15:
            raise ConnectionError("模拟第15节点网络中断")
        return {"value": state["value"] + 1}

    builder = StateGraph(State)
    builder.add_node("node_14", node_14)
    builder.add_node("node_15", node_15)
    builder.add_edge(START, "node_14")
    builder.add_edge("node_14", "node_15")
    builder.add_edge("node_15", END)
    config = checkpoint_config.get_checkpoint_config("resume-test")

    with pytest.raises(ConnectionError, match="第15节点"):
        async with checkpoint_config.open_checkpoint_saver() as saver:
            app = builder.compile(checkpointer=saver)
            await app.ainvoke({"value": 0}, config=config)

    assert checkpoint_config.db_path.exists()
    assert calls == {"node_14": 1, "node_15": 1}

    fail_node_15 = False
    async with checkpoint_config.open_checkpoint_saver() as saver:
        resumed_app = builder.compile(checkpointer=saver)
        snapshot = await resumed_app.aget_state(config)
        assert snapshot.next == ("node_15",)
        resumed_result = await resumed_app.ainvoke(None, config=config)

    assert resumed_result["value"] == 2
    assert calls == {"node_14": 1, "node_15": 2}


def test_get_thread_id(checkpoint_config):
    """测试生成 thread_id。"""
    thread_id = checkpoint_config.get_thread_id("test-session-123")
    assert thread_id == "session_test-session-123"


def test_get_checkpoint_config_dict(checkpoint_config):
    """测试获取 checkpoint 配置字典。"""
    config = checkpoint_config.get_checkpoint_config("test-session-123")
    assert "configurable" in config
    assert config["configurable"]["thread_id"] == "session_test-session-123"


def test_global_singleton():
    """测试全局单例。"""
    config1 = get_checkpoint_config()
    config2 = get_checkpoint_config()
    assert config1 is config2


@pytest.mark.asyncio
async def test_create_checkpointed_graph_with_mock(checkpoint_config):
    """测试创建带 checkpoint 的 Graph（使用 mock）。"""
    from unittest.mock import MagicMock
    # 创建 mock graph builder
    mock_builder = MagicMock()
    mock_compiled_graph = MagicMock()
    mock_builder.compile.return_value = mock_compiled_graph

    async with create_checkpointed_graph(
        graph_builder=mock_builder,
        session_id="test-session-456",
        checkpoint_config=checkpoint_config,
    ) as (graph, config):
        assert graph == mock_compiled_graph
        assert config["configurable"]["thread_id"] == "session_test-session-456"
        mock_builder.compile.assert_called_once()
