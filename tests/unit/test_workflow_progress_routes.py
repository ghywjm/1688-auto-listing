"""验证前端使用的三路工作流统一刷新接口。"""

from pathlib import Path

from fastapi.testclient import TestClient

from auto_listing.domain.ai_workflows import RemoteRunResult, RemoteRunStatus
from auto_listing.domain.task import TaskState
from auto_listing.storage.sqlite_task_repository import SQLiteTaskRepository
from auto_listing.web.server import create_app


def _failed(remote_id: str, message: str) -> RemoteRunResult:
    """构造路由测试所需的远程失败结果。"""
    return RemoteRunResult(
        remote_id=remote_id,
        status=RemoteRunStatus.FAILED,
        raw_response={"message": message},
        error_message=message,
    )


class FakeAiWorkflow:
    """模拟标题和图片工作流失败。"""

    def refresh_title(self, job_id: str) -> RemoteRunResult:
        """返回标题格式失败。"""
        return _failed("title-1", "JSON格式数据不合法")

    def refresh_images(self, job_id: str) -> RemoteRunResult:
        """返回 Coze 密钥失败。"""
        return _failed("images-1", "API_KEY_DISABLED")


class FakeAttributeWorkflow:
    """模拟属性工作流授权失败。"""

    def refresh(self, job_id: str) -> RemoteRunResult:
        """返回 1688 授权失败。"""
        return _failed("attributes-1", "401 Unauthorized")


def test_legacy_refresh_all_is_not_mounted_into_canonical_runtime(tmp_path: Path) -> None:
    """即使注入旧客户端，应用也不再创建固定三路进度协调器。"""
    repository = SQLiteTaskRepository(tmp_path / "tasks.sqlite3")
    created = repository.create("TASK-1")
    repository.save(
        created.model_copy(update={"state": TaskState.CONTEXT_READY}),
        expected_revision=created.revision,
    )
    client = TestClient(
        create_app(
            task_repository=repository,
            ai_workflow=FakeAiWorkflow(),
            attribute_ai_workflow=FakeAttributeWorkflow(),
        )
    )

    response = client.post("/api/v2/tasks/TASK-1/workflows/refresh-all")

    assert response.status_code == 503
    assert repository.load("TASK-1").state is TaskState.CONTEXT_READY


def test_refresh_all_endpoint_reports_missing_workflow_configuration(tmp_path: Path) -> None:
    """服务未装配三路客户端时返回明确的 503。"""
    repository = SQLiteTaskRepository(tmp_path / "tasks.sqlite3")
    repository.create("TASK-1")
    client = TestClient(create_app(task_repository=repository))

    response = client.post("/api/v2/tasks/TASK-1/workflows/refresh-all")

    assert response.status_code == 503
