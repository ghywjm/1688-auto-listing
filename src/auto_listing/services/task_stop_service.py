"""持久化停止三路工作流任务。"""

from auto_listing.application.ports import TaskRepository
from auto_listing.domain.task import ListingTask, TaskState, transition_task_state


class TaskStopService:
    """通过任务状态和 revision 提供幂等的停止语义。"""

    def __init__(self, task_repository: TaskRepository) -> None:
        """保存任务仓储以执行持久化状态迁移。"""
        self.task_repository = task_repository

    def stop(self, task_id: str, *, expected_revision: int) -> ListingTask:
        """停止正在进入或执行三路工作流的任务。"""
        task = self.task_repository.load(task_id)
        if task.state is TaskState.WORKFLOW_STOPPED:
            return task
        target = transition_task_state(task.state, TaskState.WORKFLOW_STOPPED)
        return self.task_repository.save(
            task.model_copy(
                update={
                    "state": target,
                    "last_error": "用户已停止任务",
                }
            ),
            expected_revision=expected_revision,
        )
