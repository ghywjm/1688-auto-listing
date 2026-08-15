"""验证第一版前端不会在浏览器保存任务事实或生产凭证。"""

from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_frontend_api_client_uses_same_origin_timeout_and_structured_errors() -> None:
    """统一请求层必须同源访问、支持超时，并保留 HTTP 错误结构。"""
    source = (PROJECT_ROOT / "frontend/src/api/client.js").read_text(encoding="utf-8")

    assert "http://localhost:4060" not in source
    assert "147258" not in source
    assert "AbortController" in source
    assert "class ApiError" in source
    assert "listTasks" in source


def test_task_list_reads_server_page_without_local_task_storage() -> None:
    """任务列表不得再从 localStorage 枚举任务或因请求失败删除任务。"""
    source = (PROJECT_ROOT / "frontend/src/pages/TaskList.js").read_text(encoding="utf-8")

    assert "API.listTasks" in source
    assert "TaskStorage" not in source
    assert "localStorage" not in source
    assert "Promise.allSettled" not in source


def test_task_list_uses_server_policy_and_requires_typed_confirmation_for_delete() -> None:
    """删除按钮必须服从服务端事实，并要求输入任务 ID 后携带 revision 提交。"""
    client_source = (PROJECT_ROOT / "frontend/src/api/client.js").read_text(encoding="utf-8")
    page_source = (PROJECT_ROOT / "frontend/src/pages/TaskList.js").read_text(encoding="utf-8")

    assert "deleteTask(taskId" in client_source
    assert "apiRequest('DELETE'" in client_source
    assert "expected_revision" in client_source
    assert "can_delete" in page_source
    assert "delete_block_reason" in page_source
    assert "ElMessageBox.prompt" in page_source
    assert "删除后端任务状态、状态事件、输入素材和本地产物" in page_source
    assert "远程工作流结果将被忽略" in page_source
    assert "不会删除 1688 店铺商品" in page_source
    assert "@click.stop" in page_source


def test_task_detail_refreshes_remote_workflows_and_stops_on_terminal_failure() -> None:
    """任务详情自动刷新必须同步远程真相，失败后停止计时器。"""
    client_source = (PROJECT_ROOT / "frontend/src/api/client.js").read_text(encoding="utf-8")
    page_source = (PROJECT_ROOT / "frontend/src/pages/TaskDetail.js").read_text(encoding="utf-8")
    state_source = (PROJECT_ROOT / "frontend/src/utils/state-meta.js").read_text(encoding="utf-8")

    assert "refreshTaskWorkflows" in client_source
    assert "/workflows/refresh-all" in client_source
    assert "refreshTaskWorkflows(taskId)" in page_source
    assert (
        "'WORKFLOW_FAILED'"
        in page_source.split("async function syncWorkflowProgress", 1)[1].split("}", 1)[0]
    )
    assert "workflowRefreshInFlight" in page_source
    assert "task.value?.state !== 'WORKFLOW_FAILED'" in page_source
    assert "WORKFLOW_FAILED" in state_source
    assert "['WORKFLOW_FAILED', 'PUBLISH_UNKNOWN']" in (
        PROJECT_ROOT / "frontend/src/pages/TaskList.js"
    ).read_text(encoding="utf-8")
    assert "WORKFLOW_FAILED" not in page_source.split("const isRunning", 1)[1].split(");", 1)[0]


def test_task_detail_exposes_persistent_stop_action() -> None:
    """运行中任务必须通过后端 revision 接口停止，不能只停前端计时器。"""
    client_source = (PROJECT_ROOT / "frontend/src/api/client.js").read_text(encoding="utf-8")
    page_source = (PROJECT_ROOT / "frontend/src/pages/TaskDetail.js").read_text(encoding="utf-8")
    state_source = (PROJECT_ROOT / "frontend/src/utils/state-meta.js").read_text(encoding="utf-8")

    assert "stopTask(taskId" in client_source
    assert "/stop" in client_source
    assert "expected_revision" in client_source
    assert "confirmStop" in page_source
    assert "API.stopTask(taskId" in page_source
    assert "WORKFLOW_STOPPED" in state_source
