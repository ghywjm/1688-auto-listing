"""当前 Title Capability Graph 的路由和最终门禁测试。"""

import pytest

from auto_listing.agent.title_capability_graph import (
    decide_continue_repair,
    decide_repair_or_finalize,
    finalize_node,
    keyword_stage_route,
)
from auto_listing.agent import title_capability_graph as graph_module
from auto_listing.domain.title_capability import BusinessStatus, ExecutionStatus


def test_checkpointable_node_raises_returned_technical_error():
    """验证 test_checkpointable_node_raises_returned_technical_error 对应的业务约束。"""
    wrapped = graph_module._checkpointable_node(
        "load_title_writing_rules",
        lambda state: {"error": "网络中断"},
    )

    with pytest.raises(RuntimeError, match="load_title_writing_rules.*网络中断"):
        wrapped({})


def exact_title():
    """执行 exact_title 对应的处理逻辑。"""
    return "面罩针织帽" + "保" * 25


def test_keyword_stage_route_stops_on_error():
    """验证 test_keyword_stage_route_stops_on_error 对应的业务约束。"""
    assert keyword_stage_route({"error": None}) == "continue"
    assert keyword_stage_route({"error": "采集失败"}) == "failed"


def test_title_loop_retries_before_limit():
    """验证 test_title_loop_retries_before_limit 对应的业务约束。"""
    state = {
        "error": None,
        "locked_valid_candidates": [],
        "current_target_count": 5,
        "iteration": 1,
        "max_iterations": 4,
    }

    assert decide_repair_or_finalize(state) == "repair"


def test_title_loop_finishes_when_target_reached():
    """验证 test_title_loop_finishes_when_target_reached 对应的业务约束。"""
    state = {
        "error": None,
        "locked_valid_candidates": [{"title": str(index)} for index in range(5)],
        "current_target_count": 5,
        "iteration": 0,
        "max_iterations": 4,
    }

    assert decide_repair_or_finalize(state) == "finalize"
    assert decide_continue_repair(state) == "finalize"


def test_title_loop_finishes_at_total_round_limit():
    """验证 test_title_loop_finishes_at_total_round_limit 对应的业务约束。"""
    state = {
        "error": None,
        "locked_valid_candidates": [],
        "current_target_count": 1,
        "iteration": 3,
        "max_iterations": 4,
    }

    assert decide_repair_or_finalize(state) == "finalize"


def test_finalize_uses_only_double_reviewed_titles(monkeypatch):
    """验证 test_finalize_uses_only_double_reviewed_titles 对应的业务约束。"""
    monkeypatch.setattr(
        "auto_listing.agent.title_capability_graph.TitleResultStore.save_result",
        lambda *args, **kwargs: "ref",
    )
    title = exact_title()
    result = finalize_node({
        "session_id": "TEST-001",
        "seen_titles": ["面罩针织帽太短", title],
        "locked_valid_candidates": [{"candidate_index": 1, "title": title}],
        "iteration": 3,
        "max_iterations": 4,
        "error": None,
    })["result"]

    assert result.execution_status == ExecutionStatus.COMPLETED
    assert result.business_status == BusinessStatus.PARTIAL_SUCCESS
    assert result.publishable is True
    assert result.selected_title == title


def test_finalize_execution_error_is_never_publishable(monkeypatch):
    """验证 test_finalize_execution_error_is_never_publishable 对应的业务约束。"""
    monkeypatch.setattr(
        "auto_listing.agent.title_capability_graph.TitleResultStore.save_result",
        lambda *args, **kwargs: "ref",
    )
    result = finalize_node({
        "session_id": "TEST-001",
        "seen_titles": [exact_title()],
        "locked_valid_candidates": [{"candidate_index": 1, "title": exact_title()}],
        "iteration": 1,
        "max_iterations": 4,
        "error": "模型超时",
    })["result"]

    assert result.execution_status == ExecutionStatus.FAILED
    assert result.business_status == BusinessStatus.FAILED
    assert result.publishable is False
    assert result.selected_title is None
