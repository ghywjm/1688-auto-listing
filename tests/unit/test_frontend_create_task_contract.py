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
    assert "auto_publish" in source
    assert "shop_id" in source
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
    assert "form.shopId" in source


def test_create_page_delegates_all_workflow_submission_to_backend() -> None:
    """创建页只提交快照和发布策略，不再直接调用三路工作流。"""
    source = (PROJECT_ROOT / "frontend/src/pages/NewTask.js").read_text(encoding="utf-8")

    assert "autoPublish: true" in source
    assert "autoPublish: form.autoPublish" in source
    assert "Promise.all" not in source
    assert "API.submitTitleFromDirectory" not in source
    assert "API.submitImagesFromDirectory" not in source
    assert "API.submitAttributesFromDirectory" not in source
    assert "goToTask();" in source


def test_create_page_keeps_publish_toggle_in_fixed_action_bar() -> None:
    """自动发布开关必须在固定操作栏中可见，且组件已注册。"""
    source = (PROJECT_ROOT / "frontend/src/pages/NewTask.js").read_text(encoding="utf-8")
    main_source = (PROJECT_ROOT / "frontend/src/main.js").read_text(encoding="utf-8")

    action_bar_start = source.index("<!-- 底部操作栏 -->")
    assert source.count("<el-switch") == 1
    assert source.index("<el-switch") > action_bar_start
    assert "创建后自动执行并正式发布" in source
    assert "发布前等待人工确认" in source
    assert "ElSwitch," in main_source
