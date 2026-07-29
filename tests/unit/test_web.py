"""验证 v2 服务健康检查与旧任务接口下线。"""

from pathlib import Path

from fastapi.testclient import TestClient

from auto_listing.storage.sqlite_task_repository import SQLiteTaskRepository
from auto_listing.web.server import create_app


def _client(tmp_path: Path) -> TestClient:
    """创建只装配 v2 任务仓储的测试服务。"""
    return TestClient(
        create_app(
            task_repository=SQLiteTaskRepository(tmp_path / "tasks.sqlite3"),
        )
    )


def test_health_endpoint(tmp_path: Path) -> None:
    """健康检查返回明确的服务状态。"""
    response = _client(tmp_path).get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "1688-auto-listing"}


def test_legacy_job_endpoint_is_removed(tmp_path: Path) -> None:
    """旧 `/api/jobs` 状态接口不能继续成为隐式入口。"""
    response = _client(tmp_path).get("/api/jobs/JOB-001")

    assert response.status_code == 404
