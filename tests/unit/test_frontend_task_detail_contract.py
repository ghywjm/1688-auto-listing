"""验证任务详情只使用 v2 持久化状态。"""

from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_task_detail_uses_v2_workflow_summaries_and_assemble_action() -> None:
    """页面不得再混用旧全流程状态，并必须呈现次数与草稿组装动作。"""
    source = (PROJECT_ROOT / "frontend/src/pages/TaskDetail.js").read_text(encoding="utf-8")

    assert "getFullPipelineStatus" not in source
    assert "task.value?.workflows" in source
    assert "attempts_used" in source
    assert "remaining_attempts" in source
    assert "API.assembleDraft" in source
    assert "API.submitAttributesFromDirectory" in source
    assert "API.updatePartialDraft" in source
    assert "保存并组装草稿" in source


def test_task_detail_preserves_last_successful_data_on_refresh_error() -> None:
    """轮询失败只能显示错误，不得清空最后一份成功任务详情。"""
    source = (PROJECT_ROOT / "frontend/src/pages/TaskDetail.js").read_text(encoding="utf-8")

    assert "task.value = null" not in source


def test_task_detail_loads_optional_agent_runtime_context() -> None:
    """新任务链接应显示 Session、Run、事件和待处理交互，旧链接仍可降级。"""
    source = (PROJECT_ROOT / "frontend/src/pages/TaskDetail.js").read_text(encoding="utf-8")

    assert "route.query.session" in source
    assert "route.query.run" in source
    assert "API.getAgentSession" in source
    assert "API.getAgentRun" in source
    assert "API.getAgentEvents" in source
    assert "API.getPendingInteractions" in source
    assert "agentContextError" in source
