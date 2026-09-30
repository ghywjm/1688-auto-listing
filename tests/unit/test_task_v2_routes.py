"""验证新流水线 v2 任务与清理 API。"""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from auto_listing.domain.errors import AssetValidationError, DraftNotFoundError
from auto_listing.domain.ai_workflows import RemoteRunResult, RemoteRunStatus
from auto_listing.domain.draft import ProductDraft
from auto_listing.domain.retention import TaskRetentionPolicy
from auto_listing.domain.payload import PayloadValidationIssue, PublishPayload
from auto_listing.orchestration.attribute_pipeline_service import AttributePipelineService
from auto_listing.services.task_cleanup_service import TaskCleanupService
from auto_listing.services.workflow_execution_budget import WorkflowExecutionBudget
from auto_listing.storage.artifact_store import ArtifactStore
from auto_listing.storage.draft_store import DraftStore
from auto_listing.storage.sqlite_task_repository import SQLiteTaskRepository
from auto_listing.domain.task import TaskState
from auto_listing.domain.agent_run import AgentRun, AgentRunStatus
from auto_listing.domain.agent_session import AgentSession, AgentSessionStatus, ProductContext
from auto_listing.storage.sqlite_agent_session_repository import SQLiteAgentSessionRepository
from auto_listing.web.server import create_app
from tests.unit.test_attribute_pipeline_service import (
    FakeAttributeGateway,
    _workflow_input,
)


class FakePayloadWorkflow:
    """返回固定发布参数。"""

    def prepare(self, task_id: str) -> PublishPayload:
        """返回与任务无关的最小发布参数。"""
        return PublishPayload(cat_id=1829, scene="popular", data_body={"task_id": task_id})

    def get_payload(self, task_id: str) -> PublishPayload:
        """返回已经生成的固定发布参数。"""
        return self.prepare(task_id)

    def get_validation(self, task_id: str) -> list[PayloadValidationIssue]:
        """返回可验证任务透传的固定校验结果。"""
        return [
            PayloadValidationIssue(
                code="TEST",
                field="data_body",
                message=f"任务 {task_id} 的测试问题",
                severity="warning",
            )
        ]


class MissingPayloadWorkflow(FakePayloadWorkflow):
    """模拟任务存在但尚未生成最终发布参数。"""

    def get_payload(self, task_id: str) -> PublishPayload:
        """模拟底层固定产物文件尚不存在。"""
        raise FileNotFoundError(f"{task_id}/publish_payload.json")


class EmptyValidationWorkflow(FakePayloadWorkflow):
    """模拟尚未运行或没有发现问题的校验结果。"""

    def get_validation(self, task_id: str) -> list[PayloadValidationIssue]:
        """返回与 UploadStore 相同的空列表语义。"""
        return []


class InvalidAssetWorkflow(FakePayloadWorkflow):
    """模拟发布参数准备前发现图片资产不合格。"""

    def prepare(self, task_id: str) -> PublishPayload:
        """阻断不合格图片进入发布参数。"""
        raise AssetValidationError(f"任务 {task_id} 的主图不合格")


class CountingInvalidAssetWorkflow(InvalidAssetWorkflow):
    """记录熔断后的手动恢复次数。"""

    def __init__(self) -> None:
        """初始化调用记录。"""
        self.calls: list[str] = []

    def prepare(self, task_id: str) -> PublishPayload:
        """记录调用后继续返回稳定的资产校验失败。"""
        self.calls.append(task_id)
        return super().prepare(task_id)


class MissingDraftWorkflow(FakePayloadWorkflow):
    """模拟任务已创建但属性工作流尚未生成内部草稿。"""

    def prepare(self, task_id: str) -> PublishPayload:
        """阻止没有草稿的任务准备发布参数。"""
        raise DraftNotFoundError(f"任务 {task_id} 尚未初始化商品草稿")


class FakePublishWorkflow:
    """返回固定发布结果并保留确认词。"""

    def publish(self, task_id: str, confirmation: str) -> dict[str, object]:
        """返回可断言的任务与确认词。"""
        return {"task_id": task_id, "confirmation": confirmation, "item_id": "123"}


def test_task_detail_uses_code_capability_results_for_workflow_status(tmp_path: Path):
    """任务详情必须把 Agent Run 的标题和属性结果同步给前端工作流状态。"""
    task_repo = SQLiteTaskRepository(tmp_path / "tasks.db")
    task_repo.create("TASK-CODE-STATUS", auto_publish=False)
    session_repo = SQLiteAgentSessionRepository(tmp_path / "sessions.db")
    session_repo.save(AgentSession(
        session_id="SESSION-CODE-STATUS",
        status=AgentSessionStatus.WAITING_FOR_USER,
        active_task_id="TASK-CODE-STATUS",
        product_context=ProductContext(product_name="商品"),
    ))
    session_repo.save_agent_run(AgentRun(
        run_id="RUN-CODE-STATUS",
        session_id="SESSION-CODE-STATUS",
        status=AgentRunStatus.WAITING_USER,
        started_at=datetime.now(UTC),
        result={
            "title_result": {"execution_status": "COMPLETED", "publishable": True},
            "attribute_result": {"execution_status": "COMPLETED", "publishable": True},
        },
    ))

    class Scheduler:
        """说明 Scheduler 的职责。"""
        def __init__(self, repository):
            """说明 __init__ 的职责。"""
            self.session_repo = repository

    client = TestClient(create_app(
        task_repository=task_repo,
        agent_session_repository=session_repo,
        agent_run_scheduler=Scheduler(session_repo),
        settings=SimpleNamespace(resolved_output_dir=tmp_path / "output"),
    ))

    response = client.get("/api/v2/tasks/TASK-CODE-STATUS")

    assert response.status_code == 200
    workflows = response.json()["workflows"]
    assert workflows["title"]["status"] == "COMPLETED"
    assert workflows["attributes"]["status"] == "COMPLETED"
    assert response.json()["session_id"] == "SESSION-CODE-STATUS"
    assert response.json()["run_id"] == "RUN-CODE-STATUS"

    list_item = client.get("/api/v2/tasks").json()["items"][0]
    assert list_item["session_id"] == "SESSION-CODE-STATUS"
    assert list_item["run_id"] == "RUN-CODE-STATUS"
    assert response.json()["session_id"] == "SESSION-CODE-STATUS"
    assert response.json()["run_id"] == "RUN-CODE-STATUS"

    list_item = client.get("/api/v2/tasks").json()["items"][0]
    assert list_item["session_id"] == "SESSION-CODE-STATUS"
    assert list_item["run_id"] == "RUN-CODE-STATUS"
    assert response.json()["session_id"] == "SESSION-CODE-STATUS"
    assert response.json()["run_id"] == "RUN-CODE-STATUS"

    list_item = client.get("/api/v2/tasks").json()["items"][0]
    assert list_item["session_id"] == "SESSION-CODE-STATUS"
    assert list_item["run_id"] == "RUN-CODE-STATUS"


class FakeDraftVideoWorkflow:
    """记录视频来源写入请求并返回固定草稿。"""

    def __init__(self, draft: ProductDraft) -> None:
        """保存固定草稿并初始化调用记录。"""
        self.draft = draft
        self.calls: list[tuple[str, str | None, str | None, str | None, str | None]] = []

    def set_videos(
        self,
        job_id: str,
        *,
        main_video_url: str | None,
        main_video_local_path: str | None,
        intro_video_url: str | None,
        intro_video_local_path: str | None,
    ) -> ProductDraft:
        """记录本次写入请求并返回固定草稿。"""
        self.calls.append(
            (job_id, main_video_url, main_video_local_path, intro_video_url, intro_video_local_path)
        )
        return self.draft


class FakeDraftAssemblyWorkflow:
    """记录 V2 草稿汇合请求。"""

    def __init__(self, draft: ProductDraft) -> None:
        """保存固定草稿并初始化调用记录。"""
        self.draft = draft
        self.calls: list[tuple[str, str | None]] = []

    def assemble(
        self,
        job_id: str,
        *,
        operations_profile_id: str | None = None,
    ) -> ProductDraft:
        """记录 profile 请求并返回固定草稿。"""
        self.calls.append((job_id, operations_profile_id))
        return self.draft


def _client(
    tmp_path: Path,
    *,
    with_attribute_pipeline: bool = False,
    with_publish_workflows: bool = False,
) -> TestClient:
    """创建已注入 v2 仓储和清理服务的测试客户端。"""
    repository = SQLiteTaskRepository(
        tmp_path / ".state/tasks.sqlite3",
        retention_policy=TaskRetentionPolicy(active_ttl=timedelta(days=7)),
    )
    cleanup = TaskCleanupService(repository, ArtifactStore(tmp_path))
    attribute_pipeline = (
        AttributePipelineService(
            repository,
            DraftStore(tmp_path),
            ArtifactStore(tmp_path),
            FakeAttributeGateway(),
        )
        if with_attribute_pipeline
        else None
    )
    return TestClient(
        create_app(
            task_repository=repository,
            task_cleanup_service=cleanup,
            attribute_pipeline_service=attribute_pipeline,
            payload_workflow=FakePayloadWorkflow() if with_publish_workflows else None,
            publish_workflow=FakePublishWorkflow() if with_publish_workflows else None,
        )
    )


def test_v2_task_api_creates_reads_and_lists_events(tmp_path: Path) -> None:
    """v2 接口只暴露结构化任务，不依赖旧目录任务模型。"""
    client = _client(tmp_path)

    created = client.post("/api/v2/tasks", json={"task_id": "TASK-1"})
    loaded = client.get("/api/v2/tasks/TASK-1")
    events = client.get("/api/v2/tasks/TASK-1/events")

    assert created.status_code == 201
    assert created.json()["state"] == "CREATED"
    assert created.json()["auto_publish"] is True
    assert created.json()["retention_until"] is not None
    assert loaded.json()["task_id"] == "TASK-1"
    assert loaded.json()["product_url"] is None
    assert loaded.json()["automation_failure_count"] == 0
    assert loaded.json()["automation_halted"] is False
    assert [event["to_state"] for event in events.json()] == ["CREATED"]


def test_v2_task_detail_returns_published_product_url(tmp_path: Path) -> None:
    """已发布任务必须由后端返回可直接跳转的商品链接。"""
    client = _client(tmp_path)
    repository = client.app.state.task_repository
    task = repository.create("TASK-PUBLISHED")
    for state in (
        TaskState.CONTEXT_READY,
        TaskState.WORKFLOWS_RUNNING,
        TaskState.RESULTS_READY,
        TaskState.DRAFT_READY,
        TaskState.ASSET_PREPARING,
        TaskState.READY_FOR_PUBLISH,
        TaskState.PUBLISHING,
        TaskState.PUBLISHED,
    ):
        task = repository.save(
            task.model_copy(
                update={
                    "state": state,
                    "published_item_id": "123456" if state is TaskState.PUBLISHED else None,
                }
            ),
            expected_revision=task.revision,
        )

    response = client.get("/api/v2/tasks/TASK-PUBLISHED")

    assert response.status_code == 200
    assert response.json()["published_item_id"] == "123456"
    assert response.json()["product_url"] == "https://detail.1688.com/offer/123456.html"


def test_v2_partial_draft_route_saves_manual_title_and_attributes(tmp_path: Path) -> None:
    """结果汇合阶段允许运营保存标题和属性人工修改。"""
    from auto_listing.domain.draft import DraftAttribute, DraftCategory, create_product_draft

    repository = SQLiteTaskRepository(tmp_path / ".state/tasks.sqlite3")
    task = repository.create("TASK-EDIT")
    for state in (TaskState.CONTEXT_READY, TaskState.WORKFLOWS_RUNNING, TaskState.RESULTS_READY):
        task = repository.save(
            task.model_copy(update={"state": state}),
            expected_revision=task.revision,
        )
    DraftStore(tmp_path).create(
        create_product_draft(
            "TASK-EDIT",
            DraftCategory(category_id=1, name="类目", scene="popular", schema_hash="a" * 64),
            attributes={
                "p-1": DraftAttribute(
                    name="p-1", property_id=1, label="材质", ui_type="input",
                    field_type="string", required=True,
                )
            },
            confirmed=False,
        )
    )
    client = TestClient(create_app(
        task_repository=repository,
        settings=SimpleNamespace(resolved_output_dir=tmp_path),
    ))

    response = client.patch(
        "/api/v2/tasks/TASK-EDIT/draft",
        json={"expected_revision": 0, "selected_title": "人工标题", "attributes": {"p-1": "棉"}},
    )

    assert response.status_code == 200
    assert response.json()["selected_title"] == "人工标题"
    assert response.json()["attributes"]["p-1"]["text"] == "棉"
    assert response.json()["revision"] == 1


def test_v2_task_api_can_create_manual_publish_task(tmp_path: Path) -> None:
    """创建接口必须把按任务选择的手动发布策略持久化。"""
    client = _client(tmp_path)

    response = client.post(
        "/api/v2/tasks",
        json={"task_id": "TASK-MANUAL", "auto_publish": False},
    )

    assert response.status_code == 201
    assert response.json()["auto_publish"] is False


def test_v2_lists_server_tasks_with_filters_pagination_and_workflow_budget(
    tmp_path: Path,
) -> None:
    """任务列表必须来自 SQLite，并附带三路持久化执行摘要。"""
    repository = SQLiteTaskRepository(tmp_path / ".state/tasks.sqlite3")
    first = repository.create("TASK-A")
    repository.create("OTHER")
    repository.save(
        first.model_copy(update={"state": TaskState.CONTEXT_READY}),
        expected_revision=first.revision,
    )
    output_dir = tmp_path / "output"
    budget = WorkflowExecutionBudget(ArtifactStore(output_dir))
    budget.reserve("TASK-A", "title")
    budget.mark_result(
        "TASK-A",
        "title",
        RemoteRunResult(
            remote_id="title-1",
            status=RemoteRunStatus.RUNNING,
            raw_response={},
        ),
    )
    client = TestClient(
        create_app(
            task_repository=repository,
            settings=SimpleNamespace(resolved_output_dir=output_dir),
        )
    )

    response = client.get(
        "/api/v2/tasks",
        params={"task_id": "task", "state": "CONTEXT_READY", "page_size": 1},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert body["page"] == 1
    assert body["page_size"] == 1
    assert body["items"][0]["task_id"] == "TASK-A"
    assert body["items"][0]["workflows"]["title"] == {
        "status": "RUNNING",
        "remote_id": "title-1",
        "attempts_used": 1,
        "remaining_attempts": 2,
        "max_attempts": 3,
        "last_error": None,
    }
    assert body["items"][0]["workflows"]["images"]["status"] == "NOT_STARTED"
    assert body["items"][0]["workflows"]["attributes"]["attempts_used"] == 0


def test_v2_task_detail_contains_same_three_workflow_summaries(tmp_path: Path) -> None:
    """任务详情应与列表复用三路执行摘要，避免前端自行猜测次数。"""
    repository = SQLiteTaskRepository(tmp_path / ".state/tasks.sqlite3")
    repository.create("TASK-A")
    output_dir = tmp_path / "output"
    budget = WorkflowExecutionBudget(ArtifactStore(output_dir))
    budget.reserve("TASK-A", "attributes")
    budget.mark_result(
        "TASK-A",
        "attributes",
        RemoteRunResult(
            remote_id="attr-1",
            status=RemoteRunStatus.FAILED,
            raw_response={},
            error_message="属性节点失败",
        ),
    )
    client = TestClient(
        create_app(
            task_repository=repository,
            settings=SimpleNamespace(resolved_output_dir=output_dir),
        )
    )

    response = client.get("/api/v2/tasks/TASK-A")

    assert response.status_code == 200
    summary = response.json()["workflows"]["attributes"]
    assert summary["status"] == "FAILED"
    assert summary["remaining_attempts"] == 2
    assert summary["last_error"] == "属性节点失败"


def test_v2_assemble_draft_route_delegates_profile_request(tmp_path: Path) -> None:
    """新汇合接口应传递可选运营 profile 并返回 V2 草稿。"""
    from tests.unit.test_attribute_result_v2_assembler import _assemble

    repository = SQLiteTaskRepository(tmp_path / ".state/tasks.sqlite3")
    repository.create("TASK-1")
    workflow = FakeDraftAssemblyWorkflow(_assemble())
    client = TestClient(
        create_app(
            task_repository=repository,
            draft_assembly_workflow=workflow,
        )
    )

    response = client.post(
        "/api/v2/tasks/TASK-1/assemble-draft",
        json={"operations_profile_id": "ERASER-ZJ"},
    )

    assert response.status_code == 200
    assert response.json()["pricing"]["mode"] == "quantity"
    assert workflow.calls == [("TASK-1", "ERASER-ZJ")]


def test_v2_set_task_videos_route_delegates_url_source(tmp_path: Path) -> None:
    """设置主图视频来源接口应把 URL 输入原样转发给写入工作流。"""
    from tests.unit.test_attribute_result_v2_assembler import _assemble

    repository = SQLiteTaskRepository(tmp_path / ".state/tasks.sqlite3")
    repository.create("TASK-1")
    workflow = FakeDraftVideoWorkflow(_assemble())
    client = TestClient(
        create_app(
            task_repository=repository,
            draft_video_workflow=workflow,
        )
    )

    response = client.post(
        "/api/v2/tasks/TASK-1/videos",
        json={"main_video_url": "https://example.com/main.mp4"},
    )

    assert response.status_code == 200
    assert workflow.calls == [("TASK-1", "https://example.com/main.mp4", None, None, None)]


def test_v2_set_task_videos_route_rejects_both_sources(tmp_path: Path) -> None:
    """同时提供 URL 和本地路径必须在请求校验阶段被拒绝。"""
    client = _client(tmp_path)
    client.post("/api/v2/tasks", json={"task_id": "TASK-1"})

    response = client.post(
        "/api/v2/tasks/TASK-1/videos",
        json={
            "main_video_url": "https://example.com/main.mp4",
            "main_video_local_path": "videos/main.mp4",
        },
    )

    assert response.status_code == 422


def test_v2_set_task_videos_route_reports_missing_configuration(tmp_path: Path) -> None:
    """未装配草稿视频工作流时必须明确返回 503，而不是内部错误。"""
    client = _client(tmp_path)
    client.post("/api/v2/tasks", json={"task_id": "TASK-1"})

    response = client.post(
        "/api/v2/tasks/TASK-1/videos",
        json={"main_video_local_path": "videos/main.mp4"},
    )

    assert response.status_code == 503


def test_v2_set_task_videos_route_accepts_intro_video_url(tmp_path: Path) -> None:
    """设置介绍视频来源接口应把 URL 输入原样转发给写入工作流。"""
    from tests.unit.test_attribute_result_v2_assembler import _assemble

    repository = SQLiteTaskRepository(tmp_path / ".state/tasks.sqlite3")
    repository.create("TASK-1")
    workflow = FakeDraftVideoWorkflow(_assemble())
    client = TestClient(
        create_app(
            task_repository=repository,
            draft_video_workflow=workflow,
        )
    )

    response = client.post(
        "/api/v2/tasks/TASK-1/videos",
        json={"intro_video_url": "https://example.com/intro.mp4"},
    )

    assert response.status_code == 200
    assert workflow.calls == [("TASK-1", None, None, "https://example.com/intro.mp4", None)]


def test_v2_set_task_videos_route_accepts_both_main_and_intro(tmp_path: Path) -> None:
    """可以同时设置主图视频和介绍视频。"""
    from tests.unit.test_attribute_result_v2_assembler import _assemble

    repository = SQLiteTaskRepository(tmp_path / ".state/tasks.sqlite3")
    repository.create("TASK-1")
    workflow = FakeDraftVideoWorkflow(_assemble())
    client = TestClient(
        create_app(
            task_repository=repository,
            draft_video_workflow=workflow,
        )
    )

    response = client.post(
        "/api/v2/tasks/TASK-1/videos",
        json={
            "main_video_url": "https://example.com/main.mp4",
            "intro_video_url": "https://example.com/intro.mp4",
        },
    )

    assert response.status_code == 200
    assert workflow.calls == [
        ("TASK-1", "https://example.com/main.mp4", None, "https://example.com/intro.mp4", None)
    ]


def test_v2_set_task_videos_route_rejects_intro_both_sources(tmp_path: Path) -> None:
    """介绍视频同时提供 URL 和本地路径必须在请求校验阶段被拒绝。"""
    client = _client(tmp_path)
    client.post("/api/v2/tasks", json={"task_id": "TASK-1"})

    response = client.post(
        "/api/v2/tasks/TASK-1/videos",
        json={
            "intro_video_url": "https://example.com/intro.mp4",
            "intro_video_local_path": "videos/intro.mp4",
        },
    )

    assert response.status_code == 422


def test_v2_set_task_videos_route_rejects_no_video_source(tmp_path: Path) -> None:
    """未提供任何视频来源必须在请求校验阶段被拒绝。"""
    client = _client(tmp_path)
    client.post("/api/v2/tasks", json={"task_id": "TASK-1"})

    response = client.post(
        "/api/v2/tasks/TASK-1/videos",
        json={},
    )

    assert response.status_code == 422


def test_v2_cleanup_requires_explicit_confirmation_for_deletion(tmp_path: Path) -> None:
    """实际删除必须同时关闭预演并提交固定确认短语。"""
    client = _client(tmp_path)

    response = client.post(
        "/api/v2/maintenance/cleanup",
        json={"dry_run": False},
    )

    assert response.status_code == 422


def test_v2_task_list_exposes_server_delete_policy(tmp_path: Path) -> None:
    """列表必须由服务端返回可删除事实，避免前端复制安全规则。"""
    client = _client(tmp_path)
    client.post("/api/v2/tasks", json={"task_id": "TASK-CREATED"})
    client.post("/api/v2/tasks", json={"task_id": "TASK-RUNNING"})
    repository = client.app.state.task_repository
    running = repository.load("TASK-RUNNING")
    repository.save(
        running.model_copy(update={"state": TaskState.CONTEXT_READY}),
        expected_revision=running.revision,
    )

    items = {item["task_id"]: item for item in client.get("/api/v2/tasks").json()["items"]}

    assert items["TASK-CREATED"]["can_delete"] is True
    assert items["TASK-CREATED"]["delete_block_reason"] is None
    assert items["TASK-RUNNING"]["can_delete"] is False
    assert "运行中" in items["TASK-RUNNING"]["delete_block_reason"]


def test_v2_manually_deletes_confirmed_task_and_artifacts(tmp_path: Path) -> None:
    """确认值和 revision 正确时删除任务、事件及本地产物。"""
    client = _client(tmp_path)
    created = client.post("/api/v2/tasks", json={"task_id": "TASK-DELETE"}).json()
    artifacts = client.app.state.task_cleanup_service.artifact_repository
    artifacts.write_json("TASK-DELETE", "draft.json", {"ok": True})

    response = client.request(
        "DELETE",
        "/api/v2/tasks/TASK-DELETE",
        json={"confirmation": "TASK-DELETE", "expected_revision": created["revision"]},
    )

    assert response.status_code == 200
    assert response.json() == {"deleted_task_id": "TASK-DELETE"}
    assert client.get("/api/v2/tasks/TASK-DELETE").status_code == 404
    assert (tmp_path / "TASK-DELETE").exists() is False


def test_v2_manual_delete_rejects_wrong_confirmation_and_protected_state(tmp_path: Path) -> None:
    """确认词错误或任务已经运行时均不得删除。"""
    client = _client(tmp_path)
    created = client.post("/api/v2/tasks", json={"task_id": "TASK-SAFE"}).json()

    wrong_confirmation = client.request(
        "DELETE",
        "/api/v2/tasks/TASK-SAFE",
        json={"confirmation": "WRONG", "expected_revision": created["revision"]},
    )
    repository = client.app.state.task_repository
    task = repository.load("TASK-SAFE")
    running = repository.save(
        task.model_copy(update={"state": TaskState.CONTEXT_READY}),
        expected_revision=task.revision,
    )
    protected = client.request(
        "DELETE",
        "/api/v2/tasks/TASK-SAFE",
        json={"confirmation": "TASK-SAFE", "expected_revision": running.revision},
    )

    assert wrong_confirmation.status_code == 422
    assert protected.status_code == 409
    assert "运行中" in protected.json()["detail"]


def test_v2_stop_task_is_persistent_idempotent_and_makes_task_deletable(tmp_path: Path) -> None:
    """停止操作必须落库，重复请求不能反复增加 revision。"""
    client = _client(tmp_path)
    client.post("/api/v2/tasks", json={"task_id": "TASK-STOP"})
    repository = client.app.state.task_repository
    created = repository.load("TASK-STOP")
    running = repository.save(
        created.model_copy(update={"state": TaskState.CONTEXT_READY}),
        expected_revision=created.revision,
    )

    stopped = client.post(
        "/api/v2/tasks/TASK-STOP/stop",
        json={"expected_revision": running.revision},
    )
    repeated = client.post(
        "/api/v2/tasks/TASK-STOP/stop",
        json={"expected_revision": running.revision},
    )

    assert stopped.status_code == 200
    assert stopped.json()["state"] == "WORKFLOW_STOPPED"
    assert stopped.json()["last_error"] == "用户已停止任务"
    assert repeated.status_code == 200
    assert repeated.json()["revision"] == stopped.json()["revision"]
    item = client.get("/api/v2/tasks", params={"task_id": "TASK-STOP"}).json()["items"][0]
    assert item["can_delete"] is True


def test_v2_stop_rejects_non_workflow_state(tmp_path: Path) -> None:
    """尚未进入三路工作流的任务不允许伪造停止终态。"""
    client = _client(tmp_path)
    created = client.post("/api/v2/tasks", json={"task_id": "TASK-NOT-RUNNING"}).json()

    response = client.post(
        "/api/v2/tasks/TASK-NOT-RUNNING/stop",
        json={"expected_revision": created["revision"]},
    )

    assert response.status_code == 409


def test_v2_attribute_workflow_endpoint_builds_draft_without_edit_wait(
    tmp_path: Path,
) -> None:
    """新入口应直接执行属性契约并返回草稿就绪结果。"""
    client = _client(tmp_path, with_attribute_pipeline=True)
    client.post("/api/v2/tasks", json={"task_id": "TASK-1"})

    response = client.post(
        "/api/v2/tasks/TASK-1/attribute-workflow/run",
        json=_workflow_input().model_dump(mode="json", by_alias=True),
    )

    assert response.status_code == 200
    assert response.json()["attributes"]["p-1"]["value"] == 10
    assert client.get("/api/v2/tasks/TASK-1").json()["state"] == "DRAFT_READY"


def test_v2_publish_routes_report_missing_platform_configuration(tmp_path: Path) -> None:
    """未配置 1688 客户端时准备和发布接口必须明确返回 503。"""
    client = _client(tmp_path)
    client.post("/api/v2/tasks", json={"task_id": "TASK-1"})

    prepared = client.post("/api/v2/tasks/TASK-1/prepare-payload")
    payload = client.get("/api/v2/tasks/TASK-1/payload")
    validation = client.get("/api/v2/tasks/TASK-1/validation")
    published = client.post(
        "/api/v2/tasks/TASK-1/publish",
        json={"confirmation": "PUBLISH-TASK-1"},
    )

    assert prepared.status_code == 503
    assert payload.status_code == 503
    assert validation.status_code == 503
    assert published.status_code == 503


def test_v2_prepare_and_publish_routes_use_injected_workflows(tmp_path: Path) -> None:
    """v2 路由通过窄协议调用准备和发布用例。"""
    client = _client(tmp_path, with_publish_workflows=True)
    client.post("/api/v2/tasks", json={"task_id": "TASK-1"})

    prepared = client.post("/api/v2/tasks/TASK-1/prepare-payload")
    published = client.post(
        "/api/v2/tasks/TASK-1/publish",
        json={"confirmation": "PUBLISH-TASK-1"},
    )

    assert prepared.status_code == 200
    assert prepared.json()["cat_id"] == 1829
    assert published.status_code == 200
    assert published.json()["confirmation"] == "PUBLISH-TASK-1"


def test_v2_reads_prepared_payload_and_validation(tmp_path: Path) -> None:
    """v2 读取接口返回已保存 Payload 和结构化校验问题。"""
    client = _client(tmp_path, with_publish_workflows=True)
    client.post("/api/v2/tasks", json={"task_id": "TASK-1"})

    payload = client.get("/api/v2/tasks/TASK-1/payload")
    validation = client.get("/api/v2/tasks/TASK-1/validation")

    assert payload.status_code == 200
    assert payload.json()["data_body"]["task_id"] == "TASK-1"
    assert validation.status_code == 200
    assert validation.json()[0]["code"] == "TEST"


def test_legacy_core_routes_delegate_to_v2_services(tmp_path: Path) -> None:
    """旧任务与 Payload 路径只作为当前 v2 服务的兼容别名。"""
    client = _client(tmp_path, with_publish_workflows=True)
    client.post("/api/v2/tasks", json={"task_id": "TASK-1"})

    task_status = client.get("/api/jobs/TASK-1")
    prepared = client.post("/api/jobs/TASK-1/prepare-payload")
    payload = client.get("/api/jobs/TASK-1/payload")
    validation = client.get("/api/jobs/TASK-1/validation")

    assert task_status.status_code == 200
    assert task_status.json()["task_id"] == "TASK-1"
    assert prepared.status_code == 200
    assert payload.json() == prepared.json()
    assert validation.status_code == 200
    assert validation.json()[0]["code"] == "TEST"


def test_payload_read_reports_unprepared_payload_as_conflict(tmp_path: Path) -> None:
    """任务存在但 Payload 尚未生成时返回可操作的 409。"""
    repository = SQLiteTaskRepository(tmp_path / ".state/tasks.sqlite3")
    repository.create("TASK-1")
    client = TestClient(
        create_app(
            task_repository=repository,
            payload_workflow=MissingPayloadWorkflow(),
        ),
        raise_server_exceptions=False,
    )

    response = client.get("/api/v2/tasks/TASK-1/payload")

    assert response.status_code == 409
    assert "prepare-payload" in response.json()["detail"]


def test_payload_reads_require_existing_safe_task_id(tmp_path: Path) -> None:
    """v2 与兼容路径统一拒绝不存在和不安全的任务标识。"""
    client = _client(tmp_path, with_publish_workflows=True)

    missing = client.get("/api/v2/tasks/NOT-FOUND/payload")
    unsafe = client.get("/api/jobs/%2E%2E%5Cescape/validation")

    assert missing.status_code == 404
    assert "不存在" in missing.json()["detail"]
    assert unsafe.status_code == 400
    assert "任务标识" in unsafe.json()["detail"]


def test_validation_read_keeps_empty_result_semantics(tmp_path: Path) -> None:
    """没有校验产物时 v2 与兼容路径都返回空问题列表。"""
    repository = SQLiteTaskRepository(tmp_path / ".state/tasks.sqlite3")
    repository.create("TASK-1")
    client = TestClient(
        create_app(
            task_repository=repository,
            payload_workflow=EmptyValidationWorkflow(),
        )
    )

    current = client.get("/api/v2/tasks/TASK-1/validation")
    legacy = client.get("/api/jobs/TASK-1/validation")

    assert current.status_code == 200
    assert current.json() == []
    assert legacy.status_code == 200
    assert legacy.json() == []


def test_prepare_routes_report_asset_validation_as_unprocessable(
    tmp_path: Path,
) -> None:
    """v2 与兼容准备接口都把资产校验失败转换为 422。"""
    repository = SQLiteTaskRepository(tmp_path / ".state/tasks.sqlite3")
    repository.create("TASK-1")
    client = TestClient(
        create_app(
            task_repository=repository,
            payload_workflow=InvalidAssetWorkflow(),
        ),
        raise_server_exceptions=False,
    )

    current = client.post("/api/v2/tasks/TASK-1/prepare-payload")
    legacy = client.post("/api/jobs/TASK-1/prepare-payload")

    assert current.status_code == 422
    assert "主图不合格" in current.json()["detail"]
    assert legacy.status_code == 422
    assert legacy.json() == current.json()


def test_halted_task_allows_unlimited_manual_prepare_attempts(tmp_path: Path) -> None:
    """自动熔断不得限制人工重复准备发布参数。"""
    repository = SQLiteTaskRepository(tmp_path / ".state/tasks.sqlite3")
    task = repository.create("TASK-HALTED")
    repository.save(
        task.model_copy(
            update={"automation_failure_count": 3, "automation_halted": True}
        ),
        expected_revision=task.revision,
    )
    workflow = CountingInvalidAssetWorkflow()
    client = TestClient(
        create_app(task_repository=repository, payload_workflow=workflow),
        raise_server_exceptions=False,
    )

    responses = [
        client.post("/api/v2/tasks/TASK-HALTED/prepare-payload")
        for _ in range(4)
    ]

    assert [response.status_code for response in responses] == [422] * 4
    assert workflow.calls == ["TASK-HALTED"] * 4
    latest = repository.load("TASK-HALTED")
    assert latest.automation_failure_count == 3
    assert latest.automation_halted is True


def test_prepare_routes_report_missing_draft_as_conflict(tmp_path: Path) -> None:
    """草稿尚未生成时 v2 与兼容准备接口都返回 409。"""
    repository = SQLiteTaskRepository(tmp_path / ".state/tasks.sqlite3")
    repository.create("TASK-1")
    client = TestClient(
        create_app(
            task_repository=repository,
            payload_workflow=MissingDraftWorkflow(),
        ),
        raise_server_exceptions=False,
    )

    current = client.post("/api/v2/tasks/TASK-1/prepare-payload")
    legacy = client.post("/api/jobs/TASK-1/prepare-payload")

    assert current.status_code == 409
    assert "尚未初始化商品草稿" in current.json()["detail"]
    assert legacy.status_code == 409
    assert legacy.json() == current.json()
