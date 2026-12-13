"""复现标题长执行时属性误超时，并验证原任务恢复与实际等待预算。"""

import asyncio
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from auto_listing.agent import attribute_capability_graph as attribute
from auto_listing.agent.checkpoint_config import CheckpointConfig
from auto_listing.agent.listing_agent_graph import run_listing_agent
from auto_listing.domain.agent_session import AgentSession, ProductContext
from tests.unit.test_attribute_capability_graph_real_workflow import dependencies
from tests.unit.test_attribute_capability_graph import initial


def session(name):
    """创建仅用于隔离集成回归的任务输入。"""
    return AgentSession(
        session_id=name,
        active_task_id=name.upper(),
        product_context=ProductContext(product_name="商品", category_intent="类目"),
    )


def good_title():
    """交付隔离标题结果，不调用模型。"""
    return {
        "execution_status": "COMPLETED",
        "business_status": "SUCCESS",
        "publishable": True,
        "selected_title": "测试标题",
    }


async def test_attribute_finishes_while_title_is_still_running(tmp_path):
    """标题等待属性实际完成筛选，旧 interrupt 方式会互相等待而无法推进。"""
    deps = dependencies()
    finished = asyncio.Event()
    loop = asyncio.get_running_loop()
    original = deps.peer_relevance_evaluator.evaluate
    order = []

    def evaluate(*args):
        """记录属性已经越过轮询并取得可用证据。"""
        result = original(*args)
        order.append("attributes")
        loop.call_soon_threadsafe(finished.set)
        return result

    deps.peer_relevance_evaluator.evaluate = evaluate
    complete = deps.peer_collector.poll.return_value
    deps.peer_collector.poll.side_effect = [{"status": "RUNNING"}, complete]

    async def title(_):
        """模拟持续运行的标题，直到属性独立完成后才结束。"""
        await finished.wait()
        order.append("title")
        return good_title()

    result = await asyncio.wait_for(
        run_listing_agent(
            session("parallel"),
            "",
            checkpoint_config=CheckpointConfig(tmp_path / "cp.db"),
            attribute_dependencies=deps,
            title_executor=title,
            image_urls=["https://test/main.jpg"],
            review_handler=Mock(),
        ),
        timeout=2,
    )
    assert result["session_status"] == "REVIEW_REQUIRED"
    assert result["attribute_result"].publishable
    assert order == ["attributes", "title"]
    deps.peer_collector.submit.assert_called_once()
    assert deps.peer_collector.poll.call_count == 2


async def test_process_restart_queries_original_task_even_after_deadline(tmp_path, monkeypatch):
    """轮询期间取消进程，新实例接收已完成原任务，不重复提交或重跑成功标题。"""
    deps = dependencies()
    deps.poll_interval_seconds = 10
    polled = asyncio.Event()
    loop = asyncio.get_running_loop()
    completed = deps.peer_collector.poll.return_value

    def running(_):
        """首轮查询后通知测试停止本次执行。"""
        loop.call_soon_threadsafe(polled.set)
        return {"status": "RUNNING"}

    deps.peer_collector.poll.side_effect = running
    title = Mock(return_value=good_title())
    args = dict(
        checkpoint_config=CheckpointConfig(tmp_path / "cp.db"),
        attribute_dependencies=deps,
        title_executor=title,
        image_urls=["https://test/main.jpg"],
        review_handler=Mock(),
    )
    job = asyncio.create_task(run_listing_agent(session("restart"), "", **args))
    await asyncio.wait_for(polled.wait(), timeout=2)
    job.cancel()
    with pytest.raises(asyncio.CancelledError):
        await job
    import time

    future = time.time() + deps.poll_timeout_seconds + 100
    monkeypatch.setattr(attribute, "time", SimpleNamespace(time=lambda: future))
    deps.peer_collector.poll.side_effect = None
    deps.peer_collector.poll.return_value = completed
    restored = await run_listing_agent(session("restart"), "", **args)
    assert restored["attribute_result"].publishable
    assert restored["session_status"] == "REVIEW_REQUIRED"
    deps.peer_collector.submit.assert_called_once()
    title.assert_called_once()
    deps.category_service.search.assert_called_once()


def test_wait_budget_starts_after_successful_submit_and_survives_journal_gap(tmp_path, monkeypatch):
    """输入与提交耗时不计入远端运行等待；断点前退出复用提交时刻。"""
    clock = [100.0]
    monkeypatch.setattr(attribute, "time", SimpleNamespace(time=lambda: clock[0]))
    deps = dependencies()
    deps.submission_journal_dir = tmp_path
    prepared = attribute.prepare_input_node(initial())
    assert "peer_started_at" not in prepared

    def submit(**_):
        """模拟远端提交耗时。"""
        clock[0] = 500.0
        return "original-id"

    deps.peer_collector.submit.side_effect = submit
    submitted = attribute.submit_peer_data_node(initial(), deps)
    assert submitted == {
        "peer_task_id": "original-id",
        "peer_started_at": 500.0,
        "peer_status": {"status": "QUEUED"},
    }
    clock[0] = 900.0
    recovered = attribute.submit_peer_data_node(initial(), deps)
    assert recovered == submitted
    deps.peer_collector.submit.assert_called_once()


async def test_real_timeout_queries_once_and_preserves_independent_sources(tmp_path, monkeypatch):
    """仍运行且预算耗尽才失败，失败后 Schema 和库存成果保留。"""
    deps = dependencies()
    clock = [100.0]
    monkeypatch.setattr(attribute, "time", SimpleNamespace(time=lambda: clock[0]))

    def running(_):
        """用确定性时间推进复现真正的采集超时。"""
        clock[0] += deps.poll_timeout_seconds + 1
        return {"status": "RUNNING"}

    deps.peer_collector.poll.side_effect = running
    result = await run_listing_agent(
        session("timeout"),
        "",
        checkpoint_config=CheckpointConfig(tmp_path / "cp.db"),
        attribute_dependencies=deps,
        title_executor=lambda _: good_title(),
        image_urls=["https://test/main.jpg"],
        review_handler=Mock(),
    )
    assert result["session_status"] == "REVIEW_REQUIRED"
    output = result["attribute_result"]
    assert not output.publishable
    assert "等待已超时" in output.failure_reason
    assert output.partial_artifacts["jushuitan_facts"]["skus"]
    assert output.partial_artifacts["selected_category"]
    deps.peer_collector.poll.assert_called_once_with("task-1")
    deps.peer_collector.submit.assert_called_once()


@pytest.mark.parametrize("status", ["COMPLETED", "FAILED", "WAITING_FOR_HUMAN"])
async def test_remote_terminal_state_takes_priority_over_expired_budget(status):
    """恢复时优先接收远端终态，不用本地超时掩盖成品或真实失败原因。"""
    deps = dependencies()
    snapshot = deps.peer_collector.poll.return_value
    snapshot = {**snapshot, "status": status, "error": "远端明确失败"}
    deps.peer_collector.poll.return_value = snapshot
    state = {"peer_task_id": "task-1", "peer_started_at": 1.0}
    if status == "FAILED":
        with pytest.raises(ValueError, match="远端明确失败"):
            await attribute.poll_peer_data_node(state, deps)
    else:
        result = await attribute.poll_peer_data_node(state, deps)
        assert result["peer_status"]["status"] == status
        if status == "COMPLETED":
            assert result["peer_raw"] == snapshot
        else:
            assert "验证码" in result["node_failures"]["poll_peer_data"]
    deps.peer_collector.poll.assert_called_once_with("task-1")
    deps.peer_collector.submit.assert_not_called()
