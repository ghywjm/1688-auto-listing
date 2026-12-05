"""验证生产入口只暴露 Agent 主链和当前工作台。"""

from pathlib import Path

from fastapi.testclient import TestClient

from auto_listing.storage.sqlite_task_repository import SQLiteTaskRepository
from auto_listing.web.server import create_app


ROOT = Path(__file__).resolve().parents[2]


def test_backend_does_not_register_retired_workflow_routes(tmp_path: Path) -> None:
    """标题、属性和全流程旧入口不得继续出现在生产应用。"""
    app = create_app(
        task_repository=SQLiteTaskRepository(tmp_path / "tasks.sqlite3"),
    )
    paths: set[str] = set()
    for included in app.routes:
        router = getattr(included, "original_router", None)
        candidates = getattr(router, "routes", ()) if router is not None else (included,)
        paths.update(
            route.path
            for route in candidates
            if isinstance(getattr(route, "path", None), str)
        )

    retired = {
        "/api/jobs/{job_id}",
        "/api/jobs/{job_id}/prepare-payload",
        "/api/jobs/{job_id}/payload",
        "/api/jobs/{job_id}/validation",
        "/api/jobs/{job_id}/workflows/title/submit",
        "/api/jobs/{job_id}/workflows/title/refresh",
        "/api/jobs/{job_id}/workflows/images/submit",
        "/api/jobs/{job_id}/workflows/images/refresh",
        "/api/jobs/{job_id}/workflows/images/retry",
        "/api/v2/tasks/{task_id}/workflows/title/submit-from-directory",
        "/api/v2/tasks/{task_id}/workflows/images/submit-from-directory",
        "/api/v2/tasks/{task_id}/workflows/attributes/submit-from-directory",
        "/api/v2/tasks/{task_id}/workflows/attributes/submit",
        "/api/v2/tasks/{task_id}/workflows/attributes/refresh",
        "/api/v2/tasks/{task_id}/workflows/attributes/resume-human",
        "/api/v2/full-pipeline/submit",
        "/api/v2/full-pipeline/{task_id}/status",
        "/api/v2/inputs/upload",
        "/api/v2/tasks/{task_id}/input-snapshot",
        "/api/v2/tasks/{task_id}/workflows/refresh-all",
        "/api/v2/tasks/{task_id}/attribute-workflow/run",
    }

    assert retired.isdisjoint(paths)
    assert "/api/v2/agent/sessions" in paths
    assert "/api/v2/tasks/{task_id}" in paths


def test_retired_http_entrypoints_return_not_found(tmp_path: Path) -> None:
    """旧路径必须彻底下线，不能再以兼容别名或 503 形式暴露。"""
    app = create_app(
        task_repository=SQLiteTaskRepository(tmp_path / "tasks.sqlite3"),
    )

    with TestClient(app) as client:
        responses = (
            client.get("/api/jobs/OLD-1"),
            client.post("/api/v2/full-pipeline/submit"),
            client.post("/api/v2/inputs/upload"),
            client.post("/api/v2/tasks/OLD-1/workflows/refresh-all"),
            client.post("/api/v2/tasks/OLD-1/attribute-workflow/run"),
            client.post(
                "/api/v2/tasks/OLD-1/workflows/title/submit-from-directory"
            ),
        )

    assert [response.status_code for response in responses] == [404] * len(responses)


def test_retired_route_modules_and_frontend_tree_are_removed() -> None:
    """被淘汰的路由源码与第二套前端不能留在生产树中。"""
    retired_files = (
        "src/auto_listing/web/ai_routes.py",
        "src/auto_listing/web/attribute_workflow_routes.py",
        "src/auto_listing/web/directory_ai_routes.py",
        "src/auto_listing/web/full_pipeline_routes.py",
        "src/auto_listing/web/input_upload_routes.py",
        "frontend/src/pages",
        "frontend/public/sample-api.js",
        "frontend/public/sample-nav.js",
        "docs/ui-preview",
    )

    assert not [path for path in retired_files if (ROOT / path).exists()]


def test_production_bootstrap_does_not_read_retired_bailian_configuration() -> None:
    """标题和属性代码化后，生产装配不得再读取旧百炼应用凭证。"""
    bootstrap = (ROOT / "src/auto_listing/app.py").read_text(encoding="utf-8")

    assert "BailianAsyncClient" not in bootstrap
    assert "settings.bailian_api_key" not in bootstrap
    assert "settings.bailian_app_id" not in bootstrap
    assert "settings.bailian_attribute_api_key" not in bootstrap
    assert "settings.bailian_attribute_app_id" not in bootstrap


def test_frontend_router_has_one_production_page_set() -> None:
    """前端不得继续装配第二套 live 页面或 preview 别名。"""
    router = (ROOT / "frontend/src/router.js").read_text(encoding="utf-8")
    main = (ROOT / "frontend/src/main.js").read_text(encoding="utf-8")

    assert "/live/" not in router
    assert "/preview/" not in router
    assert "./pages/" not in main
    assert "./api/client.js" not in main
    assert "sampleTasks" not in main


def test_current_workbench_can_resolve_publish_confirmation() -> None:
    """移除旧详情页前，现用工作台必须能完成 Agent 发布确认。"""
    api = (ROOT / "frontend/src/api/client.js").read_text(encoding="utf-8")
    page = (ROOT / "frontend/src/components/ListingReview.vue").read_text(encoding="utf-8")
    review = (ROOT / "frontend/src/composables/useListingReview.js").read_text(encoding="utf-8")

    assert "getInteractions" in api
    assert "resolveInteraction" in api
    assert '我已审阅当前版本的商品资料' in page
    assert 'canPublish && !confirm' in page
    assert '/publish' in review and 'payload_sha256' in review


def test_current_create_page_only_uses_session_assistant_api() -> None:
    """助手只能进入 Agent Session 主链，不能重新引入已删除的作业接口。"""
    api = (ROOT / "frontend/src/api/client.js").read_text(encoding="utf-8")
    page = (ROOT / "frontend/src/composables/useCreateDraft.js").read_text(encoding="utf-8")

    for endpoint in (
        "/api/v2/agent/sessions",
        "/assistant/turns",
        "/assistant/actions/",
    ):
        assert endpoint in api
    for obsolete in ("/api/jobs/", "full-pipeline", "submit-from-directory"):
        assert obsolete not in api
        assert obsolete not in page
