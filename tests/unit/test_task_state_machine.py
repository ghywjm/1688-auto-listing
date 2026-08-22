"""验证新任务状态机只表达自动流水线阶段，不再包含人工等待状态。"""

import pytest

from auto_listing.domain.errors import InvalidStateTransitionError
from auto_listing.domain.task import (
    TaskState,
    create_listing_task,
    manual_task_delete_block_reason,
    transition_task_state,
)


def test_new_task_state_machine_has_no_waiting_editor_state() -> None:
    """新链路由工作流产出草稿，不再暴露等待编辑或等待属性状态。"""
    assert all("WAITING" not in state.value for state in TaskState)


def test_new_task_defaults_to_automatic_publish_with_clean_automation_progress() -> None:
    """新任务默认自动发布，且不带历史失败计数。"""
    task = create_listing_task("TASK-1")

    assert task.auto_publish is True
    assert task.automation_failure_count == 0
    assert task.automation_halted is False


def test_new_task_state_machine_allows_ordered_pipeline() -> None:
    """任务可以依次经过上下文、工作流、组装、映射和发布阶段。"""
    state = TaskState.CREATED
    for target in (
        TaskState.CONTEXT_READY,
        TaskState.WORKFLOWS_RUNNING,
        TaskState.RESULTS_READY,
        TaskState.DRAFT_READY,
        TaskState.ASSET_PREPARING,
        TaskState.READY_FOR_PUBLISH,
        TaskState.PUBLISHING,
        TaskState.PUBLISHED,
    ):
        state = transition_task_state(state, target)

    assert state is TaskState.PUBLISHED


def test_new_task_state_machine_rejects_skipping_payload_preparation() -> None:
    """草稿未完成映射和校验时不能直接进入远程发布。"""
    with pytest.raises(InvalidStateTransitionError, match="DRAFT_READY.*PUBLISHING"):
        transition_task_state(TaskState.DRAFT_READY, TaskState.PUBLISHING)


def test_workflow_failure_is_a_terminal_branch_from_active_workflows() -> None:
    """上下文就绪或三路执行中都可以落入工作流失败终态。"""
    assert (
        transition_task_state(TaskState.CONTEXT_READY, TaskState.WORKFLOW_FAILED)
        is TaskState.WORKFLOW_FAILED
    )
    assert (
        transition_task_state(TaskState.WORKFLOWS_RUNNING, TaskState.WORKFLOW_FAILED)
        is TaskState.WORKFLOW_FAILED
    )


def test_false_workflow_failure_can_be_reconciled_to_running() -> None:
    """远程事实证明任务仍在执行时允许恢复顶层状态。"""
    assert (
        transition_task_state(TaskState.WORKFLOW_FAILED, TaskState.WORKFLOWS_RUNNING)
        is TaskState.WORKFLOWS_RUNNING
    )


@pytest.mark.parametrize(
    "current",
    [
        TaskState.CONTEXT_READY,
        TaskState.WORKFLOWS_RUNNING,
        TaskState.WORKFLOW_FAILED,
    ],
)
def test_active_workflow_task_can_be_stopped_and_then_deleted(current: TaskState) -> None:
    """用户停止必须落为可持久终态，且之后允许清理本地任务。"""
    assert transition_task_state(current, TaskState.WORKFLOW_STOPPED) is TaskState.WORKFLOW_STOPPED
    assert manual_task_delete_block_reason(TaskState.WORKFLOW_STOPPED) is None


def test_stopped_workflow_cannot_be_resumed_implicitly() -> None:
    """第一版停止后不能被调度器或旧请求暗中恢复。"""
    with pytest.raises(InvalidStateTransitionError, match="WORKFLOW_STOPPED.*WORKFLOWS_RUNNING"):
        transition_task_state(TaskState.WORKFLOW_STOPPED, TaskState.WORKFLOWS_RUNNING)
