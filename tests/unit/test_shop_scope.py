"""验证店铺归属在 HTTP 入口、仓储筛选和提交前保持一致。"""

from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from auto_listing.domain.agent_run import AgentRun, AgentRunStatus
from auto_listing.domain.agent_session import AgentSession
from auto_listing.domain.listing_shop import ListingShop
from auto_listing.domain.retention import TaskRetentionPolicy
from auto_listing.services.agent_run_scheduler import AgentRunScheduler
from auto_listing.services.input_upload_service import InputUploadService
from auto_listing.services.task_cleanup_service import TaskCleanupService
from auto_listing.services.task_commit_service import TaskCommitService
from auto_listing.storage.artifact_store import ArtifactStore
from auto_listing.storage.listing_shops import ListingShopNotFoundError
from auto_listing.storage.session_asset_store import SessionAssetStore
from auto_listing.storage.sqlite_agent_session_repository import SQLiteAgentSessionRepository
from auto_listing.storage.sqlite_task_repository import SQLiteTaskRepository
from auto_listing.web.server import create_app


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    """使用独立临时仓储和三种店铺状态构建测试工作台。"""
    def get_shop(shop_id: str) -> ListingShop:
        """模拟生产店铺目录的查找规则。"""
        if shop_id not in {"jumiao", "second", "disabled"}:
            raise ListingShopNotFoundError(shop_id)
        return ListingShop(shop_id=shop_id, shop_name=shop_id, is_active=shop_id != "disabled")

    tasks = SQLiteTaskRepository(
        tmp_path / "tasks.db",
        retention_policy=TaskRetentionPolicy(active_ttl=timedelta(days=1)),
        clock=lambda: datetime.now(UTC) - timedelta(days=2),
    )
    sessions = SQLiteAgentSessionRepository(tmp_path / "sessions.db")
    artifacts = ArtifactStore(tmp_path / "output")
    assets = SessionAssetStore(tmp_path / "assets")
    app = create_app(
        task_repository=tasks,
        task_cleanup_service=TaskCleanupService(tasks, artifacts),
        agent_session_repository=sessions,
        agent_run_scheduler=AgentRunScheduler(sessions),
        session_asset_store=assets,
        task_commit_service=TaskCommitService(
            sessions, tasks, artifacts, assets, InputUploadService(tmp_path / "inputs")
        ),
    )
    app.state.listing_shop_service = SimpleNamespace(get_shop=get_shop)
    return TestClient(app)


def test_shop_selection_controls_task_creation_pagination_and_detail(client: TestClient):
    """切店后分页总数、详情与写入均限制到当前店铺。"""
    default = client.post("/api/v2/tasks", json={"task_id": "TASK-1"})
    assert default.json()["shop_id"] == "jumiao"
    other = client.post("/api/v2/tasks?shop_id=second", json={"task_id": "TASK-2"})
    assert other.json()["shop_id"] == "second"
    assert client.get("/api/v2/tasks").json()["total"] == 1
    listed = client.get("/api/v2/tasks?shop_id=second&page_size=1").json()
    assert listed["shop_id"] == "second"
    assert listed["total"] == listed["total_pages"] == 1
    assert [(row["task_id"], row["shop_id"]) for row in listed["items"]] == [("TASK-2", "second")]
    assert client.get("/api/v2/tasks/TASK-2?shop_id=second").json()["shop_id"] == "second"
    assert client.get("/api/v2/tasks/TASK-2").status_code == 404
    assert client.get("/api/v2/tasks/TASK-2/events").status_code == 404
    assert client.get("/api/v2/tasks?shop_id=missing").status_code == 404
    assert client.get("/api/v2/tasks?shop_id=disabled").status_code == 409
    assert (
        client.post(
            "/api/v2/tasks?shop_id=second", json={"task_id": "T3", "shop_id": "jumiao"}
        ).status_code
        == 409
    )


def test_scope_is_checked_before_review_and_shop_workflow(client: TestClient):
    """归属校验应在访问工作流或执行发布之前完成。"""
    selected = []

    def factory(shop_id):
        """记录平台工作流实际使用的店铺，不连接真实平台。"""
        selected.append(shop_id)
        return SimpleNamespace(
            listing_review_service=SimpleNamespace(
                artifacts=SimpleNamespace(exists=lambda *_: False)
            ),
            publish_workflow=SimpleNamespace(publish=lambda *_: {"shop_id": shop_id}),
        )

    client.app.state.shop_runtime_factory = factory
    client.app.state.task_repository.create("TASK", shop_id="second")
    api = "/api/v2/tasks/TASK/publish"
    assert client.post(api, json={"confirmation": "TASK"}).status_code == 404
    assert selected == []
    published = client.post(api + "?shop_id=second", json={"confirmation": "TASK"})
    assert published.json() == {"shop_id": "second"}
    assert selected == ["second"]


def test_bulk_cleanup_and_manual_delete_cannot_touch_another_shop(client: TestClient):
    """验证清理预览和实际删除受同一店铺范围限制。"""
    tasks = client.app.state.task_repository
    tasks.create("A", shop_id="jumiao")
    tasks.create("B", shop_id="second")
    cleanup = "/api/v2/maintenance/cleanup?shop_id=second"
    preview = client.post(cleanup, json={"limit": 1}).json()
    assert preview["shop_id"] == "second"
    assert preview["candidate_task_ids"] == ["B"]
    assert (
        client.request(
            "DELETE",
            "/api/v2/tasks/A?shop_id=second",
            json={"confirmation": "A", "expected_revision": 0},
        ).status_code
        == 404
    )
    assert not tasks.delete_expired("A", datetime.now(UTC), shop_id="second")
    confirmed = {"dry_run": False, "confirmation": "DELETE_EXPIRED_TASKS"}
    assert client.post(cleanup, json={**confirmed, "shop_id": "jumiao"}).status_code == 409
    assert client.post(cleanup, json=confirmed).json()["deleted_task_ids"] == ["B"]
    assert tasks.load("A").shop_id == "jumiao"


def test_sessions_and_runs_are_scoped_before_read_or_write(client: TestClient):
    """运行和会话的所有入口均不能跨店读写。"""
    sessions = client.app.state.agent_session_repository
    sessions.save(AgentSession(session_id="S2", shop_id="second"))
    sessions.save_agent_run(
        AgentRun(
            run_id="R2",
            session_id="S2",
            status=AgentRunStatus.PENDING,
            started_at=datetime.now(UTC),
        )
    )
    api = "/api/v2/agent/sessions/S2"
    assert client.get(api).status_code == 404
    assert client.post(api + "/messages", json={"content": "其他店铺"}).status_code == 404
    assert client.delete(api).status_code == 404
    assert client.get(api + "/messages?shop_id=second").json() == []
    assert client.get("/api/v2/agent/runs/R2").status_code == 404
    assert client.get("/api/v2/agent/runs/R2?shop_id=second").json()["session_id"] == "S2"
    assert client.get("/api/v2/agent/runs/missing?shop_id=second").status_code == 404


def test_session_commit_preserves_shop_and_rejects_cross_shop_task_id(
    client: TestClient, tmp_path: Path
):
    """跨店提交不会写入文件，正常提交保留会话店铺。"""
    client.app.state.task_repository.create("TASK-1", shop_id="jumiao")
    body = {"session_id": "S2", "product_code": "SKU2", "product_name": "测试商品"}
    base = "/api/v2/agent/sessions"
    selected = "?shop_id=second"
    assert client.post(base + selected, json={**body, "shop_id": "jumiao"}).status_code == 409
    assert client.post(base + selected, json=body).json()["shop_id"] == "second"
    assert client.get(base + "/S2" + selected).json()["shop_id"] == "second"
    commit = base + "/S2/commit" + selected
    rejected = client.post(commit, json={"task_id": "TASK-1"})
    assert rejected.status_code == 409
    assert "其他店铺" in rejected.json()["detail"]
    assert not (tmp_path / "inputs" / "TASK-1").exists()
    image = BytesIO()
    Image.new("RGB", (2, 2), "red").save(image, format="PNG")
    for slot in ("sku", "main"):
        response = client.post(
            base + "/S2/assets" + selected,
            data={"slot": slot},
            files={"file": (f"{slot}.png", image.getvalue(), "image/png")},
        )
        assert response.status_code == 201
    success = client.post(commit, json={"task_id": "TASK-2"})
    assert success.status_code == 201, success.text
    assert success.json()["shop_id"] == "second"
    assert client.get("/api/v2/tasks/TASK-2" + selected).json()["session_id"] == "S2"
    assert client.post(commit, json={"task_id": "TASK-2"}).status_code == 409


def test_legacy_mode_keeps_unfiltered_history(client: TestClient):
    """原单店模式保持既有历史记录的可见范围。"""
    client.app.state.listing_shop_service = None
    client.app.state.task_repository.create("HISTORY", shop_id="second")
    client.app.state.task_repository.create("DEFAULT")
    assert client.get("/api/v2/tasks").json()["total"] == 2
    assert client.get("/api/v2/tasks/HISTORY").status_code == 200
