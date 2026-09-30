"""实现内部商品草稿到 1688 新版发布参数的适配器边界。"""

from __future__ import annotations

from collections.abc import Mapping

from auto_listing.domain.draft import ProductDraft
from auto_listing.domain.marketplace import NormalizedSchema
from auto_listing.domain.payload import (
    PublishPayload,
    UploadPlan,
    UploadedImageReference,
)
from auto_listing.services.payload_service import build_publish_payload


class AlibabaListingMapper:
    """封装 1688 特有字段结构，使应用编排不依赖具体映射函数。"""

    def map_listing(
        self,
        draft: ProductDraft,
        schema: NormalizedSchema,
        upload_plan: UploadPlan,
        references: Mapping[str, UploadedImageReference],
        raw_schema: Mapping[str, object] | None = None,
        buyer_protection_service_codes: list[str] | None = None,
        custom_delivery_service_code: str | None = None,
        main_video_id: int | None = None,
        intro_video_id: int | None = None,
    ) -> PublishPayload:
        """生成不含认证信息的 1688 新版商品发布参数。"""
        return build_publish_payload(
            draft,
            schema,
            upload_plan,
            references,
            raw_schema,
            buyer_protection_service_codes,
            custom_delivery_service_code,
            main_video_id,
            intro_video_id,
        )
