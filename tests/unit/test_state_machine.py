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
    }
