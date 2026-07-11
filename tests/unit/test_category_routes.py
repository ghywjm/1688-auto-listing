"""验证本地类目搜索和人工选择 HTTP 接口。"""

from pathlib import Path

from fastapi.testclient import TestClient

from auto_listing.domain.marketplace import (
    CategoryCandidate,
    NormalizedSchema,
)
from auto_listing.storage.job_store import JobStore
from auto_listing.web.server import create_app


class FakeCategoryWorkflow:
    """为类目路由测试记录请求并返回固定标准结果。"""

    def __init__(self) -> None:
        """初始化搜索和选择调用记录。"""
        self.search_calls: list[tuple[str, str]] = []
        self.select_calls: list[tuple[str, int]] = []

    def search_for_job(
        self,
        job_id: str,
        keyword: str,
    ) -> list[CategoryCandidate]:
        """记录关键词并返回一个叶子类目。"""
        self.search_calls.append((job_id, keyword))
        return [
            CategoryCandidate(
                category_id=125748004,
                name="烘焙用纸",
                is_leaf=True,
            )
        ]

    def select_for_job(
        self,
        job_id: str,
        category_id: int,
    ) -> NormalizedSchema:
        """记录人工选择并返回最小标准化 Schema。"""
        self.select_calls.append((job_id, category_id))
        return NormalizedSchema(
            category_id=category_id,
            scene="popular",
            context_path="/popular",
            active_component_ids=[],
            components=[],
            item_properties=[],
            sale_properties=[],
            schema_hash="A" * 64,
        )


def test_category_search_route_returns_candidates(tmp_path: Path) -> None:
    """验证搜索接口把任务和关键词传给编排层并返回标准候选。"""
    store = JobStore(tmp_path)
    store.create("JOB-001")
    workflow = FakeCategoryWorkflow()
    client = TestClient(create_app(store, category_workflow=workflow))

    response = client.post(
        "/api/jobs/JOB-001/category/search",
        json={"keyword": "空气炸锅纸"},
    )

    assert response.status_code == 200
    assert response.json()["candidates"][0]["category_id"] == 125748004
    assert workflow.search_calls == [("JOB-001", "空气炸锅纸")]


def test_category_select_route_returns_normalized_schema(tmp_path: Path) -> None:
    """验证选择接口返回标准化 Schema 并保留字符串 scene。"""
    store = JobStore(tmp_path)
    store.create("JOB-001")
    workflow = FakeCategoryWorkflow()
    client = TestClient(create_app(store, category_workflow=workflow))

    response = client.post(
        "/api/jobs/JOB-001/category/select",
        json={"category_id": 125748004},
    )

    assert response.status_code == 200
    assert response.json()["scene"] == "popular"
    assert workflow.select_calls == [("JOB-001", 125748004)]


def test_category_routes_return_503_without_workflow(tmp_path: Path) -> None:
    """验证没有注入类目工作流时只禁用类目写接口。"""
    store = JobStore(tmp_path)
    store.create("JOB-001")
    client = TestClient(create_app(store))

    response = client.post(
        "/api/jobs/JOB-001/category/search",
        json={"keyword": "空气炸锅纸"},
    )

    assert response.status_code == 503
    assert "尚未配置" in response.json()["detail"]
    assert client.get("/health").status_code == 200
