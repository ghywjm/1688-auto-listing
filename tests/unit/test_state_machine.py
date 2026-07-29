"""验证任务状态机只允许设计规格定义的迁移。"""

from datetime import UTC, datetime

import pytest

from auto_listing.domain.errors import InvalidStateTransitionError
from auto_listing.domain.models import create_job_record
from auto_listing.domain.states import BranchState, JobState
from auto_listing.orchestration.state_machine import transition_job_state


def test_transition_created_to_waiting_category() -> None:
    """验证新任务可以进入等待类目选择状态。"""
    assert (
        transition_job_state(
            JobState.CREATED,
            JobState.WAITING_CATEGORY_SELECTION,
        )
        is JobState.WAITING_CATEGORY_SELECTION
    )


def test_transition_created_to_ready_is_rejected() -> None:
    """验证新任务不能跳过全部阶段直接准备发布。"""
    with pytest.raises(InvalidStateTransitionError, match="CREATED"):
        transition_job_state(JobState.CREATED, JobState.READY_FOR_PUBLISH)


def test_publish_states_form_a_closed_side_effect_lifecycle() -> None:
    """验证发布只能从已准备状态进入，并具有成功、拒绝和未知三个终点。"""
    assert (
        transition_job_state(
            JobState.READY_FOR_PUBLISH,
            JobState.PUBLISHING,
        )
        is JobState.PUBLISHING
    )
    for terminal in (
        JobState.PUBLISHED,
        JobState.PUBLISH_REJECTED,
        JobState.PUBLISH_UNKNOWN,
    ):
        assert transition_job_state(JobState.PUBLISHING, terminal) is terminal


def test_published_job_cannot_return_to_editing() -> None:
    """已经成功发布的任务不得通过普通状态迁移重新进入编辑流程。"""
    with pytest.raises(InvalidStateTransitionError, match="PUBLISHED"):
        transition_job_state(JobState.PUBLISHED, JobState.DRAFT_REVIEW)


def test_create_job_record_initializes_all_branches() -> None:
    """验证新任务包含全部流程分支和稳定的初始时间。"""
    now = datetime(2026, 7, 10, 12, 0, tzinfo=UTC)

    record = create_job_record("JOB-001", now=now)

    assert record.state is JobState.CREATED
    assert record.revision == 0
    assert record.created_at == now
    assert record.updated_at == now
    assert record.branches == {
        "category": BranchState.NOT_STARTED,
        "schema": BranchState.NOT_STARTED,
        "title": BranchState.NOT_STARTED,
        "images": BranchState.NOT_STARTED,
        "attributes": BranchState.NOT_STARTED,
        "assets": BranchState.NOT_STARTED,
        "payload": BranchState.NOT_STARTED,
        "publish": BranchState.NOT_STARTED,
    }
