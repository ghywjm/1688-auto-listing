"""验证正式静态任务列表的安全删除能力。"""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
PAGE = ROOT / "frontend/public/tasks-sample.html"
API = ROOT / "frontend/public/sample-api.js"


def test_sample_api_exposes_revision_guarded_delete() -> None:
    """删除请求必须携带完整任务 ID 确认值和当前 revision。"""
    source = API.read_text(encoding="utf-8")

    assert "deleteTask: function" in source
    assert "request('DELETE'" in source
    assert "confirmation" in source
    assert "expected_revision" in source


def test_task_list_uses_server_delete_policy_and_typed_confirmation() -> None:
    """页面必须服从服务端删除策略，并要求输入完整任务 ID。"""
    source = PAGE.read_text(encoding="utf-8")

    assert "can_delete" in source
    assert "delete_block_reason" in source
    assert "deletingTask.revision" in source
    assert "delete-dialog" in source
    assert "delete-confirmation" in source
    assert "请输入完整任务 ID" in source
    assert "不会删除 1688 店铺商品" in source


def test_delete_action_does_not_open_task_and_refreshes_the_page() -> None:
    """删除按钮不得触发行跳转，成功后应刷新并处理末页空页。"""
    source = PAGE.read_text(encoding="utf-8")

    assert "event.stopPropagation()" in source
    assert "event.target.closest('.row-action')" in source
    assert "SampleAPI.deleteTask" in source
    assert "items.length===1&&page>1" in source
    assert "await load()" in source
