"""Agent API 的真实依赖注入与重启恢复测试。"""

import json
from io import BytesIO
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image

from auto_listing.services.input_upload_service import InputUploadService
from auto_listing.services.task_commit_service import TaskCommitService
from auto_listing.storage.artifact_store import ArtifactStore
from auto_listing.storage.session_asset_store import SessionAssetStore
from auto_listing.storage.sqlite_agent_session_repository import (
    SQLiteAgentSessionRepository,
)
from auto_listing.storage.sqlite_task_repository import SQLiteTaskRepository
from auto_listing.web.server import create_app
from auto_listing.domain.agent_run import AgentRun, AgentRunStatus
from auto_listing.domain.agent_session import (
    AgentMessage, AgentSession, AgentSessionStatus, PendingInteraction,
    PendingInteractionType, ProductContext, PublishPolicy,
)
from datetime import UTC, datetime
from types import SimpleNamespace

from auto_listing.domain.ai_workflows import RemoteRunStatus


def test_human_interaction_requires_matching_peer_task_and_resumes_agent(tmp_path: Path):
    """验证人工交互只能用匹配的同行任务恢复主图。"""
    session_repo = SQLiteAgentSessionRepository(tmp_path / "sessions.db")
    session_repo.save(AgentSession(session_id="SESSION-HUMAN",
        status=AgentSessionStatus.WAITING_FOR_USER, active_task_id="TASK-HUMAN",
        product_context=ProductContext(product_name="商品")))
    session_repo.save_interaction(PendingInteraction(
        interaction_id="human-browser-task-1", session_id="SESSION-HUMAN",
        type=PendingInteractionType.HUMAN_ACTION, reason_code="PEER_BROWSER_WAIT",
        message="请完成登录", options=[{"peer_task_id": "browser-task-1"}]))

    class Scheduler:
        """记录人工交互触发的主图调度。"""

        calls = []

        async def schedule_run(self, session_id, input_data):
            """记录恢复输入并返回固定 Run ID。"""
            self.calls.append((session_id, input_data))
            return "run-human-1"

    scheduler = Scheduler()
    client = TestClient(create_app(
        task_repository=SQLiteTaskRepository(tmp_path / "tasks.db"),
        agent_session_repository=session_repo,
        agent_run_scheduler=scheduler))
    uri = "/api/v2/agent/sessions/SESSION-HUMAN/interactions"
    assert client.get(uri).json()[0]["options"] == [{"peer_task_id": "browser-task-1"}]
    mismatch = client.post(uri + "/human-browser-task-1/resolve",
        json={"peer_task_id": "another-task"})
    assert mismatch.status_code == 409

    response = client.post(uri + "/human-browser-task-1/resolve",
        json={"peer_task_id": "browser-task-1"})
    assert response.status_code == 202
    assert response.json()["run_id"] == "run-human-1"
    assert scheduler.calls == [("SESSION-HUMAN", {
        "session_id": "SESSION-HUMAN", "user_instruction": "", "resume_human": True,
        "peer_task_id": "browser-task-1"})]
    assert client.get(uri).json() == []


def test_capabilities_distinguish_remote_completed_from_invalid_output(tmp_path: Path):
    """工作台必须把远端完成但缺少规范化结果显示为 INVALID。"""
    session_repo = SQLiteAgentSessionRepository(tmp_path / "sessions.db")
    session_repo.save(AgentSession(
        session_id="SESSION-CAPABILITIES",
        status=AgentSessionStatus.ERROR,
        active_task_id="TASK-CAPABILITIES",
        product_context=ProductContext(product_name="商品"),
    ))
    artifact_store = ArtifactStore(tmp_path / "output")
    artifact_store.write_json(
        "TASK-CAPABILITIES",
        "images/execution_attempts.v1.json",
        {
            "version": 1,
            "branch": "images",
            "max_attempts": 3,
            "attempts": [{
                "number": 1,
                "status": "COMPLETED",
                "started_at": datetime.now(UTC).isoformat(),
                "remote_id": "coze-1",
                "retry_of_remote_id": None,
                "error_message": None,
            }],
        },
    )
    artifact_store.write_json(
        "TASK-CAPABILITIES",
        "images/status.json",
        {"remote_id": "coze-1", "status": RemoteRunStatus.COMPLETED.value},
    )
    client = TestClient(create_app(
        task_repository=SQLiteTaskRepository(tmp_path / "tasks.db"),
        agent_session_repository=session_repo,
        settings=SimpleNamespace(resolved_output_dir=tmp_path / "output"),
    ))

    response = client.get("/api/v2/agent/sessions/SESSION-CAPABILITIES/capabilities")

    assert response.status_code == 200
    images = next(item for item in response.json()["capabilities"] if item["name"] == "images")
    assert images["technical_status"] == "COMPLETED"
    assert images["business_status"] == "INVALID"
    assert "远端执行完成" in images["detail"]
    assert images["remote_id"] == "coze-1"


def test_capabilities_mark_code_capabilities_success_when_agent_result_is_publishable(tmp_path: Path):
    """代码化标题和属性已有可发布结果时不能被旧 normalized 文件规则误判。"""
    session_repo = SQLiteAgentSessionRepository(tmp_path / "sessions.db")
    session_repo.save(AgentSession(
        session_id="SESSION-CODE-CAPABILITIES",
        status=AgentSessionStatus.WAITING_FOR_USER,
        active_task_id="TASK-CODE-CAPABILITIES",
        product_context=ProductContext(product_name="商品"),
    ))
    run = AgentRun(
        run_id="RUN-CODE-CAPABILITIES",
        session_id="SESSION-CODE-CAPABILITIES",
        status=AgentRunStatus.WAITING_USER,
        started_at=datetime.now(UTC),
        result={
            "title_result": {
                "execution_status": "COMPLETED",
                "business_status": "SUCCESS",
                "publishable": True,
            },
            "attribute_result": {
                "execution_status": "COMPLETED",
                "business_status": "SUCCESS",
                "publishable": True,
            },
        },
    )
    session_repo.save_agent_run(run)

    class Scheduler:
        """向能力状态接口提供指定 Run 仓储。"""

        def __init__(self, repository):
            """说明 __init__ 的职责。"""
            self.session_repo = repository

    client = TestClient(create_app(
        task_repository=SQLiteTaskRepository(tmp_path / "tasks.db"),
        agent_session_repository=session_repo,
        agent_run_scheduler=Scheduler(session_repo),
    ))

    response = client.get(
        "/api/v2/agent/sessions/SESSION-CODE-CAPABILITIES/capabilities"
        "?run_id=RUN-CODE-CAPABILITIES"
    )

    assert response.status_code == 200
    states = {item["name"]: item for item in response.json()["capabilities"]}
    assert states["title"]["technical_status"] == "COMPLETED"
    assert states["title"]["business_status"] == "SUCCESS"
    assert states["title"]["last_error"] is None
    assert states["attributes"]["business_status"] == "SUCCESS"


def test_confirmation_interaction_requires_yes_and_resumes_publish(tmp_path: Path):
    """发布确认必须明确回答后才携带确认标记恢复主图。"""
    session_repo = SQLiteAgentSessionRepository(tmp_path / "sessions.db")
    session_repo.save(AgentSession(
        session_id="SESSION-CONFIRM",
        status=AgentSessionStatus.WAITING_FOR_USER,
        active_task_id="TASK-CONFIRM",
        product_context=ProductContext(product_name="商品"),
    ))
    session_repo.save_interaction(PendingInteraction(
        interaction_id="confirm-publish",
        session_id="SESSION-CONFIRM",
        type=PendingInteractionType.CONFIRMATION,
        reason_code="PUBLISH_CONFIRMATION",
        message="确认发布商品？",
        options=[{"value": True, "label": "确认发布"}],
    ))

    class Scheduler:
        """说明 Scheduler 的职责。"""
        calls = []

        async def schedule_run(self, session_id, input_data):
            """记录发布确认恢复参数并返回固定 Run ID。"""
            self.calls.append((session_id, input_data))
            return "run-confirm-1"

    scheduler = Scheduler()
    client = TestClient(create_app(
        task_repository=SQLiteTaskRepository(tmp_path / "tasks.db"),
        agent_session_repository=session_repo,
        agent_run_scheduler=scheduler,
    ))
    uri = "/api/v2/agent/sessions/SESSION-CONFIRM/interactions/confirm-publish/resolve"

    rejected = client.post(uri, json={"confirmed": False})
    accepted = client.post(uri, json={"confirmed": True})

    assert rejected.status_code == 409
    assert accepted.status_code == 202
    assert scheduler.calls == [("SESSION-CONFIRM", {
        "session_id": "SESSION-CONFIRM",
        "user_instruction": "确认发布",
        "confirm_publish": True,
    })]


def _png_bytes(color: str) -> bytes:
    """执行 _png_bytes 对应的处理逻辑。"""
    stream = BytesIO()
    Image.new("RGB", (2, 2), color).save(stream, format="PNG")
    return stream.getvalue()


def _client(tmp_path: Path) -> TestClient:
    """执行 _client 对应的处理逻辑。"""
    session_repo = SQLiteAgentSessionRepository(tmp_path / "db/sessions.sqlite3")
    task_repo = SQLiteTaskRepository(tmp_path / "db/tasks.sqlite3")
    asset_store = SessionAssetStore(tmp_path / "session-assets")
    commit_service = TaskCommitService(
        session_repo=session_repo,
        task_repo=task_repo,
        artifact_store=ArtifactStore(tmp_path / "artifacts"),
        asset_store=asset_store,
        input_upload_service=InputUploadService(tmp_path / "inputs"),
    )
    return TestClient(
        create_app(
            task_repository=task_repo,
            agent_session_repository=session_repo,
            session_asset_store=asset_store,
            task_commit_service=commit_service,
        )
    )


def test_patch_draft_uses_revision_normalizes_fields_and_records_event(
    tmp_path: Path,
) -> None:
    """验证草稿 PATCH 使用 revision、规范化字段并记录事件。"""
    client = _client(tmp_path)
    client.post(
        "/api/v2/agent/sessions",
        json={"session_id": "SESSION-DRAFT"},
    )
    revision = client.get("/api/v2/agent/sessions/SESSION-DRAFT").json()["revision"]

    patched = client.patch(
        "/api/v2/agent/sessions/SESSION-DRAFT/draft",
        json={
            "revision": revision,
            "product_name": " 贝雷帽 ",
            "category_intent": " 成人帽 ",
            "sku_colors": ["黑色", "米色", "黑色"],
            "publish_policy": "DRAFT_ONLY",
            "album_name": " 秋冬帽子 ",
            "instruction": " 生成简洁标题 ",
        },
    )

    assert patched.status_code == 200
    body = patched.json()
    assert body["revision"] == revision + 1
    assert body["product_context"]["product_name"] == "贝雷帽"
    assert body["product_context"]["category_intent"] == "成人帽"
    assert body["product_context"]["sku_colors"] == ["黑色", "米色"]
    assert body["goal"]["publish_policy"] == PublishPolicy.DRAFT_ONLY.value
    assert body["goal"]["instruction"] == "生成简洁标题"
    assert body["album_name"] == "秋冬帽子"
    events = client.get("/api/v2/agent/sessions/SESSION-DRAFT/events").json()
    assert events[-1]["event_type"] == "SESSION_DRAFT_UPDATED"


def test_patch_draft_rejects_stale_revision_and_committed_session(
    tmp_path: Path,
) -> None:
    """验证草稿 PATCH 拒绝过期 revision 和已提交 Session。"""
    client = _client(tmp_path)
    client.post(
        "/api/v2/agent/sessions",
        json={
            "session_id": "SESSION-DRAFT-LOCKED",
            "product_name": "贝雷帽",
            "product_code": "BERET-001",
            "category_intent": "成人帽",
        },
    )

    stale = client.patch(
        "/api/v2/agent/sessions/SESSION-DRAFT-LOCKED/draft",
        json={"revision": 9, "product_name": "新名称"},
    )
    assert stale.status_code == 409

    for slot in ("main", "sku"):
        client.post(
            "/api/v2/agent/sessions/SESSION-DRAFT-LOCKED/assets",
            data={"slot": slot},
            files={"file": (f"{slot}.png", _png_bytes("blue"), "image/png")},
        )
    committed = client.post(
        "/api/v2/agent/sessions/SESSION-DRAFT-LOCKED/commit",
        json={"task_id": "TASK-DRAFT-LOCKED"},
    )
    assert committed.status_code == 201
    current = client.get(
        "/api/v2/agent/sessions/SESSION-DRAFT-LOCKED"
    ).json()
    locked = client.patch(
        "/api/v2/agent/sessions/SESSION-DRAFT-LOCKED/draft",
        json={"revision": current["revision"], "product_name": "新名称"},
    )
    assert locked.status_code == 409


def test_get_messages_is_stable_and_missing_session_is_404(tmp_path: Path) -> None:
    """验证消息顺序稳定且缺失 Session 返回 404。"""
    repository = SQLiteAgentSessionRepository(tmp_path / "sessions.db")
    repository.save(AgentSession(session_id="SESSION-MESSAGES"))
    created_at = datetime.now(UTC)
    repository.save_message(
        AgentMessage(
            message_id="msg-b",
            session_id="SESSION-MESSAGES",
            role="assistant",
            content="第二条",
            created_at=created_at,
        )
    )
    repository.save_message(
        AgentMessage(
            message_id="msg-a",
            session_id="SESSION-MESSAGES",
            role="user",
            content="第一条",
            created_at=created_at,
        )
    )
    client = TestClient(
        create_app(
            task_repository=SQLiteTaskRepository(tmp_path / "tasks.db"),
            agent_session_repository=repository,
        )
    )

    response = client.get("/api/v2/agent/sessions/SESSION-MESSAGES/messages")

    assert response.status_code == 200
    assert [item["message_id"] for item in response.json()] == ["msg-a", "msg-b"]
    assert client.get(
        "/api/v2/agent/sessions/SESSION-NOT-FOUND/messages"
    ).status_code == 404


def test_session_message_assets_commit_and_events_survive_restart(
    tmp_path: Path,
) -> None:
    """验证 test_session_message_assets_commit_and_events_survive_restart 对应的业务约束。"""
    client = _client(tmp_path)
    created = client.post(
        "/api/v2/agent/sessions",
        json={
            "session_id": "SESSION-001",
            "instruction": "创建测试商品",
            "product_name": "测试商品",
            "product_code": "TEST-001",
            "category_id": 123,
            "category_intent": "测试类目",
            "sku_colors": [" 红色 ", "蓝色", "红色"],
            "pricing_intent": "specification",
        },
    )
    assert created.status_code == 201

    message = client.post(
        "/api/v2/agent/sessions/SESSION-001/messages",
        json={"content": "使用测试相册", "role": "user"},
    )
    assert message.status_code == 200
    assert message.json()["message_id"]

    for slot, color in (("sku", "red"), ("main", "blue")):
        uploaded = client.post(
            "/api/v2/agent/sessions/SESSION-001/assets",
            data={"slot": slot},
            files={"file": (f"{slot}.png", _png_bytes(color), "image/png")},
        )
        assert uploaded.status_code == 201
    assert len(client.get("/api/v2/agent/sessions/SESSION-001/assets").json()) == 2

    committed = client.post(
        "/api/v2/agent/sessions/SESSION-001/commit",
        json={"task_id": "TASK-001", "album_name": "测试相册"},
    )
    assert committed.status_code == 201
    assert committed.json()["task_id"] == "TASK-001"
    assert committed.json()["intent_id"].startswith("intent_")

    restarted = _client(tmp_path)
    session = restarted.get("/api/v2/agent/sessions/SESSION-001")
    assert session.status_code == 200
    assert session.json()["active_task_id"] == "TASK-001"
    assert session.json()["product_context"]["sku_colors"] == ["红色", "蓝色"]
    snapshot = tmp_path / "inputs/TASK-001/input_snapshot.v2.json"
    assert json.loads(snapshot.read_text(encoding="utf-8"))["execution_input"]["sku_colors"] == [
        "红色",
        "蓝色",
    ]
    assert len(restarted.get("/api/v2/agent/sessions/SESSION-001/assets").json()) == 2
    events = restarted.get("/api/v2/agent/sessions/SESSION-001/events")
    assert events.status_code == 200
    assert {event["event_type"] for event in events.json()} >= {
        "SESSION_CREATED",
        "MESSAGE_ADDED",
        "ASSET_ADDED",
        "TASK_COMMITTED",
    }


def test_asset_delete_is_persistent(tmp_path: Path) -> None:
    """验证 test_asset_delete_is_persistent 对应的业务约束。"""
    client = _client(tmp_path)
    client.post(
        "/api/v2/agent/sessions",
        json={"session_id": "SESSION-DELETE"},
    )
    uploaded = client.post(
        "/api/v2/agent/sessions/SESSION-DELETE/assets",
        data={"slot": "sku"},
        files={"file": ("sku.png", _png_bytes("red"), "image/png")},
    )
    asset_id = uploaded.json()["asset_id"]

    response = client.delete(
        f"/api/v2/agent/sessions/SESSION-DELETE/assets/{asset_id}"
    )

    assert response.status_code == 204
    assert _client(tmp_path).get(
        "/api/v2/agent/sessions/SESSION-DELETE/assets"
    ).json() == []


def test_uploaded_asset_content_can_be_read_by_external_browser_service(
    tmp_path: Path,
) -> None:
    """本地自动化服务必须能通过云端同源 URL 下载已上传主图。"""
    client = _client(tmp_path)
    client.post(
        "/api/v2/agent/sessions",
        json={"session_id": "SESSION-ASSET-CONTENT"},
    )
    content = _png_bytes("blue")
    uploaded = client.post(
        "/api/v2/agent/sessions/SESSION-ASSET-CONTENT/assets",
        data={"slot": "main"},
        files={"file": ("main.png", content, "image/png")},
    )
    asset_id = uploaded.json()["asset_id"]

    response = client.get(
        f"/api/v2/agent/sessions/SESSION-ASSET-CONTENT/assets/{asset_id}/content"
    )

    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.content == content


def test_application_startup_runs_commit_and_scheduler_recovery(tmp_path: Path) -> None:
    """验证 test_application_startup_runs_commit_and_scheduler_recovery 对应的业务约束。"""
    calls: list[str] = []

    class CommitRecovery:
        """说明 CommitRecovery 的职责。"""
        async def recover_pending_intents(self):
            """执行 recover_pending_intents 对应的处理逻辑。"""
            calls.append("commit")
            return []

    class RunRecovery:
        """说明 RunRecovery 的职责。"""
        async def recover_runs(self):
            """执行 recover_runs 对应的处理逻辑。"""
            calls.append("runs")
            return []

    app = create_app(
        task_repository=SQLiteTaskRepository(tmp_path / "tasks.sqlite3"),
        task_commit_service=CommitRecovery(),
        agent_run_scheduler=RunRecovery(),
    )

    with TestClient(app) as client:
        assert client.get("/health").status_code == 200

    assert calls == ["commit", "runs"]


def test_committed_session_can_start_and_query_agent_run(tmp_path: Path) -> None:
    """已提交 Session 必须能通过 API 启动并查询主 Agent 运行。"""
    session_repo = SQLiteAgentSessionRepository(tmp_path / "db/sessions.sqlite3")
    task_repo = SQLiteTaskRepository(tmp_path / "db/tasks.sqlite3")
    asset_store = SessionAssetStore(tmp_path / "session-assets")
    commit_service = TaskCommitService(
        session_repo=session_repo,
        task_repo=task_repo,
        artifact_store=ArtifactStore(tmp_path / "artifacts"),
        asset_store=asset_store,
        input_upload_service=InputUploadService(tmp_path / "inputs"),
    )

    class Scheduler:
        """记录 API 传给主图调度器的运行输入。"""

        def __init__(self):
            """初始化空调用记录。"""
            self.calls = []

        async def recover_runs(self):
            """测试启动时无需恢复历史任务。"""
            return []

        async def schedule_run(self, session_id, input_data=None):
            """记录调度请求并返回稳定运行 ID。"""
            self.calls.append((session_id, input_data))
            return "run_SESSION-RUN_1"

        async def get_run_status(self, run_id):
            """返回可序列化的持久化运行状态。"""
            return AgentRun(
                run_id=run_id,
                session_id="SESSION-RUN",
                status=AgentRunStatus.RUNNING,
                started_at=datetime.now(UTC),
                input_data={"session_id": "SESSION-RUN"},
            )

    scheduler = Scheduler()
    app = create_app(
        task_repository=task_repo,
        agent_session_repository=session_repo,
        session_asset_store=asset_store,
        task_commit_service=commit_service,
        agent_run_scheduler=scheduler,
    )
    with TestClient(app) as client:
        client.post(
            "/api/v2/agent/sessions",
            json={
                "session_id": "SESSION-RUN",
                "product_name": "贝雷帽",
                "product_code": "贝雷帽",
                "category_id": 1829,
            },
        )
        client.post(
            "/api/v2/agent/sessions/SESSION-RUN/assets",
            data={"slot": "main"},
            files={"file": ("main.png", _png_bytes("blue"), "image/png")},
        )
        client.post(
            "/api/v2/agent/sessions/SESSION-RUN/assets",
            data={"slot": "sku"},
            files={"file": ("sku.png", _png_bytes("red"), "image/png")},
        )
        committed = client.post(
            "/api/v2/agent/sessions/SESSION-RUN/commit",
            json={"task_id": "TASK-RUN"},
        )
        assert committed.status_code == 201

        started = client.post(
            "/api/v2/agent/sessions/SESSION-RUN/runs",
            json={"user_instruction": "继续执行"},
        )
        status = client.get("/api/v2/agent/runs/run_SESSION-RUN_1")

    assert started.status_code == 202
    assert started.json()["run_id"] == "run_SESSION-RUN_1"
    assert scheduler.calls == [
        ("SESSION-RUN", {"session_id": "SESSION-RUN", "user_instruction": "继续执行"})
    ]
    assert status.status_code == 200
    assert status.json()["status"] == "RUNNING"
