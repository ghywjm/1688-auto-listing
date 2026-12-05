"""同源请求与任务事实边界。"""
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2] / 'frontend/src'


def test_shared_api_uses_same_origin_timeout_and_structured_errors():
    source = (ROOT / 'api/client.js').read_text()
    for token in ['AbortController', 'class ApiError', 'same-origin', 'response.status', 'clearTimeout']:
        assert token in source
    assert 'X-API-Key' not in source


def test_tasks_come_from_server_pagination():
    source = (ROOT / 'views/TasksView.vue').read_text()
    for token in ['api.listTasks', 'pageSize', 'can_delete', 'delete_block_reason', 'task.revision', 'product_url']:
        assert token in source
    assert 'localStorage' not in source


def test_workbench_reads_persisted_state_only():
    source = (ROOT / 'composables/useWorkbench.js').read_text()
    for method in ['getTask', 'getCapabilities', 'getRun', 'getEvents', 'stopTask']:
        assert 'api.' + method in source
    assert '/workflows/refresh-all' not in source
