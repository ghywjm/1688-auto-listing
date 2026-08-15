"""测试智能详情页功能是否完美融入草稿组装和发布流程。"""

import pytest
from unittest.mock import Mock
from datetime import UTC, datetime

from auto_listing.domain.draft import ProductDraft, IntelligentDetailPage, DraftCategory, DraftImages
from auto_listing.orchestration.intelligent_detail_workflow import IntelligentDetailWorkflow
from auto_listing.services.intelligent_detail_service import IntelligentDetailPageService
from auto_listing.services.payload_service import _build_description
from auto_listing.adapters.alibaba1688_client import Alibaba1688Client


@pytest.fixture
def mock_alibaba_client():
    """模拟1688客户端。"""
    client = Mock(spec=Alibaba1688Client)

    # 模拟生成recogniseId - 返回字典
    client.generate_recognise_id.return_value = {
        "recogniseId": "RECOG-123456",
        "outerBizId": "JOB-2026-0801-TEST"
    }

    # 模拟获取编辑器URL
    client.get_intelligent_editor_url.return_value = "https://editor.1688.com/page?id=123456"

    return client


@pytest.fixture
def mock_task_repository():
    """模拟任务仓储。"""
    repo = Mock()
    repo.load.return_value = Mock(job_id="JOB-2026-0801-TEST")
    return repo


@pytest.fixture
def mock_draft_repository():
    """模拟草稿仓储。"""
    repo = Mock()
    return repo


@pytest.fixture
def sample_draft():
    """创建示例草稿。"""
    return ProductDraft(
        job_id="JOB-2026-0801-TEST",
        revision=1,
        category=DraftCategory(
            category_id=123456,
            name="成人帽",
            scene="default",
            schema_hash="abc123",
        ),
        selected_title="黑胶贝壳帽 防晒遮阳 时尚百搭",
        attributes={},
        sale_properties={},
        skus=[],
        images=DraftImages(
            main_images=["img1.jpg", "img2.jpg"],
            detail_images=["detail1.jpg", "detail2.jpg"],
            sku_images=[],
        ),
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )


class TestIntelligentDetailIntegration:
    """测试智能详情页集成到完整流程。"""

    def test_initialize_intelligent_detail_for_new_product(
        self,
        mock_alibaba_client,
        mock_task_repository,
        mock_draft_repository,
        sample_draft,
    ):
        """测试为新商品初始化智能详情页。"""
        # Arrange
        mock_draft_repository.load.return_value = sample_draft

        service = IntelligentDetailPageService(mock_alibaba_client)
        workflow = IntelligentDetailWorkflow(
            mock_task_repository,
            mock_draft_repository,
            service,
        )

        # Act
        intelligent_detail = workflow.initialize_for_new_product("JOB-2026-0801-TEST")

        # Assert
        assert intelligent_detail.recognise_id == "RECOG-123456"
        assert intelligent_detail.editor_url == "https://editor.1688.com/page?id=123456"
        assert intelligent_detail.page_content is None  # 初始化时内容为空

        # 验证草稿被保存
        mock_draft_repository.save.assert_called_once()
        saved_draft = mock_draft_repository.save.call_args[0][0]
        assert saved_draft.intelligent_detail == intelligent_detail

    def test_submit_intelligent_detail_content(
        self,
        mock_alibaba_client,
        mock_task_repository,
        mock_draft_repository,
        sample_draft,
    ):
        """测试提交智能详情页内容并更新草稿。"""
        # Arrange
        sample_draft.intelligent_detail = IntelligentDetailPage(
            recognise_id="RECOG-123456",
            editor_url="https://editor.1688.com/page?id=123456",
        )
        mock_draft_repository.load.return_value = sample_draft
        mock_draft_repository.save.return_value = sample_draft

        service = IntelligentDetailPageService(mock_alibaba_client)
        workflow = IntelligentDetailWorkflow(
            mock_task_repository,
            mock_draft_repository,
            service,
        )

        html_content = '<div><h1>商品详情</h1><p>这是一款高品质的黑胶贝壳帽</p></div>'

        # Act
        updated_draft = workflow.submit_content(
            "JOB-2026-0801-TEST",
            "PAGE-123",
            "RECOG-123456",
            html_content,
        )

        # Assert
        assert updated_draft.intelligent_detail is not None
        assert updated_draft.intelligent_detail.page_id == "PAGE-123"
        assert updated_draft.intelligent_detail.recognise_id == "RECOG-123456"
        assert updated_draft.intelligent_detail.page_content == html_content
        assert updated_draft.intelligent_detail.last_updated is not None

        # 验证草稿被保存
        mock_draft_repository.save.assert_called_once()

    def test_payload_uses_intelligent_detail_content(self, sample_draft):
        """测试生成发布参数时优先使用智能详情页内容。"""
        # Arrange
        html_content = '<div><h1>商品详情</h1><p>这是智能详情页的内容</p></div>'
        sample_draft.intelligent_detail = IntelligentDetailPage(
            recognise_id="RECOG-123456",
            page_id="PAGE-123",
            page_content=html_content,
            editor_url="https://editor.1688.com/page?id=123456",
            last_updated=datetime.now(UTC),
        )

        url_mapping = {
            "img1.jpg": "https://cbu01.alicdn.com/img/ibank/O1CN01abc123.jpg",
            "img2.jpg": "https://cbu01.alicdn.com/img/ibank/O1CN01def456.jpg",
            "detail1.jpg": "https://cbu01.alicdn.com/img/ibank/O1CN01ghi789.jpg",
            "detail2.jpg": "https://cbu01.alicdn.com/img/ibank/O1CN01jkl012.jpg",
        }

        # Act
        description = _build_description(
            draft=sample_draft,
            url_mapping=url_mapping,
        )

        # Assert
        assert "detailList" in description
        detail_list = description["detailList"]

        assert len(detail_list) == 1
        assert detail_list[0]["title"] == "商品详情"
        assert detail_list[0]["content"] == html_content
        assert detail_list[0]["isRequired"] is True

    def test_payload_falls_back_to_detail_images_when_no_intelligent_detail(
        self, sample_draft
    ):
        """测试当没有智能详情页时，发布参数回退使用详情图。"""
        # Arrange
        sample_draft.intelligent_detail = None  # 没有智能详情页

        url_mapping = {
            "img1.jpg": "https://cbu01.alicdn.com/img/ibank/O1CN01abc123.jpg",
            "img2.jpg": "https://cbu01.alicdn.com/img/ibank/O1CN01def456.jpg",
            "detail1.jpg": "https://cbu01.alicdn.com/img/ibank/O1CN01ghi789.jpg",
            "detail2.jpg": "https://cbu01.alicdn.com/img/ibank/O1CN01jkl012.jpg",
        }

        # Act
        description = _build_description(
            draft=sample_draft,
            url_mapping=url_mapping,
        )

        # Assert
        assert "detailList" in description
        detail_list = description["detailList"]

        assert len(detail_list) == 1
        assert detail_list[0]["title"] == "图文详情"
        assert "<img src=" in detail_list[0]["content"]
        # 验证包含详情图的URL
        assert "O1CN01ghi789" in detail_list[0]["content"]
        assert "O1CN01jkl012" in detail_list[0]["content"]

    def test_downgrade_is_persisted_and_payload_uses_detail_images(
        self,
        mock_alibaba_client,
        mock_task_repository,
        mock_draft_repository,
        sample_draft,
    ):
        """保存失败或主动跳过后保留原因，并明确使用传统详情图。"""
        sample_draft.intelligent_detail = IntelligentDetailPage(
            recognise_id="RECOG-123456",
            page_content="<p>尚未确认的内容</p>",
        )
        mock_draft_repository.load.return_value = sample_draft
        mock_draft_repository.save.side_effect = lambda draft, expected_revision: draft
        workflow = IntelligentDetailWorkflow(
            mock_task_repository,
            mock_draft_repository,
            IntelligentDetailPageService(mock_alibaba_client),
        )

        updated = workflow.downgrade("JOB-2026-0801-TEST", "编辑器保存失败")

        assert updated.intelligent_detail.status == "downgraded"
        assert updated.intelligent_detail.render_mode == "traditional_images"
        assert updated.intelligent_detail.downgrade_reason == "编辑器保存失败"
        assert updated.intelligent_detail.downgraded_at is not None
        description = _build_description(
            updated,
            {
                "detail1.jpg": "img/ibank/detail1.jpg",
                "detail2.jpg": "img/ibank/detail2.jpg",
            },
        )
        assert description["detailList"][0]["title"] == "图文详情"

    def test_initialize_failure_records_downgrade_before_raising(
        self,
        mock_alibaba_client,
        mock_task_repository,
        mock_draft_repository,
        sample_draft,
    ):
        """1688 初始化失败时不丢失降级审计信息。"""
        mock_alibaba_client.generate_recognise_id.side_effect = RuntimeError("1688 unavailable")
        mock_draft_repository.load.return_value = sample_draft
        mock_draft_repository.save.side_effect = lambda draft, expected_revision: draft
        workflow = IntelligentDetailWorkflow(
            mock_task_repository,
            mock_draft_repository,
            IntelligentDetailPageService(mock_alibaba_client),
        )

        with pytest.raises(RuntimeError, match="1688 unavailable"):
            workflow.initialize_for_new_product("JOB-2026-0801-TEST")

        saved = mock_draft_repository.save.call_args.args[0]
        assert saved.intelligent_detail.status == "downgraded"
        assert "初始化失败" in saved.intelligent_detail.downgrade_reason

    def test_intelligent_detail_persists_through_draft_revisions(
        self,
        mock_alibaba_client,
        mock_task_repository,
        mock_draft_repository,
        sample_draft,
    ):
        """测试智能详情页在草稿修订过程中保持一致。"""
        # Arrange
        html_content = '<div><h1>商品详情</h1></div>'
        sample_draft.intelligent_detail = IntelligentDetailPage(
            recognise_id="RECOG-123456",
            page_id="PAGE-123",
            page_content=html_content,
            editor_url="https://editor.1688.com/page?id=123456",
        )

        # 模拟草稿被多次保存和加载
        mock_draft_repository.load.return_value = sample_draft
        mock_draft_repository.save.return_value = sample_draft.model_copy(
            update={"revision": sample_draft.revision + 1}
        )

        service = IntelligentDetailPageService(mock_alibaba_client)
        workflow = IntelligentDetailWorkflow(
            mock_task_repository,
            mock_draft_repository,
            service,
        )

        # Act - 提交新的内容
        new_content = '<div><h1>更新后的商品详情</h1><p>新增内容</p></div>'
        updated_draft = workflow.submit_content(
            "JOB-2026-0801-TEST",
            "PAGE-123",
            "RECOG-123456",
            new_content,
        )

        # Assert
        assert updated_draft.intelligent_detail.page_content == new_content
        assert updated_draft.intelligent_detail.recognise_id == "RECOG-123456"
        # revision应该增加
        assert updated_draft.revision == sample_draft.revision + 1
