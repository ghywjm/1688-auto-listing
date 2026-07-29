"""验证 4060 服务的鉴权、Host 限制及安全响应头。"""

from pathlib import Path

from fastapi.testclient import TestClient

from auto_listing.storage.sqlite_task_repository import SQLiteTaskRepository
from auto_listing.web.server import create_app


def _client(tmp_path: Path) -> TestClient:
    """构造启用了公网边界防护的测试应用。"""
    return TestClient(
        create_app(
            task_repository=SQLiteTaskRepository(tmp_path / "tasks.sqlite3"),
            api_key="test-api-key",
        )
    )


def test_health_is_anonymous_but_api_requires_key(tmp_path: Path) -> None:
    """健康探针不暴露业务数据，其他路由一律拒绝匿名请求。"""
    client = _client(tmp_path)

    assert client.get("/health").status_code == 200
    response = client.get("/api/jobs/JOB-001")
    assert response.status_code == 401
    assert response.headers["www-authenticate"].startswith("Basic ")


def test_api_accepts_bearer_x_api_key_and_browser_basic_auth(tmp_path: Path) -> None:
    """自动化调用与本地审核页均有不泄漏密钥的鉴权通道。"""
    client = _client(tmp_path)

    for headers in (
        {"Authorization": "Bearer test-api-key"},
        {"X-API-Key": "test-api-key"},
    ):
        assert client.get("/api/jobs/NOT-FOUND", headers=headers).status_code == 404
    assert client.get("/jobs/NOT-FOUND", auth=("api", "test-api-key")).status_code == 404


def test_docs_disabled_and_protection_headers_are_returned(tmp_path: Path) -> None:
    """避免公开接口目录，并要求浏览器禁用危险内容解释和缓存。"""
    response = _client(tmp_path).get("/health")

    assert _client(tmp_path).get("/docs", headers={"X-API-Key": "test-api-key"}).status_code == 404
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["cache-control"] == "no-store"


def test_host_header_does_not_require_extra_configuration(tmp_path: Path) -> None:
    """公网隧道的动态 Host 不需要额外白名单配置。"""
    response = _client(tmp_path).get("/health", headers={"Host": "attacker.invalid"})

    assert response.status_code == 200
