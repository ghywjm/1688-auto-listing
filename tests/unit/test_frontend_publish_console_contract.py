"""发布确认和未知状态边界。"""
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2] / 'frontend/src'
SOURCE = (ROOT / 'composables/useWorkbench.js').read_text()


def test_publish_confirmation_requires_explicit_user_confirmation():
    for token in ['PUBLISH_CONFIRMATION', 'window.confirm', '确认向 1688 正式发布当前商品', 'confirmed: true', 'api.resolveInteraction']:
        assert token in SOURCE


def test_publish_unknown_never_automatically_republishes():
    assert 'task.value?.state === "PUBLISH_UNKNOWN"' in SOURCE
    assert 'publishTask' not in SOURCE
    assert 'preparePayload' not in SOURCE


def test_published_result_is_safe_external_link():
    for name in ['TasksView.vue', 'WorkbenchView.vue']:
        source = (ROOT / 'views' / name).read_text()
        assert 'safeUrl' in source and 'product_url' in source
        assert 'rel="noopener noreferrer"' in source
