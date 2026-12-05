"""创建页迁移后保留草稿、素材、助手和提交契约。"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / 'frontend/src'
DRAFT = (ROOT / 'composables/useCreateDraft.js').read_text()
PAGE = (ROOT / 'views/CreateView.vue').read_text()
ASSETS = (ROOT / 'components/AssetManager.vue').read_text()
API = (ROOT / 'api/client.js').read_text()


def test_session_api_covers_full_lifecycle():
    for method in ['createSession', 'patchSessionDraft', 'uploadAsset', 'getAssets', 'deleteAsset', 'getMessages', 'getAssistantActions', 'sendAssistantTurn', 'confirmAssistantAction', 'cancelAssistantAction', 'commitSession', 'startRun', 'getSession', 'getRun', 'getEvents', 'getInteractions', 'resolveInteraction']:
        assert method + ':' in API


def test_create_button_and_assistant_share_task_creation():
    assert 'draft.createTask()' in PAGE
    assert 'return createTask(action)' in DRAFT
    for call in ['api.commitSession', 'api.startRun', 'api.confirmAssistantAction']:
        assert call in DRAFT
    assert 'sessionPromise' in DRAFT and 'syncQueue' in DRAFT
    assert 'e.status !== 409' in DRAFT


def test_required_fields_and_separate_asset_slots_are_preserved():
    for field in ['product-name', 'category', 'sku-colors', 'publish-policy', 'album-name']:
        assert f'id="{field}"' in PAGE
    for slot in ['main', 'sku', 'detail_image', 'moban', 'main_video', 'intro_video']:
        assert slot in DRAFT
    assert 'normalizeSkuColors' in DRAFT
    assert 'model.selectFiles(slot, files)' in ASSETS


def test_draft_restoration_and_failed_upload_retention():
    for token in ['listing_command_create_draft_v1', '86400000', 'cached.timestamp', 'serverUpdated', 'pagehide', 'onDeactivated', 'files[slot]', 'assetRestore']:
        if token == 'assetRestore':
            assert 'restoreFailed' in DRAFT
        else:
            assert token in DRAFT
    assert 'api.uploadAsset' in DRAFT and 'api.deleteAsset' in DRAFT
    assert 'URL.revokeObjectURL' in DRAFT
    assert 'KeepAlive include="CreateView"' in (ROOT / 'App.vue').read_text()


def test_assistant_flushes_draft_and_retains_failed_input():
    body = DRAFT.split('async function sendAssistant()', 1)[1].split('function goTask', 1)[0]
    assert body.index('clearTimeout(syncTimer)') < body.index('await sync()') < body.index('api.sendAssistantTurn')
    assert body.index('api.sendAssistantTurn') < body.index('assistantInput.value = ""')
    panel = (ROOT / 'components/AssistantPanel.vue').read_text()
    assert 'id="assistant-messages"' in panel and 'scrollHeight' in panel
