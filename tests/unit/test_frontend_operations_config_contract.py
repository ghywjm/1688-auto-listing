"""运营配置使用真实接口并保护未保存编辑。"""
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2] / 'frontend/src'
PAGE = (ROOT / 'views/OperationsView.vue').read_text()


def test_operations_page_uses_crud_and_excel_apis():
    for name in ['getOperations', 'updateOperations', 'uploadOperations', 'downloadOperations']:
        assert 'api.' + name in PAGE
    assert 'v-model="row[field]"' in PAGE
    assert 'innerHTML' not in PAGE


def test_operations_protects_unsaved_changes_and_failed_load():
    for token in ['onBeforeRouteLeave', 'beforeunload', 'state.dirty', 'state.error', 'state.busy', 'validate()', 'Number.isFinite']:
        assert token in PAGE
    assert 'accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"' in PAGE


def test_operations_api_paths_are_unchanged():
    source = (ROOT / 'api/client.js').read_text()
    for path in ['/api/v2/operations-config', '/api/v2/operations-config/upload', '/api/v2/operations-config/download']:
        assert path in source
