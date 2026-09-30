"""验证正式静态前端只读取服务端事实。"""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
PUBLIC = ROOT / "frontend/public"


def test_shared_api_uses_same_origin_timeout_and_structured_errors() -> None:
    """统一请求层必须同源访问、支持超时并保留 HTTP 错误结构。"""
    source = (PUBLIC / "sample-api.js").read_text(encoding="utf-8")

    assert "http://localhost:4060" not in source
    assert "X-API-Key" not in source
    assert "AbortController" in source
    assert "class SampleApiError" in source
    assert "credentials: 'same-origin'" in source


def test_task_list_reads_server_and_never_uses_browser_task_storage() -> None:
    """任务列表必须来自 v2 服务端分页，不在浏览器保存任务事实。"""
    page = (PUBLIC / "tasks-sample.html").read_text(encoding="utf-8")

    assert "SampleAPI.listTasks" in page
    assert "localStorage" not in page
    assert "can_delete" in page
    assert "delete_block_reason" in page
    assert "deletingTask.revision" in page
    assert "product_url" in page


def test_workbench_only_reads_persisted_task_and_capability_state() -> None:
    """自动刷新只请求任务、Run 和能力状态，不调用已删除的兼容轮询。"""
    api = (PUBLIC / "sample-api.js").read_text(encoding="utf-8")
    page = (PUBLIC / "workbench-sample.html").read_text(encoding="utf-8")

    assert "/workflows/refresh-all" not in api
    assert "/api/jobs/" not in api
    assert "SampleAPI.getTask(taskId)" in page
    assert "SampleAPI.getCapabilities(sessionId, runId)" in page
    assert "refreshInFlight" in page
    assert "SampleAPI.stopTask(taskId, latestTask.revision)" in page
