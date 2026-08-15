"""验证百炼标题与 Coze 图片核心 HTTP 接口保持兼容。"""

from pathlib import Path

from fastapi.testclient import TestClient

from auto_listing.domain.ai_workflows import RemoteRunResult, RemoteRunStatus
from auto_listing.domain.errors import TaskNotFoundError, WorkflowExecutionLimitError
from auto_listing.storage.sqlite_task_repository import SQLiteTaskRepository
from auto_listing.web.server import create_app


class FakeAiWorkflow:
    """记录四个核心接口调用。"""

    def __init__(self) -> None:
        """初始化空调用记录。"""
        self.calls: list[tuple[str, str]] = []

    def submit_title(self, job_id: str, value: object) -> RemoteRunResult:
        """记录标题提交。"""
        self.calls.append(("submit_title", job_id))
        return _result("resp-1")

    def refresh_title(self, job_id: str) -> RemoteRunResult:
        """记录标题查询。"""
        self.calls.append(("refresh_title", job_id))
        return _result("resp-1")

    def submit_images(self, job_id: str, value: object) -> RemoteRunResult:
        """记录图片提交。"""
        self.calls.append(("submit_images", job_id))
        return _result("exec-1")

    def refresh_images(self, job_id: str) -> RemoteRunResult:
        """记录图片查询。"""
        self.calls.append(("refresh_images", job_id))
        return _result("exec-1")


class MissingTaskAiWorkflow(FakeAiWorkflow):
    """模拟任务不存在的编排器。"""

    def refresh_title(self, job_id: str) -> RemoteRunResult:
        """查询标题时抛出任务不存在。"""
        raise TaskNotFoundError(f"任务 {job_id} 不存在")


class ExhaustedAiWorkflow(FakeAiWorkflow):
    """模拟标题分支已经耗尽三次远端执行。"""

    def refresh_title(self, job_id: str) -> RemoteRunResult:
        """查询标题时抛出执行次数耗尽。"""
        raise WorkflowExecutionLimitError("title 工作流远端执行次数已耗尽（3/3）")


def _result(remote_id: str) -> RemoteRunResult:
    """创建稳定排队结果。"""
    return RemoteRunResult(
        remote_id=remote_id,
        status=RemoteRunStatus.QUEUED,
        raw_response={"id": remote_id},
    )


def _client(tmp_path: Path, workflow: object | None) -> TestClient:
    """创建注入指定 AI 编排器的测试客户端。"""
    repository = SQLiteTaskRepository(tmp_path / "tasks.sqlite3")
    return TestClient(
        create_app(
            task_repository=repository,
            ai_workflow=workflow,
        )
    )


def test_legacy_ai_workflow_paths_remain_callable(tmp_path: Path) -> None:
    """原有四个核心路径必须保持可调用。"""
    workflow = FakeAiWorkflow()
    client = _client(tmp_path, workflow)
    title_body = {
        "image_url": ["https://example.com/main.jpg"],
        "product_info": "保温杯",
        "task_type": "generate",
    }
    image_body = {
        "main_image": ["input/main.jpg"],
        "moban": "input/template.jpg",
    }

    responses = [
        client.post("/api/jobs/JOB-1/workflows/title/submit", json=title_body),
        client.post("/api/jobs/JOB-1/workflows/title/refresh"),
        client.post("/api/jobs/JOB-1/workflows/images/submit", json=image_body),
        client.post("/api/jobs/JOB-1/workflows/images/refresh"),
    ]

    assert [response.status_code for response in responses] == [200, 200, 200, 200]
    assert workflow.calls == [
        ("submit_title", "JOB-1"),
        ("refresh_title", "JOB-1"),
        ("submit_images", "JOB-1"),
        ("refresh_images", "JOB-1"),
    ]


def test_ai_routes_report_missing_configuration_and_task(tmp_path: Path) -> None:
    """未配置平台和任务不存在应返回稳定状态码。"""
    unavailable = _client(tmp_path / "unavailable", None)
    missing = _client(tmp_path / "missing", MissingTaskAiWorkflow())

    assert unavailable.post("/api/jobs/JOB-1/workflows/title/refresh").status_code == 503
    assert missing.post("/api/jobs/UNKNOWN/workflows/title/refresh").status_code == 404


def test_ai_routes_map_execution_limit_to_conflict(tmp_path: Path) -> None:
    """三次执行耗尽应返回可识别的 409，而不是服务器异常。"""
    response = _client(tmp_path, ExhaustedAiWorkflow()).post(
        "/api/jobs/JOB-1/workflows/title/refresh"
    )

    assert response.status_code == 409
    assert "3/3" in response.json()["detail"]
