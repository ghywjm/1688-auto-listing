"""验证百炼属性工作流 V2 提交和刷新接口。"""

from pathlib import Path

from fastapi.testclient import TestClient

from auto_listing.domain.ai_workflows import RemoteRunResult, RemoteRunStatus
from auto_listing.domain.errors import WorkflowOutputError
from auto_listing.storage.sqlite_task_repository import SQLiteTaskRepository
from auto_listing.web.server import create_app


class FakeAttributeAiWorkflow:
    """记录属性提交和刷新调用。"""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def submit(self, job_id: str, value: object) -> RemoteRunResult:
        self.calls.append(("submit", job_id))
        return _result("resp-attribute-1", RemoteRunStatus.QUEUED)

    def refresh(self, job_id: str) -> RemoteRunResult:
        self.calls.append(("refresh", job_id))
        return _result("resp-attribute-1", RemoteRunStatus.RUNNING)


class InvalidAttributeResultWorkflow(FakeAttributeAiWorkflow):
    """模拟远端完成结果不满足属性输出契约。"""

    def refresh(self, job_id: str) -> RemoteRunResult:
        raise WorkflowOutputError("属性工作流输出不是单一 JSON 对象")


def _result(remote_id: str, status: RemoteRunStatus) -> RemoteRunResult:
    return RemoteRunResult(
        remote_id=remote_id,
        status=status,
        raw_response={"id": remote_id},
    )


def _client(tmp_path: Path, workflow: object | None) -> TestClient:
    return TestClient(
        create_app(
            task_repository=SQLiteTaskRepository(tmp_path / "tasks.sqlite3"),
            attribute_ai_workflow=workflow,
        )
    )


def _input() -> dict[str, object]:
    return {
        "contract_version": "2.0",
        "job_id": "TASK-1",
        "product_code": "REAL-AI-001",
        "product_name": "按动橡皮擦",
        "input_ref": "TEST-001-images",
        "facts": {"material": "TPE"},
    }


def test_submit_attribute_workflow_delegates_request(tmp_path: Path) -> None:
    workflow = FakeAttributeAiWorkflow()

    response = _client(tmp_path, workflow).post(
        "/api/v2/tasks/TASK-1/workflows/attributes/submit",
        json=_input(),
    )

    assert response.status_code == 200
    assert response.json()["status"] == "QUEUED"
    assert workflow.calls == [("submit", "TASK-1")]


def test_refresh_attribute_workflow_delegates_request(tmp_path: Path) -> None:
    workflow = FakeAttributeAiWorkflow()

    response = _client(tmp_path, workflow).post(
        "/api/v2/tasks/TASK-1/workflows/attributes/refresh",
    )

    assert response.status_code == 200
    assert response.json()["status"] == "RUNNING"
    assert workflow.calls == [("refresh", "TASK-1")]


def test_attribute_routes_report_missing_configuration(tmp_path: Path) -> None:
    response = _client(tmp_path, None).post(
        "/api/v2/tasks/TASK-1/workflows/attributes/submit",
        json=_input(),
    )

    assert response.status_code == 503
    assert "属性" in response.json()["detail"]


def test_attribute_routes_map_output_errors(tmp_path: Path) -> None:
    response = _client(tmp_path, InvalidAttributeResultWorkflow()).post(
        "/api/v2/tasks/TASK-1/workflows/attributes/refresh",
    )

    assert response.status_code == 422
    assert "单一 JSON" in response.json()["detail"]


def test_attribute_submit_rejects_job_id_mismatch_before_delegate(
    tmp_path: Path,
) -> None:
    workflow = FakeAttributeAiWorkflow()
    body = _input()
    body["job_id"] = "OTHER"

    response = _client(tmp_path, workflow).post(
        "/api/v2/tasks/TASK-1/workflows/attributes/submit",
        json=body,
    )

    assert response.status_code == 400
    assert workflow.calls == []
