"""定义自动上架任务聚合与严格状态机。"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, Field

from auto_listing.domain.errors import InvalidStateTransitionError


class TaskState(StrEnum):
    """表示属性工作流接入后的自动流水线顶层阶段。"""

    CREATED = "CREATED"
    CONTEXT_READY = "CONTEXT_READY"
    WORKFLOWS_RUNNING = "WORKFLOWS_RUNNING"
    WORKFLOW_FAILED = "WORKFLOW_FAILED"
    WORKFLOW_STOPPED = "WORKFLOW_STOPPED"
    RESULTS_READY = "RESULTS_READY"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    DRAFT_READY = "DRAFT_READY"
    ASSET_PREPARING = "ASSET_PREPARING"
    READY_FOR_PUBLISH = "READY_FOR_PUBLISH"
    PUBLISHING = "PUBLISHING"
    PUBLISHED = "PUBLISHED"
    PUBLISH_REJECTED = "PUBLISH_REJECTED"
    PUBLISH_UNKNOWN = "PUBLISH_UNKNOWN"


MANUAL_TASK_DELETION_STATES = frozenset(
    {
        TaskState.CREATED,
        TaskState.REVIEW_REQUIRED,
        TaskState.WORKFLOW_FAILED,
        TaskState.WORKFLOW_STOPPED,
        TaskState.DRAFT_READY,
        TaskState.READY_FOR_PUBLISH,
        TaskState.PUBLISH_REJECTED,
    }
)

RUNNING_TASK_STATES = frozenset(
    {
        TaskState.CONTEXT_READY,
        TaskState.WORKFLOWS_RUNNING,
        TaskState.RESULTS_READY,
        TaskState.ASSET_PREPARING,
        TaskState.PUBLISHING,
    }
)


def manual_task_delete_block_reason(state: TaskState) -> str | None:
    """返回任务不能手动删除的服务端原因；可删除时返回空值。"""
    if state in MANUAL_TASK_DELETION_STATES:
        return None
    if state in RUNNING_TASK_STATES:
        return "任务运行中，禁止删除"
    if state is TaskState.PUBLISH_UNKNOWN:
        return "发布结果未知，必须先人工核查"
    if state is TaskState.PUBLISHED:
        return "已发布任务禁止删除，本地删除不会删除 1688 商品"
    return f"任务状态 {state.value} 不允许删除"


TASK_TRANSITIONS: dict[TaskState, frozenset[TaskState]] = {
    TaskState.CREATED: frozenset({TaskState.CONTEXT_READY}),
    TaskState.CONTEXT_READY: frozenset(
        {TaskState.WORKFLOWS_RUNNING, TaskState.WORKFLOW_FAILED, TaskState.WORKFLOW_STOPPED}
    ),
    TaskState.WORKFLOWS_RUNNING: frozenset(
        {TaskState.RESULTS_READY, TaskState.WORKFLOW_FAILED, TaskState.WORKFLOW_STOPPED}
    ),
    TaskState.WORKFLOW_FAILED: frozenset(
        {TaskState.WORKFLOWS_RUNNING, TaskState.WORKFLOW_STOPPED}
    ),
    TaskState.WORKFLOW_STOPPED: frozenset(),
    TaskState.RESULTS_READY: frozenset({TaskState.DRAFT_READY}),
    TaskState.DRAFT_READY: frozenset({TaskState.ASSET_PREPARING}),
    TaskState.ASSET_PREPARING: frozenset({TaskState.DRAFT_READY, TaskState.READY_FOR_PUBLISH}),
    TaskState.READY_FOR_PUBLISH: frozenset({TaskState.DRAFT_READY, TaskState.PUBLISHING}),
    TaskState.PUBLISHING: frozenset(
        {
            TaskState.PUBLISHED,
            TaskState.PUBLISH_REJECTED,
            TaskState.PUBLISH_UNKNOWN,
        }
    ),
    TaskState.PUBLISHED: frozenset(),
    TaskState.PUBLISH_REJECTED: frozenset({TaskState.DRAFT_READY}),
    TaskState.PUBLISH_UNKNOWN: frozenset({TaskState.PUBLISHED, TaskState.PUBLISH_REJECTED}),
}

# 人工接管只能发生在尚未开始发布的阶段，停止和未知结果不可绕过。
for _state in (
    TaskState.CREATED, TaskState.CONTEXT_READY, TaskState.WORKFLOWS_RUNNING,
    TaskState.WORKFLOW_FAILED, TaskState.RESULTS_READY, TaskState.DRAFT_READY,
    TaskState.ASSET_PREPARING, TaskState.READY_FOR_PUBLISH, TaskState.PUBLISH_REJECTED,
):
    TASK_TRANSITIONS[_state] = TASK_TRANSITIONS[_state] | {TaskState.REVIEW_REQUIRED}
TASK_TRANSITIONS[TaskState.REVIEW_REQUIRED] = frozenset({TaskState.DRAFT_READY, TaskState.WORKFLOW_STOPPED})


class ListingTask(BaseModel):
    """保存新流水线唯一任务状态和持久化版本。"""

    task_id: str = Field(pattern=r"^[A-Za-z0-9_-]+$")
    shop_id: str = Field(default="jumiao", frozen=True)
    state: TaskState = TaskState.CREATED
    revision: int = Field(default=0, ge=0)
    created_at: datetime
    updated_at: datetime
    retention_until: datetime | None = None
    active_payload_sha256: str | None = None
    published_item_id: str | None = None
    last_error: str | None = None
    album_name: str | None = None
    auto_publish: bool = True
    automation_failure_count: int = Field(default=0, ge=0)
    automation_halted: bool = False


class TaskStateEvent(BaseModel):
    """记录一次已与任务保存同事务提交的状态变化。"""

    event_id: int = Field(gt=0)
    task_id: str
    from_state: TaskState | None
    to_state: TaskState
    revision: int = Field(ge=0)
    occurred_at: datetime


def create_listing_task(
    task_id: str,
    now: datetime | None = None,
    *,
    auto_publish: bool = True,
    shop_id: str = "jumiao",
) -> ListingTask:
    """创建 revision 为零的新流水线任务。"""
    current = now or datetime.now(UTC)
    return ListingTask(
        task_id=task_id,
        shop_id=shop_id,
        created_at=current,
        updated_at=current,
        auto_publish=auto_publish,
    )


def transition_task_state(current: TaskState, target: TaskState) -> TaskState:
    """校验新流水线状态迁移，不允许跳过中间业务不变量。"""
    if target not in TASK_TRANSITIONS[current]:
        raise InvalidStateTransitionError(f"任务状态不允许从 {current.value} 迁移到 {target.value}")
    return target
