"""验证新流水线 v2 任务与清理 API。"""

from datetime import timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from auto_listing.domain.retention import TaskRetentionPolicy
from auto_listing.orchestration.attribute_pipeline_service import AttributePipelineService
from auto_listing.services.task_cleanup_service import TaskCleanupService
from auto_listing.storage.artifact_store import ArtifactStore
from auto_listing.storage.draft_store import DraftStore
from auto_listing.storage.job_store import JobStore
from auto_listing.storage.sqlite_task_repository import SQLiteTaskRepository
from auto_listing.web.server import create_app
from tests.unit.test_attribute_pipeline_service import (
    FakeAttributeGateway,
    _workflow_input,
)


def _client(tmp_path: Path, *, with_attribute_pipeline: bool = False) -> TestClient:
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
            JobStore(tmp_path),
            task_repository=repository,
            task_cleanup_service=cleanup,
            attribute_pipeline_service=attribute_pipeline,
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
    assert created.json()["retention_until"] is not None
    assert loaded.json()["task_id"] == "TASK-1"
    assert [event["to_state"] for event in events.json()] == ["CREATED"]


def test_v2_cleanup_requires_explicit_confirmation_for_deletion(tmp_path: Path) -> None:
    """实际删除必须同时关闭预演并提交固定确认短语。"""
    client = _client(tmp_path)

    response = client.post(
        "/api/v2/maintenance/cleanup",
        json={"dry_run": False},
    )

    assert response.status_code == 422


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
