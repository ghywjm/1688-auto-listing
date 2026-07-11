"""验证本地审核服务的健康检查和任务只读接口。"""

from pathlib import Path

from fastapi.testclient import TestClient

from auto_listing.storage.job_store import JobStore
from auto_listing.web.server import create_app


def test_health_endpoint(tmp_path: Path) -> None:
    """验证健康检查返回明确的服务状态。"""
    client = TestClient(create_app(JobStore(tmp_path)))

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "1688-auto-listing"}


def test_get_job_endpoint_returns_persisted_job(tmp_path: Path) -> None:
    """验证任务查询接口返回持久化任务内容。"""
    store = JobStore(tmp_path)
    store.create("JOB-001")
    client = TestClient(create_app(store))

    response = client.get("/api/jobs/JOB-001")

    assert response.status_code == 200
    assert response.json()["job_id"] == "JOB-001"


def test_get_job_endpoint_returns_chinese_404(tmp_path: Path) -> None:
    """验证查询不存在的任务时返回中文 404 信息。"""
    client = TestClient(create_app(JobStore(tmp_path)))

    response = client.get("/api/jobs/NOT-FOUND")

    assert response.status_code == 404
    assert "不存在" in response.json()["detail"]


def test_get_job_endpoint_rejects_unsafe_id(tmp_path: Path) -> None:
    """验证任务查询接口拒绝包含不安全字符的任务标识。"""
    client = TestClient(create_app(JobStore(tmp_path)))

    response = client.get("/api/jobs/%2E%2E%5Cescape")

    assert response.status_code == 400
    assert "任务标识" in response.json()["detail"]
