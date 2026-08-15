"""智能详情页前端必须具备可审计降级和安全消息边界。"""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
PAGE = (ROOT / "frontend/src/pages/TaskDetail.js").read_text(encoding="utf-8")
CLIENT = (ROOT / "frontend/src/api/client.js").read_text(encoding="utf-8")


def test_editor_messages_are_bound_to_window_origin_and_recognise_id() -> None:
    """验证编辑器消息同时绑定窗口、来源和任务识别号。"""
    assert "event.source !== editorWindow.value" in PAGE
    assert "event.origin !== editorOrigin.value" in PAGE
    assert "event.data.recogniseId !== expectedRecogniseId.value" in PAGE


def test_intelligent_detail_failure_calls_downgrade_api() -> None:
    """验证智能详情失败时会调用可审计降级接口。"""
    assert "API.downgradeIntelligentDetail" in PAGE
    assert "downgradeIntelligentDetail(taskId, reason)" in CLIENT
    assert "使用传统图文详情" in PAGE
