"""校验并执行商品任务的顶层状态迁移。"""

from auto_listing.domain.errors import InvalidStateTransitionError
from auto_listing.domain.states import JobState


ALLOWED_TRANSITIONS: dict[JobState, frozenset[JobState]] = {
    JobState.CREATED: frozenset({JobState.WAITING_CATEGORY_SELECTION, JobState.FAILED}),
    JobState.WAITING_CATEGORY_SELECTION: frozenset({JobState.WORKFLOWS_RUNNING, JobState.FAILED}),
    JobState.WORKFLOWS_RUNNING: frozenset(
        {JobState.WAITING_ATTRIBUTES, JobState.DRAFT_REVIEW, JobState.FAILED}
    ),
    JobState.WAITING_ATTRIBUTES: frozenset({JobState.DRAFT_REVIEW, JobState.FAILED}),
    JobState.DRAFT_REVIEW: frozenset(
        {JobState.WAITING_ATTRIBUTES, JobState.ASSET_PREPARING, JobState.FAILED}
    ),
    JobState.ASSET_PREPARING: frozenset(
        {JobState.READY_FOR_PUBLISH, JobState.DRAFT_REVIEW, JobState.FAILED}
    ),
    JobState.READY_FOR_PUBLISH: frozenset(
        {JobState.DRAFT_REVIEW, JobState.PUBLISHING, JobState.FAILED}
    ),
    JobState.PUBLISHING: frozenset(
        {
            JobState.PUBLISHED,
            JobState.PUBLISH_REJECTED,
            JobState.PUBLISH_UNKNOWN,
        }
    ),
    JobState.PUBLISHED: frozenset(),
    JobState.PUBLISH_REJECTED: frozenset({JobState.DRAFT_REVIEW}),
    JobState.PUBLISH_UNKNOWN: frozenset({JobState.PUBLISHED, JobState.PUBLISH_REJECTED}),
    # 仅当已保存远程结果被成功重新解析时，编排器会把失败任务恢复到人工属性阶段。
    JobState.FAILED: frozenset({JobState.WAITING_ATTRIBUTES}),
}


def transition_job_state(current: JobState, target: JobState) -> JobState:
    """在迁移合法时返回目标状态，否则抛出中文领域异常。"""
    if target not in ALLOWED_TRANSITIONS[current]:
        raise InvalidStateTransitionError(f"任务状态不允许从 {current.value} 迁移到 {target.value}")
    return target
