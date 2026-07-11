"""验证内部商品草稿初始化、编辑和确认 HTTP 接口。"""

from pathlib import Path

from fastapi.testclient import TestClient

from auto_listing.domain.draft import DraftCategory, ProductDraft, create_product_draft
from auto_listing.domain.errors import RevisionConflictError
from auto_listing.storage.job_store import JobStore
from auto_listing.web.server import create_app


class FakeDraftWorkflow:
    """记录草稿路由动作并可模拟 revision 冲突。"""

    def __init__(self) -> None:
        """初始化固定草稿和动作记录。"""
        self.draft = create_product_draft(
            "JOB-1",
            DraftCategory(
                category_id=1001,
                name="杯子",
                scene="popular",
                schema_hash="A" * 64,
            ),
        )
        self.calls: list[str] = []

    def initialize(self, job_id: str) -> ProductDraft:
        """记录初始化并返回固定草稿。"""
        self.calls.append("initialize")
        return self.draft

    def get(self, job_id: str) -> ProductDraft:
        """记录读取并返回固定草稿。"""
        self.calls.append("get")
        return self.draft

    def update_title(self, job_id: str, revision: int, title: str) -> ProductDraft:
        """记录标题更新并在指定标题下模拟版本冲突。"""
        self.calls.append("update_title")
        if title == "冲突":
            raise RevisionConflictError("草稿 revision 已变化")
        return self.draft.model_copy(update={"selected_title": title})

    def update_attributes(self, job_id: str, revision: int, updates: object) -> ProductDraft:
        """记录普通属性更新。"""
        self.calls.append("update_attributes")
        return self.draft

    def update_sale_properties(self, job_id: str, revision: int, updates: object) -> ProductDraft:
        """记录销售属性更新。"""
        self.calls.append("update_sale_properties")
        return self.draft

    def update_skus(self, job_id: str, revision: int, skus: object) -> ProductDraft:
        """记录 SKU 更新。"""
        self.calls.append("update_skus")
        return self.draft

    def update_images(self, job_id: str, revision: int, images: object) -> ProductDraft:
        """记录图片分组更新。"""
        self.calls.append("update_images")
        return self.draft

    def update_terms(
        self,
        job_id: str,
        revision: int,
        logistics: object,
        trade: object,
    ) -> ProductDraft:
        """记录交易和物流占位字段更新。"""
        self.calls.append("update_terms")
        return self.draft.model_copy(update={"logistics": logistics, "trade": trade})

    def approve(self, job_id: str, revision: int) -> ProductDraft:
        """记录内容确认。"""
        self.calls.append("approve")
        return self.draft.model_copy(update={"confirmed": True})


def _client(tmp_path: Path) -> tuple[TestClient, FakeDraftWorkflow]:
    """创建注入假草稿编排器的测试客户端。"""
    store = JobStore(tmp_path)
    store.create("JOB-1")
    workflow = FakeDraftWorkflow()
    return TestClient(create_app(store, draft_workflow=workflow)), workflow


def test_initialize_get_and_update_title_routes(tmp_path: Path) -> None:
    """验证草稿初始化、读取和带 revision 标题保存接口。"""
    client, workflow = _client(tmp_path)

    initialized = client.post("/api/jobs/JOB-1/draft/initialize")
    loaded = client.get("/api/jobs/JOB-1/draft")
    changed = client.put(
        "/api/jobs/JOB-1/draft/title",
        json={"revision": 0, "selected_title": "人工标题"},
    )

    assert initialized.status_code == loaded.status_code == changed.status_code == 200
    assert changed.json()["selected_title"] == "人工标题"
    assert workflow.calls == ["initialize", "get", "update_title"]


def test_draft_route_returns_409_for_stale_revision(tmp_path: Path) -> None:
    """验证草稿 revision 冲突通过 HTTP 409 返回页面。"""
    client, _ = _client(tmp_path)

    response = client.put(
        "/api/jobs/JOB-1/draft/title",
        json={"revision": 0, "selected_title": "冲突"},
    )

    assert response.status_code == 409
    assert "revision" in response.json()["detail"]


def test_draft_routes_return_503_without_workflow(tmp_path: Path) -> None:
    """验证未装配草稿编排器时接口返回明确不可用状态。"""
    store = JobStore(tmp_path)
    store.create("JOB-1")
    client = TestClient(create_app(store))

    response = client.post("/api/jobs/JOB-1/draft/initialize")

    assert response.status_code == 503


def test_draft_route_updates_logistics_and_trade_terms(tmp_path: Path) -> None:
    """验证交易和物流草稿字段可通过独立接口保存。"""
    client, workflow = _client(tmp_path)

    response = client.put(
        "/api/jobs/JOB-1/draft/terms",
        json={
            "revision": 0,
            "logistics": {"deliveryTemplateId": "TPL-1"},
            "trade": {"unit": "件"},
        },
    )

    assert response.status_code == 200
    assert response.json()["logistics"]["deliveryTemplateId"] == "TPL-1"
    assert response.json()["trade"]["unit"] == "件"
    assert workflow.calls == ["update_terms"]
