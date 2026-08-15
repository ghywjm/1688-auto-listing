"""验证三路远端工作流共享的严格三次执行预算。"""

from pathlib import Path

import pytest

from auto_listing.domain.ai_workflows import RemoteRunResult, RemoteRunStatus
from auto_listing.domain.errors import ExternalWorkflowError, WorkflowExecutionLimitError
from auto_listing.services.workflow_execution_budget import WorkflowExecutionBudget
from auto_listing.storage.artifact_store import ArtifactStore


def _budget(tmp_path: Path) -> WorkflowExecutionBudget:
    """创建使用真实原子产物存储的执行预算服务。"""
    return WorkflowExecutionBudget(ArtifactStore(tmp_path))


def test_reserve_persists_fixed_three_attempt_budget(tmp_path: Path) -> None:
    """首次远端提交前应消费一次，并固定显示三次上限。"""
    budget = _budget(tmp_path)

    attempt = budget.reserve("TASK-1", "title")
    restored = _budget(tmp_path).load("TASK-1", "title")

    assert attempt.number == 1
    assert restored.max_attempts == 3
    assert restored.attempts_used == 1
    assert restored.remaining_attempts == 2


def test_fourth_remote_execution_is_rejected_after_restart(tmp_path: Path) -> None:
    """服务重建后也不能创建第四次远端执行。"""
    budget = _budget(tmp_path)
    for _ in range(3):
        budget.reserve("TASK-1", "images")

    restored = _budget(tmp_path)
    with pytest.raises(WorkflowExecutionLimitError, match="3/3"):
        restored.reserve("TASK-1", "images")


def test_submission_result_updates_reserved_attempt_without_consuming_another(
    tmp_path: Path,
) -> None:
    """远程 ID 应回填到已预留次数，而不是新增一次尝试。"""
    budget = _budget(tmp_path)
    budget.reserve("TASK-1", "attributes")

    ledger = budget.mark_result(
        "TASK-1",
        "attributes",
        RemoteRunResult(
            remote_id="remote-1",
            status=RemoteRunStatus.QUEUED,
            raw_response={},
        ),
    )

    assert ledger.attempts_used == 1
    assert ledger.attempts[-1].remote_id == "remote-1"
    assert ledger.attempts[-1].status == "QUEUED"


def test_unknown_submission_keeps_consumed_attempt(tmp_path: Path) -> None:
    """提交结果未知时已消耗次数必须保留，避免自动创建重复远端任务。"""
    budget = _budget(tmp_path)
    budget.reserve("TASK-1", "title")

    restored = _budget(tmp_path).load("TASK-1", "title")

    assert restored.attempts_used == 1
    assert restored.attempts[-1].status == "SUBMISSION_STARTED"


def test_same_terminal_execution_can_reserve_only_one_retry(tmp_path: Path) -> None:
    """同一失败执行被重复处理时只能生成一个新的提交意图。"""
    budget = _budget(tmp_path)
    budget.reserve("TASK-1", "title")
    budget.mark_result(
        "TASK-1",
        "title",
        RemoteRunResult(
            remote_id="remote-1",
            status=RemoteRunStatus.FAILED,
            raw_response={},
        ),
    )

    retry = budget.reserve_retry("TASK-1", "title", "remote-1")
    budget.mark_status(
        "TASK-1",
        "title",
        RemoteRunResult(
            remote_id="remote-1",
            status=RemoteRunStatus.FAILED,
            raw_response={},
        ),
    )
    with pytest.raises(ExternalWorkflowError, match="已经预留"):
        budget.reserve_retry("TASK-1", "title", "remote-1")

    assert retry.number == 2
    assert retry.retry_of_remote_id == "remote-1"
