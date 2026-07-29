"""验证供外部工作流调用的聚水潭 SKU 查询路由。"""

from pathlib import Path

from fastapi.testclient import TestClient

from auto_listing.domain.errors import JushuitanApiError
from auto_listing.storage.sqlite_task_repository import SQLiteTaskRepository
from auto_listing.web.server import create_app


class FakeJushuitanSkuService:
    """返回不依赖外网的聚水潭 SKU 查询结果。"""

    def __init__(self) -> None:
        """初始化调用记录，用于断言路由是否正确转发参数。"""
        self.calls: list[tuple[str, bool, int, int]] = []

    def query_skus_by_name(
        self,
        product_name: str,
        *,
        exact_match: bool = False,
        page_index: int = 1,
        page_size: int = 100,
    ) -> dict[str, object]:
        """记录查询参数并返回固定分页数据。"""
        self.calls.append((product_name, exact_match, page_index, page_size))
        return {
            "page_index": page_index,
            "page_size": page_size,
            "data_count": 2,
            "page_count": 1,
            "has_next": False,
            "datas": [
                {"sku_id": "SKU-001", "name": product_name},
                {"sku_id": "SKU-002", "name": product_name},
            ],
        }


class FailingJushuitanSkuService(FakeJushuitanSkuService):
    """模拟聚水潭拒绝凭证。"""

    def query_skus_by_name(
        self,
        product_name: str,
        *,
        exact_match: bool = False,
        page_index: int = 1,
        page_size: int = 100,
    ) -> dict[str, object]:
        """模拟聚水潭返回的令牌无效业务错误。"""
        raise JushuitanApiError("聚水潭业务失败：40001 access_token 无效")


def test_workflow_jushuitan_sku_query_is_api_key_protected(tmp_path: Path) -> None:
    """外部工作流只能在携带统一 API Key 时查询 SKU。"""
    service = FakeJushuitanSkuService()
    client = TestClient(
        create_app(
            task_repository=SQLiteTaskRepository(tmp_path / "tasks.sqlite3"),
            workflow_jushuitan_sku_service=service,
            api_key="147258",
        )
    )

    response = client.post(
        "/workflow/jushuitan/sku/query",
        headers={"Authorization": "Bearer 147258"},
        json={"name": "厨房盐罐"},
    )

    assert response.status_code == 200
    assert [item["sku_id"] for item in response.json()["datas"]] == [
        "SKU-001",
        "SKU-002",
    ]
    assert service.calls == [("厨房盐罐", False, 1, 100)]

    exact = client.post(
        "/workflow/jushuitan/sku/query",
        headers={"Authorization": "Bearer 147258"},
        json={"name": "厨房盐罐", "match_mode": "exact"},
    )
    assert exact.status_code == 200
    assert service.calls[-1] == ("厨房盐罐", True, 1, 100)

    unauthorized = client.post(
        "/workflow/jushuitan/sku/query",
        json={"name": "厨房盐罐"},
    )
    assert unauthorized.status_code == 401


def test_workflow_jushuitan_sku_query_returns_stable_errors(tmp_path: Path) -> None:
    """凭证缺失和聚水潭业务错误使用稳定 HTTP 语义。"""
    unavailable = TestClient(
        create_app(
            task_repository=SQLiteTaskRepository(tmp_path / "tasks.sqlite3"), api_key="147258"
        )
    )
    response = unavailable.post(
        "/workflow/jushuitan/sku/query",
        headers={"Authorization": "Bearer 147258"},
        json={"name": "厨房盐罐"},
    )
    assert response.status_code == 503

    failing = TestClient(
        create_app(
            task_repository=SQLiteTaskRepository(tmp_path / "tasks.sqlite3"),
            workflow_jushuitan_sku_service=FailingJushuitanSkuService(),
            api_key="147258",
        )
    )
    response = failing.post(
        "/workflow/jushuitan/sku/query",
        headers={"Authorization": "Bearer 147258"},
        json={"name": "厨房盐罐"},
    )
    assert response.status_code == 502
    assert "access_token 无效" in response.json()["detail"]
