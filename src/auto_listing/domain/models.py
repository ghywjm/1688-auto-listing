"""定义任务持久化使用的 Pydantic 领域模型和创建函数。"""

from __future__ import annotations

from datetime import UTC, datetime

from pydantic import BaseModel, Field

from auto_listing.domain.states import BranchState, JobState


BRANCH_NAMES = (
    "category",
    "schema",
    "title",
    "images",
    "attributes",
    "assets",
    "payload",
    "publish",
)


class JobRecord(BaseModel):
    """记录单个商品任务的顶层状态、分支状态和持久化版本。"""

    job_id: str
    state: JobState = JobState.CREATED
    branches: dict[str, BranchState]
    revision: int = Field(default=0, ge=0)
    created_at: datetime
    updated_at: datetime
    remote_ids: dict[str, str] = Field(default_factory=dict)
    active_payload_sha256: str | None = None
    published_item_id: str | None = None
    last_error: str | None = None


def create_job_record(job_id: str, now: datetime | None = None) -> JobRecord:
    """创建包含全部流程分支和统一时间戳的新任务记录。"""
    current_time = now or datetime.now(UTC)
    branches = {name: BranchState.NOT_STARTED for name in BRANCH_NAMES}
    return JobRecord(
        job_id=job_id,
        branches=branches,
        created_at=current_time,
        updated_at=current_time,
    )
