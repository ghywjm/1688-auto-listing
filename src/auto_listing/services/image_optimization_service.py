"""处理图片人工审核和优化请求的业务逻辑。"""

from datetime import UTC, datetime

from auto_listing.domain.draft import (
    DraftImageReview,
    DraftImages,
    ImageOptimizationTarget,
    ProductDraft,
)


class ImageOptimizationService:
    """管理图片审核状态和优化目标的业务规则。"""

    def submit_optimization_request(
        self,
        draft: ProductDraft,
        targets: list[ImageOptimizationTarget],
    ) -> ProductDraft:
        """标记需要优化的图片槽位并更新草稿。"""
        if not targets:
            raise ValueError("优化目标不能为空")

        # 验证槽位名称格式
        valid_prefixes = ("主图", "详情图", "SKU图")
        for target in targets:
            if not any(target.slot.startswith(prefix) for prefix in valid_prefixes):
                raise ValueError(f"无效的槽位名称: {target.slot}")

        # 创建审核状态
        image_review = DraftImageReview(
            status="optimizing",
            optimization_targets=targets,
            reviewed_at=datetime.now(UTC),
        )

        return draft.model_copy(update={"image_review": image_review})

    def approve_images(self, draft: ProductDraft) -> ProductDraft:
        """审核通过，标记图片可用于下一阶段。"""
        image_review = DraftImageReview(
            status="approved",
            optimization_targets=[],
            reviewed_at=datetime.now(UTC),
        )

        return draft.model_copy(update={"image_review": image_review})

    def get_slot_to_url_mapping(self, draft: ProductDraft) -> dict[str, str]:
        """构建槽位名到图片URL的映射表。"""
        mapping: dict[str, str] = {}

        for index, url in enumerate(draft.images.main_images, start=1):
            mapping[f"主图{index}"] = url

        for index, url in enumerate(draft.images.detail_images, start=1):
            mapping[f"详情图{index}"] = url

        for index, url in enumerate(draft.images.sku_images, start=1):
            mapping[f"SKU图{index}"] = url

        return mapping

    def update_image_by_slot(
        self,
        draft: ProductDraft,
        slot: str,
        new_url: str,
    ) -> ProductDraft:
        """按槽位名更新图片URL。"""
        images = draft.images

        if slot.startswith("主图"):
            index = int(slot[2:]) - 1
            if index < 0 or index >= len(images.main_images):
                raise ValueError(f"槽位 {slot} 超出主图范围")
            main_images = list(images.main_images)
            main_images[index] = new_url
            updated_images = images.model_copy(update={"main_images": main_images})

        elif slot.startswith("详情图"):
            index = int(slot[3:]) - 1
            if index < 0 or index >= len(images.detail_images):
                raise ValueError(f"槽位 {slot} 超出详情图范围")
            detail_images = list(images.detail_images)
            detail_images[index] = new_url
            updated_images = images.model_copy(update={"detail_images": detail_images})

        elif slot.startswith("SKU图"):
            # "SKU图" 是3个字符，但是 "SKU" 本身也算3个字符
            # "SKU图1" -> 跳过 "SKU" (3) + "图" (1) = 4
            index = int(slot[4:]) - 1
            if index < 0 or index >= len(images.sku_images):
                raise ValueError(f"槽位 {slot} 超出SKU图范围")
            sku_images = list(images.sku_images)
            sku_images[index] = new_url
            updated_images = images.model_copy(update={"sku_images": sku_images})

        else:
            raise ValueError(f"无法识别的槽位名: {slot}")

        return draft.model_copy(update={"images": updated_images})
