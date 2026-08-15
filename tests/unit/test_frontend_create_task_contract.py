"""验证前端创建任务仅使用不可变输入快照。"""

from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_api_client_uploads_one_snapshot_with_two_video_slots() -> None:
    """API 必须用一个 PUT 上传全部参数和两个视频。"""
    source = (PROJECT_ROOT / "frontend/src/api/client.js").read_text(encoding="utf-8")

    assert "putTaskInputSnapshot" in source
    assert "input-snapshot" in source
    assert "main_video" in source
    assert "intro_video" in source
    assert "apiRequest('PUT'" in source


def test_create_page_does_not_split_task_creation_or_store_task_facts() -> None:
    """创建页不得先单独创建任务，也不得继续调用旧上传接口或任务本地存储。"""
    source = (PROJECT_ROOT / "frontend/src/pages/NewTask.js").read_text(encoding="utf-8")

    assert "API.putTaskInputSnapshot" in source
    assert "API.createTask" not in source
    assert "API.uploadInputs" not in source
    assert "TaskStorage" not in source
    assert "form.mainVideo" in source
    assert "form.introVideo" in source
