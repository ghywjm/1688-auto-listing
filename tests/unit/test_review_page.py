"""验证本地商品审核页面展示任务、草稿分区和编辑脚本。"""

from pathlib import Path

from fastapi.testclient import TestClient

from auto_listing.domain.draft import (
    DraftAttribute,
    DraftCategory,
    DraftImages,
    DraftSaleProperty,
    DraftSaleValue,
    DraftSku,
    ProductDraft,
    create_product_draft,
)
from auto_listing.domain.marketplace import SchemaOption
from auto_listing.storage.job_store import JobStore
from auto_listing.web.server import create_app


class PageDraftWorkflow:
    """为页面测试提供固定内部商品草稿。"""

    def __init__(self) -> None:
        """初始化包含标题候选的测试草稿。"""
        self.draft = create_product_draft(
            "JOB-1",
            DraftCategory(
                category_id=1001,
                name="保温杯",
                scene="popular",
                schema_hash="A" * 64,
            ),
            title_candidates=["标题甲", "标题乙"],
            selected_title="标题甲",
            attributes={
                "material": DraftAttribute(
                    name="material",
                    property_id=1,
                    label="材质",
                    ui_type="select",
                    field_type="string",
                    required=True,
                    options=[SchemaOption(value="paper", text="纸质")],
                    value="paper",
                    text="纸质",
                )
            },
            sale_properties={
                "color": DraftSaleProperty(
                    name="color",
                    property_id=2,
                    label="颜色",
                    required=True,
                    support_img=True,
                    options=[
                        SchemaOption(value="white", text="白色"),
                        SchemaOption(value="brown", text="牛皮色"),
                    ],
                    values=[DraftSaleValue(value="white", text="白色")],
                )
            },
            skus=[
                DraftSku(
                    combination_key='color="white"',
                    sale_values={"color": "white"},
                    price="9.90",
                    stock=20,
                    sku_code="SKU-1",
                    image_url="https://img.example.com/sku.jpg",
                )
            ],
            images=DraftImages(
                image_urls_id=["1", "1", "1"],
                main_images=["https://img.example.com/main.jpg"],
                detail_images=["https://img.example.com/detail.jpg"],
                sku_images=["https://img.example.com/sku.jpg"],
            ),
            logistics={"deliveryTemplateId": "TPL-1"},
            trade={"unit": "件"},
        )

    def initialize(self, job_id: str) -> ProductDraft:
        """返回固定测试草稿。"""
        return self.draft


def test_review_page_shows_job_draft_and_all_main_sections(tmp_path: Path) -> None:
    """验证审核链接展示任务状态、远程 ID 和全部关键编辑区域。"""
    store = JobStore(tmp_path)
    record = store.create("JOB-1")
    store.save(
        record.model_copy(update={"remote_ids": {"bailian_task_id": "resp-1"}}),
        expected_revision=record.revision,
    )
    client = TestClient(create_app(store, draft_workflow=PageDraftWorkflow()))

    response = client.get("/jobs/JOB-1")

    assert response.status_code == 200
    assert "JOB-1" in response.text
    assert "resp-1" in response.text
    assert "标题与候选" in response.text
    assert "普通属性" in response.text
    assert "销售属性与 SKU" in response.text
    assert "主图、详情图与 SKU 图" in response.text
    assert "/static/job_review.js" in response.text


def test_review_page_exposes_all_manual_edit_controls(tmp_path: Path) -> None:
    """验证人工暂停点在本地页面都有可编辑控件。"""
    store = JobStore(tmp_path)
    store.create("JOB-1")
    client = TestClient(create_app(store, draft_workflow=PageDraftWorkflow()))

    response = client.get("/jobs/JOB-1")

    assert response.status_code == 200
    assert 'id="sale-properties-form"' in response.text
    assert 'data-sale-property="color"' in response.text
    assert 'id="save-sale-properties"' in response.text
    assert 'data-sku-field="price"' in response.text
    assert 'id="save-skus"' in response.text
    assert 'id="main-images"' in response.text
    assert 'id="detail-images"' in response.text
    assert 'id="sku-images"' in response.text
    assert 'id="save-image-groups"' in response.text
    assert 'id="logistics-json"' in response.text
    assert 'id="trade-json"' in response.text
    assert 'id="save-terms"' in response.text
    assert 'id="prepare-payload"' in response.text
    assert "准备发布参数" in response.text


def test_review_page_script_saves_all_edit_sections_with_revision() -> None:
    """验证页面脚本调用各草稿写接口时都会携带当前 revision。"""
    script = Path("src/auto_listing/static/job_review.js").read_text(encoding="utf-8")

    assert '"/sale-properties"' in script
    assert '"/skus"' in script
    assert '"/image-groups"' in script
    assert '"/terms"' in script
    assert script.count("revision: currentRevision()") >= 6


def test_review_page_returns_404_for_missing_job(tmp_path: Path) -> None:
    """验证不存在的任务审核链接返回 404 而不是空白页面。"""
    client = TestClient(create_app(JobStore(tmp_path), draft_workflow=PageDraftWorkflow()))

    response = client.get("/jobs/MISSING")

    assert response.status_code == 404


def test_review_page_prefers_persisted_local_images(tmp_path: Path) -> None:
    """存在本地化图片时，审核页预览必须走受限本地图片路由。"""
    store = JobStore(tmp_path)
    store.create("JOB-1")
    image_path = tmp_path / "JOB-1" / "images" / "original" / "main-01.png"
    image_path.parent.mkdir(parents=True)
    image_path.write_bytes(b"image")
    (tmp_path / "JOB-1" / "images" / "local_groups.json").write_text(
        '{"main_images": ["images/original/main-01.png"], "detail_images": [], "sku_images": []}',
        encoding="utf-8",
    )
    client = TestClient(create_app(store, draft_workflow=PageDraftWorkflow()))

    response = client.get("/jobs/JOB-1")

    assert response.status_code == 200
    assert "/jobs/JOB-1/images/main-01.png" in response.text
    assert client.get("/jobs/JOB-1/images/main-01.png").status_code == 200
