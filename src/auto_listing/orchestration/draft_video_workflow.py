"""编排草稿主图视频和介绍视频来源的写入，供 V2 路由在准备发布参数前调用。"""

from __future__ import annotations

from auto_listing.application.ports import DraftRepository, TaskRepository
from auto_listing.domain.draft import DraftVideos, ProductDraft
from auto_listing.domain.errors import InvalidStateTransitionError
from auto_listing.domain.task import TaskState


class DraftVideoWorkflow:
    """在草稿仍可编辑的状态下安全写入主图视频和介绍视频来源配置。"""

    def __init__(
        self,
        task_repository: TaskRepository,
        draft_repository: DraftRepository,
    ) -> None:
        """保存任务和草稿仓储依赖。"""
        self.task_repository = task_repository
        self.draft_repository = draft_repository

    def set_videos(
        self,
        job_id: str,
        *,
        main_video_url: str | None,
        main_video_local_path: str | None,
        intro_video_url: str | None,
        intro_video_local_path: str | None,
    ) -> ProductDraft:
        """校验任务状态后覆盖草稿视频来源，并以乐观锁保存。"""
        task = self.task_repository.load(job_id)
        if task.state not in {TaskState.DRAFT_READY, TaskState.ASSET_PREPARING}:
            raise InvalidStateTransitionError(
                f"任务处于 {task.state.value}，不能修改视频来源"
            )
        draft = self.draft_repository.load(job_id)
        updated = draft.model_copy(
            update={
                "videos": DraftVideos(
                    main_video_url=main_video_url,
                    main_video_local_path=main_video_local_path,
                    intro_video_url=intro_video_url,
                    intro_video_local_path=intro_video_local_path,
                )
            }
        )
        return self.draft_repository.save(updated, expected_revision=draft.revision)
