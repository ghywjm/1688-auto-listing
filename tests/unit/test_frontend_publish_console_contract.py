"""验证工作台发布确认和发布结果展示。"""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
PAGE = (ROOT / "frontend/public/workbench-sample.html").read_text(encoding="utf-8")
TASKS = (ROOT / "frontend/public/tasks-sample.html").read_text(encoding="utf-8")


def test_publish_confirmation_uses_agent_interaction_checkpoint() -> None:
    """发布前确认必须通过待处理交互恢复同一个 Agent Run。"""
    assert "PUBLISH_CONFIRMATION" in PAGE
    assert "确认向 1688 正式发布当前商品" in PAGE
    assert "SampleAPI.resolveInteraction" in PAGE
    assert "{ confirmed: true }" in PAGE


def test_publish_unknown_is_not_polled_or_offered_as_capability_retry() -> None:
    """发布结果未知不是可重试能力状态，页面不得自动再次发布。"""
    assert "PUBLISH_UNKNOWN" not in PAGE.split("POLLABLE_TASK_STATES", 1)[1].split(");", 1)[0]
    assert "publishTask" not in PAGE
    assert "preparePayload" not in PAGE


def test_auto_publish_keeps_polling_and_published_result_is_linked() -> None:
    """自动发布在待发布状态继续刷新，成功后展示真实商品链接。"""
    assert "latestTask.state === 'READY_FOR_PUBLISH'" in PAGE
    assert "Boolean(latestTask.auto_publish)" in PAGE
    assert "task.product_url" in PAGE
    assert "查看已发布商品" in PAGE
    assert "item.product_url" in TASKS
    assert 'target="_blank" rel="noopener noreferrer"' in TASKS
