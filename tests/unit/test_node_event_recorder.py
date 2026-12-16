"""验证实际 Graph 的节点事件落库、失败定位、等待及游标回放。"""

from typing import TypedDict

import pytest
from fastapi.testclient import TestClient
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from auto_listing.agent.checkpoint_config import CheckpointConfig, create_checkpointed_graph
from auto_listing.domain.agent_session import AgentSession
from auto_listing.services.agent_run_scheduler import AgentRunScheduler
from auto_listing.storage.sqlite_agent_session_repository import SQLiteAgentSessionRepository
from auto_listing.storage.sqlite_task_repository import SQLiteTaskRepository
from auto_listing.web.server import create_app


class State(TypedDict):
    """定义测试工作流的节点状态。"""
    value: str


@pytest.mark.asyncio
async def test_nested_node_failure_is_persisted_and_retry_keeps_history(tmp_path):
    """验证嵌套节点失败后重试保留历史。"""
    repo = SQLiteAgentSessionRepository(tmp_path / "sessions.sqlite3")
    repo.save(AgentSession(session_id="node-test"))
    checkpoint = CheckpointConfig(tmp_path / "checkpoints.sqlite3")
    failing = True

    def plan(state):
        """模拟规划节点。"""
        if failing:
            raise RuntimeError("关键词服务超时")
        return {"value": "ok"}

    child = StateGraph(State)
    child.add_node(
        "collect_image_search",
        lambda state: {"value": "collected"},
        metadata={"listing_scope": "title"},
    )
    child.add_node("plan_keywords", plan, metadata={"listing_scope": "title"})
    child.add_edge(START, "collect_image_search")
    child.add_edge("collect_image_search", "plan_keywords")
    child.add_edge("plan_keywords", END)

    parent = StateGraph(State)
    parent.add_node("execute_title", child.compile(checkpointer=True))
    parent.add_edge(START, "execute_title")
    parent.add_edge("execute_title", END)

    async def execute(_input):
        """运行带事件记录的测试图。"""
        async with create_checkpointed_graph(parent, "main", checkpoint_config=checkpoint) as (
            app,
            config,
        ):
            snapshot = await app.aget_state(config)
            return await app.ainvoke(None if snapshot.values else {"value": "start"}, config)

    scheduler = AgentRunScheduler(repo, execute)
    run_id = await scheduler.schedule_run("node-test")
    await scheduler.wait_for_run(run_id, timeout=5)
    events = repo.list_events("node-test")
    failures = [event for event in events if event.event_type == "NODE_FAILED"]
    assert {(event.payload["capability"], event.payload["node"]) for event in failures} == {
        ("title", "plan_keywords"),
        ("main", "execute_title"),
    }
    assert all(event.payload["run_id"] == run_id for event in failures)
    assert all(event.payload["message"] == "关键词服务超时" for event in failures)
    collected = [event for event in events if event.payload.get("node") == "collect_image_search"]
    assert [event.event_type for event in collected] == ["NODE_RUNNING", "NODE_COMPLETED"]
    assert collected[0].payload["execution_id"] == collected[1].payload["execution_id"]

    failing = False
    recovered_id = await scheduler.schedule_run("node-test")
    await scheduler.wait_for_run(recovered_id, timeout=5)
    replay = SQLiteAgentSessionRepository(tmp_path / "sessions.sqlite3").list_events("node-test")
    assert (
        len([event for event in replay if event.payload.get("node") == "collect_image_search"]) == 2
    )
    assert any(
        event.event_type == "NODE_COMPLETED"
        and event.payload.get("node") == "plan_keywords"
        and event.payload["run_id"] == recovered_id
        for event in replay
    )
    assert not any("value" in event.payload for event in replay)


@pytest.mark.asyncio
async def test_graph_interrupt_records_waiting_node(tmp_path):
    """验证中断记录等待中的节点。"""
    repo = SQLiteAgentSessionRepository(tmp_path / "sessions.sqlite3")
    repo.save(AgentSession(session_id="waiting-test"))
    graph = StateGraph(State)

    def wait(state):
        """模拟等待外部输入的节点。"""
        interrupt({"type": "WAITING_FOR_HUMAN", "message": "请完成同行登录"})
        return state

    graph.add_node("poll_peer_data", wait, metadata={"listing_scope": "attributes"})
    graph.add_edge(START, "poll_peer_data")
    graph.add_edge("poll_peer_data", END)

    async def execute(_input):
        """运行带事件记录的测试图。"""
        async with create_checkpointed_graph(
            graph, "waiting", checkpoint_config=CheckpointConfig(tmp_path / "cp.db")
        ) as (app, config):
            await app.ainvoke({"value": "start"}, config)
        return {"session_status": "WAITING_FOR_USER"}

    scheduler = AgentRunScheduler(repo, execute)
    run_id = await scheduler.schedule_run("waiting-test")
    await scheduler.wait_for_run(run_id, timeout=5)
    events = repo.list_events("waiting-test")
    wait_event = next(event for event in events if event.event_type == "NODE_WAITING_USER")
    assert wait_event.payload["node"] == "poll_peer_data"
    assert wait_event.payload["capability"] == "attributes"
    assert wait_event.payload["message"] == "请完成同行登录"
    assert not any(event.event_type == "NODE_FAILED" for event in events)


def test_event_api_cursor_replays_later_events_without_crossing_sessions(tmp_path):
    """验证游标续读仅返回本会话事件。"""
    repo = SQLiteAgentSessionRepository(tmp_path / "sessions.sqlite3")
    for session_id in ("first", "second"):
        repo.save(AgentSession(session_id=session_id))
    first = repo.append_event("first", "NODE_RUNNING")
    repo.append_event("second", "NODE_RUNNING")
    second = repo.append_event("first", "NODE_FAILED")
    third = repo.append_event("first", "NODE_RUNNING")
    app = create_app(
        agent_session_repository=repo,
        task_repository=SQLiteTaskRepository(tmp_path / "tasks.sqlite3"),
    )
    with TestClient(app) as client:
        page = client.get("/api/v2/agent/sessions/first/events?limit=1").json()
        assert [event["event_id"] for event in page] == [first.event_id]
        page = client.get(
            f"/api/v2/agent/sessions/first/events?limit=1&after_event_id={first.event_id}"
        ).json()
        assert [event["event_id"] for event in page] == [second.event_id]
        page = client.get(
            f"/api/v2/agent/sessions/first/events?after_event_id={second.event_id}"
        ).json()
        assert [event["event_id"] for event in page] == [third.event_id]
        assert (
            client.get("/api/v2/agent/sessions/first/events?after_event_id=-1").status_code == 422
        )
