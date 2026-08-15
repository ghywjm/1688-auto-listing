"""在后端进程内持续协调三路远程工作流状态。"""

from __future__ import annotations

import logging
from threading import Event, Lock, Thread
from typing import Protocol

from auto_listing.application.ports import TaskRepository
from auto_listing.domain.task import TaskState
from auto_listing.services.workflow_progress_service import WorkflowProgressReport

logger = logging.getLogger(__name__)


class WorkflowProgressProtocol(Protocol):
    """声明协调器需要的单任务刷新能力。"""

    def refresh(self, task_id: str) -> WorkflowProgressReport:
        """刷新一个任务并返回最新汇总。"""
        ...


class WorkflowProgressCoordinator:
    """扫描持久化活动任务，由后端唯一调度远程状态刷新。"""

    _ACTIVE_STATES = (TaskState.CONTEXT_READY, TaskState.WORKFLOWS_RUNNING)

    def __init__(
        self,
        task_repository: TaskRepository,
        progress_service: WorkflowProgressProtocol,
        *,
        interval_seconds: float = 10.0,
        page_size: int = 100,
    ) -> None:
        """保存仓储、刷新服务和轮询参数。"""
        self.task_repository = task_repository
        self.progress_service = progress_service
        self.interval_seconds = interval_seconds
        self.page_size = page_size
        self._stop_event = Event()
        self._thread: Thread | None = None
        self._locks_guard = Lock()
        self._task_locks: dict[str, Lock] = {}

    def start(self) -> None:
        """启动单个后台协调线程，重复调用保持幂等。"""
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = Thread(
            target=self._run,
            name="workflow-progress-coordinator",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        """通知协调线程停止，不强行中断已发出的远程 HTTP 查询。"""
        self._stop_event.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout=2.0)
        self._thread = None

    def refresh_task(self, task_id: str) -> WorkflowProgressReport:
        """按任务锁防止后台轮询与手动刷新重复查询。"""
        with self._locks_guard:
            task_lock = self._task_locks.setdefault(task_id, Lock())
        if not task_lock.acquire(blocking=False):
            task = self.task_repository.load(task_id)
            return WorkflowProgressReport(task_id=task_id, task_state=task.state)
        try:
            return self.progress_service.refresh(task_id)
        finally:
            task_lock.release()

    def run_once(self) -> None:
        """扫描并刷新一轮候选任务，单任务异常不阻断后续任务。"""
        for task_id in self._candidate_task_ids():
            if self._stop_event.is_set():
                return
            try:
                self.refresh_task(task_id)
            except Exception:
                logger.exception("后端刷新任务工作流状态失败: task_id=%s", task_id)

    def _run(self) -> None:
        """服务启动后立即恢复活动任务，之后按固定间隔轮询。"""
        while not self._stop_event.is_set():
            self.run_once()
            if self._stop_event.wait(self.interval_seconds):
                return

    def _candidate_task_ids(self) -> list[str]:
        """读取活动任务和仍等待提交的可恢复失败任务。"""
        task_ids: list[str] = []
        for state in (*self._ACTIVE_STATES, TaskState.WORKFLOW_FAILED):
            offset = 0
            tasks = []
            while True:
                page, total = self.task_repository.list_tasks(
                    state=state,
                    limit=self.page_size,
                    offset=offset,
                )
                tasks.extend(page)
                offset += len(page)
                if not page or offset >= total:
                    break
            for task in tasks:
                if state is TaskState.WORKFLOW_FAILED and "任务尚未提交" not in (
                    task.last_error or ""
                ):
                    continue
                task_ids.append(task.task_id)
        return list(dict.fromkeys(task_ids))
