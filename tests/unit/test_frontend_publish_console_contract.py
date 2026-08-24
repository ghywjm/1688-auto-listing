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


def test_automatic_task_polls_until_publish_and_hides_manual_publish() -> None:
    """自动任务必须持续读取后端状态，并仅在手动策略下显示确认发布。"""
    assert "task.value?.auto_publish" in PAGE
    assert "TaskState" not in PAGE
    assert "RESULTS_READY" in PAGE
    assert "DRAFT_READY" in PAGE
    assert "task.value?.state === 'READY_FOR_PUBLISH' && !task.value?.auto_publish" in PAGE
    assert "task.product_url" in PAGE
    assert "系统会自动继续" in PAGE


def test_halted_automatic_task_stops_polling_but_keeps_manual_recovery() -> None:
    """自动熔断后必须停止定时轮询，但人工恢复仍可用。"""
    assert "if (!task.value || task.value.automation_halted) return false;" in PAGE
    assert "!task.value?.auto_publish || task.value?.automation_halted" in PAGE
    assert "API.preparePayload(taskId)" in PAGE


def test_draft_assets_use_real_backend_fields() -> None:
    """验证草稿资产展示使用后端真实字段。"""
    assert "imgs.main_images?.length" in PAGE
    assert "imgs.detail_images?.length" in PAGE
    assert "imgs.sku_images?.length" in PAGE
    assert "main_video_local_path" in PAGE
    assert "intro_video_local_path" in PAGE
    assert "Object.entries(task.value?.draft?.attributes" in PAGE
