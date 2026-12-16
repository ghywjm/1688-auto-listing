"""预演或执行已过期任务元数据与文件产物清理。"""

from __future__ import annotations

from datetime import UTC, datetime

from pydantic import BaseModel, Field

from auto_listing.application.ports import TaskArtifactCleaner, TaskRepository
from auto_listing.domain.task import ListingTask
from auto_listing.domain.errors import TaskDeletionNotAllowedError


class TaskCleanupReport(BaseModel):
    """记录一次有上限的任务清理结果。"""

    dry_run: bool
    shop_id: str | None = None
    evaluated_at: datetime
    candidate_task_ids: list[str] = Field(default_factory=list)
    deleted_task_ids: list[str] = Field(default_factory=list)
    skipped_task_ids: list[str] = Field(default_factory=list)
    artifact_errors: dict[str, str] = Field(default_factory=dict)


class TaskCleanupService:
    """协调仓储条件删除和任务目录清理，不处理发布保护状态。"""

    def __init__(
        self,
        task_repository: TaskRepository,
        artifact_repository: TaskArtifactCleaner,
        input_repository: TaskArtifactCleaner | None = None,
        image_generation_repository=None,
    ) -> None:
        """保存结构化任务仓储，以及输出和可选输入目录清理器。"""
        self.task_repository = task_repository
        self.artifact_repository = artifact_repository
        self.input_repository = input_repository
        self.image_generations = image_generation_repository

    def _images_running(self, task_id):
        """阻止仍有远端执行或未知创建结果的商品被删除。"""
        return self.image_generations is not None and any(
            value.phase not in {"stopped", "create_failed"} and
            (value.remote is None or value.remote.status not in {"done", "failed", "stopped"})
            for value in self.image_generations.list(task_id)
        )

    def run(
        self,
        *,
        now: datetime | None = None,
        dry_run: bool = True,
        limit: int = 100,
        shop_id: str | None = None,
    ) -> TaskCleanupReport:
        """默认仅预演；确认执行时先条件删除元数据，再幂等删除目录。"""
        evaluated_at = now or datetime.now(UTC)
        candidates = self.task_repository.list_expired(evaluated_at, limit=limit, shop_id=shop_id)
        report = TaskCleanupReport(
            dry_run=dry_run,
            shop_id=shop_id,
            evaluated_at=evaluated_at,
            candidate_task_ids=[task.task_id for task in candidates],
        )
        if dry_run:
            return report
        for task in candidates:
            if self._images_running(task.task_id):
                report.skipped_task_ids.append(task.task_id)
                continue
            if not self.task_repository.delete_expired(task.task_id, evaluated_at, shop_id=shop_id):
                report.skipped_task_ids.append(task.task_id)
                continue
            report.deleted_task_ids.append(task.task_id)
            try:
                self._delete_local_data(task.task_id)
            except Exception as exc:
                report.artifact_errors[task.task_id] = str(exc)
        return report

    def delete_manual(self, task_id: str, *, expected_revision: int) -> ListingTask:
        """删除已确认的静止未发布任务，并幂等清理其本地产物。"""
        if self._images_running(task_id):
            raise TaskDeletionNotAllowedError("生图仍在执行或停止尚未确认，请先停止生图再删除任务")
        deleted = self.task_repository.delete_manual(
            task_id,
            expected_revision=expected_revision,
        )
        self._delete_local_data(task_id)
        return deleted

    def _delete_local_data(self, task_id: str) -> None:
        """尽力清理同一任务的输出和输入目录，并汇总所有清理异常。"""
        errors: list[str] = []
        for label, repository in (
            ("输出目录", self.artifact_repository),
            ("输入目录", self.input_repository),
        ):
            if repository is None:
                continue
            try:
                repository.delete_task_artifacts(task_id)
            except Exception as exc:
                errors.append(f"{label}: {exc}")
        if errors:
            raise RuntimeError("；".join(errors))
        if self.image_generations is not None:
            self.image_generations.delete(task_id)
