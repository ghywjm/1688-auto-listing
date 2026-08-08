"""测试图片优化服务的业务逻辑。"""

from datetime import UTC, datetime

import pytest

from auto_listing.domain.draft import (
    DraftCategory,
    DraftImages,
    ImageOptimizationTarget,
    ProductDraft,
    create_product_draft,
)
from auto_listing.services.image_optimization_service import ImageOptimizationService


@pytest.fixture
def service() -> ImageOptimizationService:
    """创建图片优化服务实例。"""
    return ImageOptimizationService()


@pytest.fixture
def draft() -> ProductDraft:
    """创建测试用的商品草稿。"""
    category = DraftCategory(
        category_id=123456,
        name="测试类目",
        scene="cbu",
        schema_hash="a" * 64,
    )
    draft = create_product_draft("TEST-JOB-001", category)
    draft = draft.model_copy(
        update={
            "images": DraftImages(
                main_images=["http://example.com/main1.jpg", "http://example.com/main2.jpg"],
                detail_images=["http://example.com/detail1.jpg", "http://example.com/detail2.jpg"],
                sku_images=["http://example.com/sku1.jpg"],
            )
        }
    )
    return draft


def test_submit_optimization_request_creates_review(service: ImageOptimizationService, draft: ProductDraft) -> None:
    """提交优化请求应创建审核状态。"""
    targets = [
        ImageOptimizationTarget(
            slot="主图1",
            reason_tags=["背景杂乱", "色差/偏色"],
            reason_text="背景不够干净，颜色偏暗",
            reference_images=["http://example.com/ref1.jpg"],
        ),
        ImageOptimizationTarget(
            slot="详情图2",
            reason_tags=["细节模糊"],
            reason_text="",
            reference_images=[],
        ),
    ]

    updated = service.submit_optimization_request(draft, targets)

    assert updated.image_review is not None
    assert updated.image_review.status == "optimizing"
    assert len(updated.image_review.optimization_targets) == 2
    assert updated.image_review.optimization_targets[0].slot == "主图1"
    assert updated.image_review.optimization_targets[1].slot == "详情图2"
    assert updated.image_review.reviewed_at is not None


def test_submit_optimization_request_rejects_empty_targets(
    service: ImageOptimizationService, draft: ProductDraft
) -> None:
    """提交空的优化目标应抛出异常。"""
    with pytest.raises(ValueError, match="优化目标不能为空"):
        service.submit_optimization_request(draft, [])


def test_submit_optimization_request_validates_slot_names(
    service: ImageOptimizationService, draft: ProductDraft
) -> None:
    """提交无效的槽位名应抛出异常。"""
    targets = [
        ImageOptimizationTarget(
            slot="无效槽位123",
            reason_tags=["测试"],
            reason_text="",
            reference_images=[],
        )
    ]

    with pytest.raises(ValueError, match="无效的槽位名称"):
        service.submit_optimization_request(draft, targets)


def test_approve_images_marks_status(service: ImageOptimizationService, draft: ProductDraft) -> None:
    """审核通过应标记为approved状态。"""
    updated = service.approve_images(draft)

    assert updated.image_review is not None
    assert updated.image_review.status == "approved"
    assert len(updated.image_review.optimization_targets) == 0
    assert updated.image_review.reviewed_at is not None


def test_get_slot_to_url_mapping(service: ImageOptimizationService, draft: ProductDraft) -> None:
    """应正确构建槽位到URL的映射表。"""
    mapping = service.get_slot_to_url_mapping(draft)

    assert mapping["主图1"] == "http://example.com/main1.jpg"
    assert mapping["主图2"] == "http://example.com/main2.jpg"
    assert mapping["详情图1"] == "http://example.com/detail1.jpg"
    assert mapping["详情图2"] == "http://example.com/detail2.jpg"
    assert mapping["SKU图1"] == "http://example.com/sku1.jpg"
    assert len(mapping) == 5


def test_update_image_by_slot_main_image(service: ImageOptimizationService, draft: ProductDraft) -> None:
    """应正确更新主图槽位。"""
    updated = service.update_image_by_slot(draft, "主图2", "http://example.com/new-main2.jpg")

    assert updated.images.main_images[0] == "http://example.com/main1.jpg"
    assert updated.images.main_images[1] == "http://example.com/new-main2.jpg"
    assert updated.images.detail_images == draft.images.detail_images
    assert updated.images.sku_images == draft.images.sku_images


def test_update_image_by_slot_detail_image(service: ImageOptimizationService, draft: ProductDraft) -> None:
    """应正确更新详情图槽位。"""
    updated = service.update_image_by_slot(draft, "详情图1", "http://example.com/new-detail1.jpg")

    assert updated.images.detail_images[0] == "http://example.com/new-detail1.jpg"
    assert updated.images.detail_images[1] == "http://example.com/detail2.jpg"
    assert updated.images.main_images == draft.images.main_images
    assert updated.images.sku_images == draft.images.sku_images


def test_update_image_by_slot_sku_image(service: ImageOptimizationService, draft: ProductDraft) -> None:
    """应正确更新SKU图槽位。"""
    updated = service.update_image_by_slot(draft, "SKU图1", "http://example.com/new-sku1.jpg")

    assert updated.images.sku_images[0] == "http://example.com/new-sku1.jpg"
    assert updated.images.main_images == draft.images.main_images
    assert updated.images.detail_images == draft.images.detail_images


def test_update_image_by_slot_invalid_slot(service: ImageOptimizationService, draft: ProductDraft) -> None:
    """更新无效槽位应抛出异常。"""
    with pytest.raises(ValueError, match="无法识别的槽位名"):
        service.update_image_by_slot(draft, "无效槽位", "http://example.com/new.jpg")


def test_update_image_by_slot_out_of_range(service: ImageOptimizationService, draft: ProductDraft) -> None:
    """更新超出范围的槽位应抛出异常。"""
    with pytest.raises(ValueError, match="超出主图范围"):
        service.update_image_by_slot(draft, "主图99", "http://example.com/new.jpg")
