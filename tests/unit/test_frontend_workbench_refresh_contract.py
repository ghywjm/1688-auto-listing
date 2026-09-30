"""验证正式工作台持续读取最新任务与 Agent Run 状态。"""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
PUBLIC_PAGE = ROOT / "frontend/public/workbench-sample.html"
SOURCE_PAGE = ROOT / "frontend/workbench-sample.html"


def test_workbench_polls_until_listing_task_reaches_stable_state() -> None:
    """Agent Run 结束后，顶层任务仍在汇合或发布时必须继续刷新。"""
    source = PUBLIC_PAGE.read_text(encoding="utf-8")

    assert "POLLABLE_TASK_STATES" in source
    assert "latestTask.auto_publish" in source
    assert "['COMPLETED', 'FAILED', 'CANCELLED'].includes(run.status)" not in source
    assert "window.setInterval(refresh" not in source


def test_workbench_tracks_latest_run_and_prevents_overlapping_refreshes() -> None:
    """后端创建恢复 Run 后页面必须切换到新 Run，且慢请求不能叠加。"""
    source = PUBLIC_PAGE.read_text(encoding="utf-8")

    assert "task.run_id && task.run_id !== runId" in source
    assert "refreshInFlight" in source
    assert "document.visibilityState === 'hidden' ? 15000 : 2000" in source


def test_workbench_source_and_public_copy_stay_identical() -> None:
    """独立样本和 Vite 正式静态资源不得出现两套轮询行为。"""
    assert SOURCE_PAGE.read_bytes() == PUBLIC_PAGE.read_bytes()
