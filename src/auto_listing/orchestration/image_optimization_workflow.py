"""编排图片人工审核和优化的工作流。"""

from auto_listing.application.ports import DraftRepository, TaskRepository
from auto_listing.domain.draft import ImageOptimizationTarget, ProductDraft
from auto_listing.services.image_optimization_service import ImageOptimizationService


class ImageOptimizationWorkflow:
    """协调图片审核、优化请求和草稿更新。"""

    def __init__(
        self,
        task_repository: TaskRepository,
        draft_repository: DraftRepository,
        service: ImageOptimizationService,
    ) -> None:
        """保存任务、草稿仓储和优化服务。"""
        self._task_repository = task_repository
        self._draft_repository = draft_repository
        self._service = service

    def submit_optimization(
        self,
        job_id: str,
        targets: list[ImageOptimizationTarget],
    ) -> ProductDraft:
        """提交图片优化请求并更新草稿状态。"""
        # 加载任务和草稿
        self._task_repository.load(job_id)
        draft = self._draft_repository.load(job_id)

        # 标记优化目标
        updated = self._service.submit_optimization_request(draft, targets)

        # 保存草稿（乐观锁）
        return self._draft_repository.save(updated, expected_revision=draft.revision)

    def approve_images(self, job_id: str) -> ProductDraft:
        """审核通过，标记图片已确认。"""
        # 加载任务和草稿
        self._task_repository.load(job_id)
        draft = self._draft_repository.load(job_id)

        # 标记审核通过
        updated = self._service.approve_images(draft)

        # 保存草稿（乐观锁）
        return self._draft_repository.save(updated, expected_revision=draft.revision)
