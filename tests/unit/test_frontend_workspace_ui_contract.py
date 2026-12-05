"""共享工作区组件与空状态。"""
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2] / 'frontend/src'


def test_all_routes_share_header_and_support():
    assert '<AppHeader />' in (ROOT / 'App.vue').read_text()
    source = (ROOT / 'components/AppHeader.vue').read_text()
    for token in ['LISTING STUDIO', '上架工作室', '/tasks', '/create', '/workbench', '/operations', '/help', '联系客服', '更多工具']:
        assert token in source


def test_task_list_distinguishes_empty_from_service_error():
    source = (ROOT / 'views/TasksView.vue').read_text()
    for token in ['没有找到任务', '任务服务暂不可用', '重新读取', 'api.listTasks']:
        assert token in source


def test_workbench_uses_stream_components_and_real_empty_state():
    page = (ROOT / 'views/WorkbenchView.vue').read_text()
    assert '<ExecutionStream' in page and '<WorkflowProgress' in page
    assert '<ListingReview' in page and '<details id="run-history"' in page
    flow = (ROOT / 'components/WorkflowProgress.vue').read_text()
    assert '该节点失败' in flow and '其他节点继续' in flow
    assert '尚未选择执行任务' in page
    stream = (ROOT / 'components/ExecutionStream.vue').read_text()
    assert 'id="node-stream"' in stream and '{{ row.message }}' in stream
    assert 'TASK-BERET-001' not in page
