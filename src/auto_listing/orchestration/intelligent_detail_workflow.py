"""智能详情页工作流：协调服务层、仓库和草稿更新。"""

from __future__ import annotations

from auto_listing.adapters.draft_repository import DraftRepository
from auto_listing.application.ports import TaskRepository
from auto_listing.domain.draft import IntelligentDetailPage, ProductDraft
from auto_listing.services.intelligent_detail_service import IntelligentDetailPageService


class IntelligentDetailWorkflow:
    """智能详情页工作流：管理初始化、内容提交和草稿持久化。"""

    def __init__(
        self,
        task_repository: TaskRepository,
        draft_repository: DraftRepository,
        intelligent_detail_service: IntelligentDetailPageService,
    ) -> None:
        """注入任务仓库、草稿仓库和智能详情页服务依赖。"""
        self._task_repository = task_repository
        self._draft_repository = draft_repository
        self._service = intelligent_detail_service

    def initialize_for_new_product(self, job_id: str) -> IntelligentDetailPage:
        """为新商品初始化智能详情页并更新草稿。

        流程：
        1. 加载任务和草稿
        2. 调用服务生成recogniseId和编辑器URL
        3. 更新草稿并保存
        4. 返回智能详情页元数据

        Args:
            job_id: 任务ID

        Returns:
            初始化后的智能详情页对象
        """
        task = self._task_repository.load(job_id)
        draft = self._draft_repository.load(task.output_dir)

        intelligent_detail = self._service.initialize_for_new_product(draft)

        draft.intelligent_detail = intelligent_detail
        self._draft_repository.save(task.output_dir, draft)

        return intelligent_detail

    def submit_content(
        self,
        job_id: str,
        page_id: str,
        recognise_id: str,
        page_content: str,
    ) -> ProductDraft:
        """接收编辑器PostMessage并更新草稿。

        流程：
        1. 加载任务和草稿
        2. 调用服务更新智能详情页内容
        3. 更新草稿并保存
        4. 返回完整草稿

        Args:
            job_id: 任务ID
            page_id: 页面ID
            recognise_id: 识别号
            page_content: 编辑器返回的HTML内容

        Returns:
            更新后的完整草稿
        """
        task = self._task_repository.load(job_id)
        draft = self._draft_repository.load(task.output_dir)

        intelligent_detail = self._service.update_page_content(
            draft,
            page_id,
            recognise_id,
            page_content,
        )

        draft.intelligent_detail = intelligent_detail
        self._draft_repository.save(task.output_dir, draft)

        return draft
