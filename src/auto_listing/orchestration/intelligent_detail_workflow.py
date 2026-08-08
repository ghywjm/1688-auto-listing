"""编排智能详情页初始化和内容提交，供 V2 路由在准备发布参数前调用。"""

from __future__ import annotations

from auto_listing.application.ports import DraftRepository, TaskRepository
from auto_listing.domain.draft import IntelligentDetailPage, ProductDraft
from auto_listing.services.intelligent_detail_service import IntelligentDetailPageService


class IntelligentDetailWorkflow:
    """在草稿仍可编辑的状态下管理智能详情页的初始化和内容写入。"""

    def __init__(
        self,
        task_repository: TaskRepository,
        draft_repository: DraftRepository,
        intelligent_detail_service: IntelligentDetailPageService,
    ) -> None:
        """保存任务、草稿仓储和智能详情页服务依赖。"""
        self._task_repository = task_repository
        self._draft_repository = draft_repository
        self._service = intelligent_detail_service

    def initialize_for_new_product(self, job_id: str) -> IntelligentDetailPage:
        """为新商品生成识别号、获取编辑器URL，并以乐观锁保存到草稿。"""
        self._task_repository.load(job_id)
        draft = self._draft_repository.load(job_id)

        intelligent_detail = self._service.initialize_for_new_product(draft)

        updated = draft.model_copy(update={"intelligent_detail": intelligent_detail})
        self._draft_repository.save(updated, expected_revision=draft.revision)

        return intelligent_detail

    def submit_content(
        self,
        job_id: str,
        page_id: str,
        recognise_id: str,
        page_content: str,
    ) -> ProductDraft:
        """接收编辑器 PostMessage 内容，并以乐观锁保存到草稿。"""
        self._task_repository.load(job_id)
        draft = self._draft_repository.load(job_id)

        intelligent_detail = self._service.update_page_content(
            draft,
            page_id,
            recognise_id,
            page_content,
        )

        updated = draft.model_copy(update={"intelligent_detail": intelligent_detail})
        return self._draft_repository.save(updated, expected_revision=draft.revision)
