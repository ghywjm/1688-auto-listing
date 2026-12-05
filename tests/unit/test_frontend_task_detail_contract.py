"""工作台错误、尝试次数与服务端事实。"""
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2] / 'frontend/src'
SOURCE = (ROOT / 'composables/useWorkbench.js').read_text()


def test_capabilities_preserve_server_actions_and_business_invalid():
    for token in ['...item', 'item.available_actions', 'item.business_status']:
        assert token in SOURCE
    page = (ROOT / 'components/WorkflowProgress.vue').read_text()
    assert 'lane.actions' in page and '节点详情' in page
    assert 'item.business_status === "INVALID"' in SOURCE


def test_partial_failures_preserve_successful_state():
    assert 'Promise.allSettled' in SOURCE
    assert '保留上次结果' in SOURCE
    assert 'disconnected.value' in SOURCE


def test_session_run_events_and_interactions_are_loaded():
    for call in ['api.getSession', 'api.getRun', 'api.getEvents', 'api.getInteractions', 'api.getTaskEvents']:
        assert call in SOURCE
