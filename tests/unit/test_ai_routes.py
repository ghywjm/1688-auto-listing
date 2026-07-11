"""验证百炼标题和 Coze 图片异步工作流本地 HTTP 接口。"""

from pathlib import Path

from fastapi.testclient import TestClient

from auto_listing.domain.ai_workflows import RemoteRunResult, RemoteRunStatus
from auto_listing.storage.job_store import JobStore
from auto_listing.web.server import create_app


class FakeAiWorkflow:
    """记录 AI 路由调用并返回固定异步任务结果。"""

    def __init__(self) -> None:
        """初始化路由调用记录。"""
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


def _result(remote_id: str) -> RemoteRunResult:
    """创建路由测试使用的固定运行中结果。"""
    return RemoteRunResult(
        remote_id=remote_id,
        status=RemoteRunStatus.RUNNING,
        raw_response={"id": remote_id},
    )


def _client(tmp_path: Path) -> tuple[TestClient, FakeAiWorkflow]:
    """创建注入假工作流的本地测试客户端。"""
    store = JobStore(tmp_path)
    store.create("JOB-1")
    workflow = FakeAiWorkflow()
    return TestClient(create_app(store, ai_workflow=workflow)), workflow


def test_title_submit_and_refresh_routes(tmp_path: Path) -> None:
    """验证标题提交与查询接口调用正确的编排方法。"""
    client, workflow = _client(tmp_path)
    body = {
        "image_url": ["https://example.com/main.jpg"],
        "product_info": "保温杯",
        "task_type": "generate",
    }

    submitted = client.post("/api/jobs/JOB-1/workflows/title/submit", json=body)
    refreshed = client.post("/api/jobs/JOB-1/workflows/title/refresh")

    assert submitted.status_code == refreshed.status_code == 200
    assert workflow.calls == [
        ("submit_title", "JOB-1"),
        ("refresh_title", "JOB-1"),
    ]


def test_image_submit_and_refresh_routes(tmp_path: Path) -> None:
    """验证图片提交与查询接口保留 Product_Name 正式字段。"""
    client, workflow = _client(tmp_path)
    body = {
        "category": "杯子",
        "Product_Name": "保温杯",
        "filename": "cup-1",
        "moban": "input/template.jpg",
    }

    submitted = client.post("/api/jobs/JOB-1/workflows/images/submit", json=body)
    refreshed = client.post("/api/jobs/JOB-1/workflows/images/refresh")

    assert submitted.status_code == refreshed.status_code == 200
    assert workflow.calls == [
        ("submit_images", "JOB-1"),
        ("refresh_images", "JOB-1"),
    ]


def test_ai_routes_return_503_without_workflow(tmp_path: Path) -> None:
    """验证没有配置 AI 平台时写接口返回明确的不可用状态。"""
    store = JobStore(tmp_path)
    store.create("JOB-1")
    client = TestClient(create_app(store))

    response = client.post("/api/jobs/JOB-1/workflows/title/refresh")

    assert response.status_code == 503
    assert "尚未配置" in response.json()["detail"]
