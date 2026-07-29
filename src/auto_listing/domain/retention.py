"""定义新任务流水线的状态化数据保留策略。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from auto_listing.domain.task import ListingTask, TaskState


@dataclass(frozen=True, slots=True)
class TaskRetentionPolicy:
    """按任务状态计算可审计且可配置的自动清理时间。"""

    active_ttl: timedelta = timedelta(days=7)
    published_ttl: timedelta = timedelta(days=30)
    rejected_ttl: timedelta = timedelta(days=14)

    def __post_init__(self) -> None:
        """拒绝会让任务立即过期的非正期限。"""
        for name, value in (
            ("active_ttl", self.active_ttl),
            ("published_ttl", self.published_ttl),
            ("rejected_ttl", self.rejected_ttl),
        ):
            if value <= timedelta(0):
                raise ValueError(f"{name} 必须大于零")

    def apply(self, task: ListingTask, *, now: datetime) -> ListingTask:
        """返回带当前状态保留截止时间的新任务副本。"""
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("保留期限计算时间必须包含时区")
        if task.state in {TaskState.PUBLISHING, TaskState.PUBLISH_UNKNOWN}:
            deadline = None
        elif task.state is TaskState.PUBLISHED:
            deadline = now + self.published_ttl
        elif task.state is TaskState.PUBLISH_REJECTED:
            deadline = now + self.rejected_ttl
        else:
            deadline = now + self.active_ttl
        return task.model_copy(update={"retention_until": deadline})
