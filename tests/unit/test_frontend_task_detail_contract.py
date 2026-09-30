"""验证执行工作台只使用 Agent 与 v2 持久化状态。"""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
PAGE = (ROOT / "frontend/public/workbench-sample.html").read_text(encoding="utf-8")


def test_workbench_uses_three_capability_summaries_and_attempt_counts() -> None:
    """工作台必须显示三路能力状态、远端编号和重试次数。"""
    assert "task.workflows" in PAGE
    assert "attempts_used" in PAGE
    assert "remaining_attempts" in PAGE
    assert "remote_id" in PAGE
    assert "getFullPipelineStatus" not in PAGE
    assert "/api/jobs/" not in PAGE


def test_workbench_preserves_last_successful_data_on_refresh_error() -> None:
    """刷新失败只提示错误，不得清空最后一次成功状态。"""
    catch_body = PAGE[PAGE.index("async function refresh()") : PAGE.index("async function capabilityAction")]

    assert "latestTask = null" not in catch_body
    assert "showToast(SampleAPI.errorMessage(error), true)" in catch_body


def test_workbench_loads_session_run_events_and_interactions() -> None:
    """工作台必须读取 Session、Run、事件和待处理交互。"""
    for call in (
        "SampleAPI.getSession(sessionId)",
        "SampleAPI.getRun(runId)",
        "SampleAPI.getEvents(sessionId)",
        "SampleAPI.getInteractions(sessionId)",
    ):
        assert call in PAGE
    assert "task.run_id && task.run_id !== runId" in PAGE
