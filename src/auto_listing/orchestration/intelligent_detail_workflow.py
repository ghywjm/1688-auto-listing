"""编排智能详情页初始化和内容提交，供 V2 路由在准备发布参数前调用。"""

from __future__ import annotations

from datetime import UTC, datetime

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

        try:
            intelligent_detail = self._service.initialize_for_new_product(draft)
        except Exception as exc:
            # 智能详情是增强能力。外部初始化失败时记录降级，但保留原异常供调用方展示。
            try:
                self._save_downgrade(draft, f"初始化失败: {exc}")
            except Exception:
                pass
            raise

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

    def downgrade(self, job_id: str, reason: str) -> ProductDraft:
        """记录智能详情降级，并继续使用传统详情图发布。"""
        self._task_repository.load(job_id)
        draft = self._draft_repository.load(job_id)
        return self._save_downgrade(draft, reason)

    def _save_downgrade(self, draft: ProductDraft, reason: str) -> ProductDraft:
        """将降级元数据写入草稿并通过 revision CAS 保存。"""
        current = draft.intelligent_detail or IntelligentDetailPage()
        intelligent_detail = current.model_copy(
            update={
                "status": "downgraded",
                "render_mode": "traditional_images",
                "downgrade_reason": reason.strip(),
                "downgraded_at": datetime.now(UTC),
                "last_updated": datetime.now(UTC),
            }
        )
        updated = draft.model_copy(update={"intelligent_detail": intelligent_detail})
        return self._draft_repository.save(updated, expected_revision=draft.revision)
