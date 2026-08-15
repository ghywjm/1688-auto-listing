"""任务详情页必须遵守发布状态机和未知结果保护。"""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
PAGE = (ROOT / "frontend/src/pages/TaskDetail.js").read_text(encoding="utf-8")


def test_publish_console_calls_prepare_validation_and_publish_contracts() -> None:
    """验证发布控制台调用准备、校验和正式发布接口。"""
    assert "API.preparePayload(taskId)" in PAGE
    assert "API.getValidation(taskId)" in PAGE
    assert "API.publishTask(taskId, confirmation.value)" in PAGE
    assert "PUBLISH-${taskId}" in PAGE


def test_publish_unknown_is_never_offered_as_retryable() -> None:
    """验证发布结果未知时不提供普通重试入口。"""
    assert "task.state === 'PUBLISH_UNKNOWN'" in PAGE
    assert "禁止再次发布" in PAGE
    assert "canPublish" in PAGE
    assert "task.value?.state === 'READY_FOR_PUBLISH'" in PAGE


def test_draft_assets_use_real_backend_fields() -> None:
    """验证草稿资产展示使用后端真实字段。"""
    assert "imgs.main_images?.length" in PAGE
    assert "imgs.detail_images?.length" in PAGE
    assert "imgs.sku_images?.length" in PAGE
    assert "main_video_local_path" in PAGE
    assert "intro_video_local_path" in PAGE
    assert "Object.entries(task.value?.draft?.attributes" in PAGE
