"""智能详情页服务：管理识别号生成、编辑器URL获取和内容更新。"""

from __future__ import annotations

from datetime import UTC, datetime

from auto_listing.application.ports import IntelligentDetailGateway
from auto_listing.domain.draft import IntelligentDetailPage, ProductDraft


class IntelligentDetailPageService:
    """智能详情页服务：处理识别号、编辑器URL和内容管理。"""

    def __init__(self, client: IntelligentDetailGateway) -> None:
        """注入智能详情页网关依赖。"""
        self._client = client

    def initialize_for_new_product(self, draft: ProductDraft) -> IntelligentDetailPage:
        """为新商品初始化智能详情页。

        流程：
        1. 使用job_id生成recogniseId
        2. 获取编辑器URL
        3. 返回智能详情页元数据

        Args:
            draft: 商品草稿

        Returns:
            初始化后的智能详情页对象
        """
        result = self._client.generate_recognise_id(draft.job_id)
        recognise_id = result["recogniseId"]

        editor_url = self._client.get_intelligent_editor_url(recognise_id=recognise_id)

        return IntelligentDetailPage(
            status="initialized",
            render_mode="intelligent",
            recognise_id=recognise_id,
            page_id=None,
            page_content=None,
            editor_url=editor_url,
            last_updated=datetime.now(UTC),
        )

    def initialize_for_existing_product(self, product_id: int) -> IntelligentDetailPage:
        """为已发布商品初始化智能详情页编辑。

        流程：
        1. 查询商品的pageId和recogniseId
        2. 获取编辑器URL
        3. 返回智能详情页元数据

        Args:
            product_id: 1688商品ID

        Returns:
            初始化后的智能详情页对象
        """
        extendinfo = self._client.get_product_detail_extendinfo(product_id)
        page_id = extendinfo["pageId"]
        recognise_id = extendinfo["recogniseId"]

        editor_url = self._client.get_intelligent_editor_url(
            page_id=page_id,
            recognise_id=recognise_id,
        )

        return IntelligentDetailPage(
            status="initialized",
            render_mode="intelligent",
            recognise_id=recognise_id,
            page_id=page_id,
            page_content=None,
            editor_url=editor_url,
            last_updated=datetime.now(UTC),
        )

    def update_page_content(
        self,
        draft: ProductDraft,
        page_id: str,
        recognise_id: str,
        page_content: str,
    ) -> IntelligentDetailPage:
        """更新智能详情页内容（接收编辑器PostMessage）。

        Args:
            draft: 商品草稿
            page_id: 页面ID
            recognise_id: 识别号
            page_content: 编辑器返回的HTML内容

        Returns:
            更新后的智能详情页对象
        """
        if (
            draft.intelligent_detail is not None
            and draft.intelligent_detail.recognise_id
            and draft.intelligent_detail.recognise_id != recognise_id
        ):
            raise ValueError("recognise_id 与当前任务初始化结果不一致")

        if draft.intelligent_detail is None:
            intelligent_detail = IntelligentDetailPage()
        else:
            intelligent_detail = draft.intelligent_detail

        intelligent_detail.page_id = page_id
        intelligent_detail.recognise_id = recognise_id
        intelligent_detail.page_content = page_content
        intelligent_detail.status = "completed"
        intelligent_detail.render_mode = "intelligent"
        intelligent_detail.downgrade_reason = None
        intelligent_detail.downgraded_at = None
        intelligent_detail.last_updated = datetime.now(UTC)

        return intelligent_detail
