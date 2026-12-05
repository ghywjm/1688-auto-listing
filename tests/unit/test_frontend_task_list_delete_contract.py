"""任务删除遵守服务端策略、完整 ID 和版本检查。"""
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2] / 'frontend/src'
PAGE = (ROOT / 'views/TasksView.vue').read_text()


def test_revision_guarded_delete_api():
    source = (ROOT / 'api/client.js').read_text()
    assert 'deleteTask:' in source
    assert 'expected_revision' in source and 'confirmation' in source


def test_task_list_requires_server_permission_and_typed_id():
    for token in ['can_delete', 'delete_block_reason', 'task.revision', 'delete-confirmation', 'confirmation.value !== task.task_id', '不会删除 1688']:
        assert token in PAGE


def test_delete_does_not_navigate_and_refreshes_after_conflict():
    assert '@click.stop="openDelete(item)"' in PAGE
    assert 'api.deleteTask' in PAGE
    assert 'items.value.length === 1 && page.value > 1' in PAGE
    assert 'e.status === 409' in PAGE and 'await load()' in PAGE
