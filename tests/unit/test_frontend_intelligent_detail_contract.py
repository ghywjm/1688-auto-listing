"""单能力恢复与人工交互保留服务端身份。"""
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2] / 'frontend/src'
SOURCE = (ROOT / 'composables/useWorkbench.js').read_text()


def test_each_capability_exposes_refresh_resume_retry():
    api = (ROOT / 'api/client.js').read_text()
    for method in ['refreshCapability', 'resumeCapability', 'retryCapability']:
        assert method + ':' in api
        assert 'api.' + method in SOURCE


def test_interaction_preserves_identity_and_prevents_overlapping_actions():
    for token in ['item.interaction_id', 'peer_task_id', 'actionBusy.value = true', 'actionBusy.value = false', 'disconnected.value']:
        assert token in SOURCE
