"""验证不同任务状态的保留期限和保护规则。"""

from datetime import UTC, datetime, timedelta

import pytest

from auto_listing.domain.retention import TaskRetentionPolicy
from auto_listing.domain.task import TaskState, create_listing_task


def test_task_retention_policy_assigns_state_specific_deadlines() -> None:
    """活跃、已发布和被拒绝任务使用不同期限。"""
    now = datetime(2026, 7, 29, tzinfo=UTC)
    policy = TaskRetentionPolicy(
        active_ttl=timedelta(days=7),
        published_ttl=timedelta(days=30),
        rejected_ttl=timedelta(days=14),
    )
    task = create_listing_task("TASK-1", now)

    assert policy.apply(task, now=now).retention_until == now + timedelta(days=7)
    assert policy.apply(
        task.model_copy(update={"state": TaskState.PUBLISHED}), now=now
    ).retention_until == now + timedelta(days=30)
    assert policy.apply(
        task.model_copy(update={"state": TaskState.PUBLISH_REJECTED}),
        now=now,
    ).retention_until == now + timedelta(days=14)


def test_task_retention_policy_protects_ambiguous_publish_states() -> None:
    """正在发布和结果未知的任务不能被定时清理。"""
    now = datetime(2026, 7, 29, tzinfo=UTC)
    policy = TaskRetentionPolicy()
    task = create_listing_task("TASK-1", now)

    for state in (TaskState.PUBLISHING, TaskState.PUBLISH_UNKNOWN):
        protected = policy.apply(task.model_copy(update={"state": state}), now=now)
        assert protected.retention_until is None


def test_task_retention_policy_rejects_naive_clock() -> None:
    """保留期限必须使用带时区时间，避免跨时区比较错误。"""
    naive_now = datetime(2026, 7, 29)
    task = create_listing_task("TASK-1", naive_now)

    with pytest.raises(ValueError, match="时区"):
        TaskRetentionPolicy().apply(task, now=naive_now)
