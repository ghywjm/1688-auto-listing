"""在后端进程内持续协调三路远程工作流状态。"""

from __future__ import annotations

import logging
from threading import Event, Lock, Thread
from typing import Protocol

from auto_listing.application.ports import TaskRepository
from auto_listing.domain.directory_workflows import (
    DirectoryAttributeWorkflowInput,
    DirectoryWorkflowReference,
)
from auto_listing.domain.errors import (
    AssetPendingError,
    DraftValidationError,
    PublishRejectedError,
    PublishUnknownError,
)
from auto_listing.domain.task import TaskState
from auto_listing.services.workflow_progress_service import WorkflowProgressReport

logger = logging.getLogger(__name__)


class WorkflowProgressProtocol(Protocol):
    """声明协调器需要的单任务刷新能力。"""

    def refresh(self, task_id: str) -> WorkflowProgressReport:
        """刷新一个任务并返回最新汇总。"""
        ...


class DraftAssemblyProtocol(Protocol):
    """声明协调器需要的草稿组装能力。"""

    def assemble(
        self,
        job_id: str,
        *,
        operations_profile_id: str | None = None,
    ) -> object:
        """汇合三路结果和运营配置。"""
        ...


class PayloadPreparationProtocol(Protocol):
    """声明协调器需要的发布参数准备能力。"""

    def prepare(self, task_id: str) -> object:
        """生成并保存发布参数。"""
        ...


class DirectoryWorkflowSubmissionProtocol(Protocol):
    """声明协调器需要的三路目录提交能力。"""

    def submit_title(self, task_id: str, value: DirectoryWorkflowReference) -> object:
        """提交标题工作流。"""
        ...

    def submit_images(self, task_id: str, value: DirectoryWorkflowReference) -> object:
        """提交图片工作流。"""
        ...

    def submit_attributes(
        self,
        task_id: str,
        value: DirectoryAttributeWorkflowInput,
    ) -> object:
        """提交属性工作流。"""
        ...


class AutomaticPublishProtocol(Protocol):
    """声明协调器需要的自动发布与重启核对能力。"""

    def publish_automatically(self, task_id: str) -> object:
        """按任务策略执行一次正式发布。"""
        ...

    def reconcile(self, task_id: str) -> object:
        """核对发布中任务的本地持久化事实。"""
        ...

class WorkflowProgressCoordinator:
    """扫描持久化活动任务，由后端唯一调度远程状态刷新。"""

    _ACTIVE_STATES = (
        TaskState.CONTEXT_READY,
        TaskState.WORKFLOWS_RUNNING,
        TaskState.RESULTS_READY,
        TaskState.DRAFT_READY,
        TaskState.ASSET_PREPARING,
        TaskState.READY_FOR_PUBLISH,
        TaskState.PUBLISHING,
    )
    AUTO_ADVANCE_MAX_FAILURES = 3

    def __init__(
        self,
        task_repository: TaskRepository,
        progress_service: WorkflowProgressProtocol,
        *,
        directory_workflow: DirectoryWorkflowSubmissionProtocol | None = None,
        draft_assembly: DraftAssemblyProtocol | None = None,
        payload_workflow: PayloadPreparationProtocol | None = None,
        publish_workflow: AutomaticPublishProtocol | None = None,
        interval_seconds: float = 10.0,
        page_size: int = 100,
    ) -> None:
        """保存仓储、刷新服务和轮询参数。"""
        self.task_repository = task_repository
        self.progress_service = progress_service
        self.directory_workflow = directory_workflow
        self.draft_assembly = draft_assembly
        self.payload_workflow = payload_workflow
        self.publish_workflow = publish_workflow
        self.interval_seconds = interval_seconds
        self.page_size = page_size
        self._stop_event = Event()
        self._thread: Thread | None = None
        self._locks_guard = Lock()
        self._task_locks: dict[str, Lock] = {}
        self._auto_advance_failures: dict[str, int] = {}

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
            task = self.task_repository.load(task_id)
            failures = task.automation_failure_count
            if task.state is TaskState.CONTEXT_READY and self.directory_workflow is not None:
                if not self._auto_submit_workflows(task_id, task, failures):
                    latest = self.task_repository.load(task_id)
                    return WorkflowProgressReport(task_id=task_id, task_state=latest.state)
                failures = 0
            report = self.progress_service.refresh(task_id)
            task = self.task_repository.load(task_id)

            if task.state == TaskState.RESULTS_READY and self.draft_assembly is not None:
                self._auto_advance_draft(task_id, task, failures)
            elif task.state in {
                TaskState.DRAFT_READY,
                TaskState.ASSET_PREPARING,
            } and self.payload_workflow is not None:
                self._auto_advance_payload(task_id, task, failures)
            elif task.state is TaskState.READY_FOR_PUBLISH and self.publish_workflow is not None:
                if task.auto_publish:
                    self._auto_publish(task_id, task, failures)
                else:
                    self._reset_auto_advance_failures(task_id)
            elif task.state is TaskState.PUBLISHING and self.publish_workflow is not None:
                self._reconcile_publish(task_id)
            else:
                self._reset_auto_advance_failures(task_id)

            return report
        finally:
            task_lock.release()

    def _auto_submit_workflows(
        self,
        task_id: str,
        task: object,
        failures: int,
    ) -> bool:
        """逐路幂等提交目录工作流，任一失败时留在上下文阶段。"""
        if failures >= self.AUTO_ADVANCE_MAX_FAILURES or getattr(
            task, "automation_halted", False
        ):
            return False
        workflow = self.directory_workflow
        assert workflow is not None
        reference = DirectoryWorkflowReference(input_ref=task_id)
        actions = (
            ("百炼标题", lambda: workflow.submit_title(task_id, reference)),
            ("Coze 图片", lambda: workflow.submit_images(task_id, reference)),
            (
                "百炼属性",
                lambda: workflow.submit_attributes(
                    task_id,
                    DirectoryAttributeWorkflowInput(
                        input_ref=task_id,
                        product_code=task_id,
                    ),
                ),
            ),
        )
        errors: list[str] = []
        for label, action in actions:
            try:
                action()
            except Exception as exc:
                logger.exception("任务 %s %s提交失败", task_id, label)
                errors.append(f"{label}: {exc}")
        if errors:
            self._record_auto_advance_failure(
                task_id,
                failures,
                last_error="；".join(errors),
            )
            return False
        self._reset_auto_advance_failures(task_id)
        return True

    def _auto_advance_draft(
        self,
        task_id: str,
        task: object,
        failures: int,
    ) -> None:
        """在重试上限内自动组装草稿；超出后转人工处理。"""
        if failures >= self.AUTO_ADVANCE_MAX_FAILURES:
            return
        workflow = self.draft_assembly
        assert workflow is not None
        logger.info("任务 %s 三路完成，自动组装草稿（第 %d 次）", task_id, failures + 1)
        try:
            workflow.assemble(task_id, operations_profile_id=None)
            logger.info("任务 %s 草稿组装完成", task_id)
            self._reset_auto_advance_failures(task_id)
        except DraftValidationError as exc:
            logger.info("任务 %s 需要人工补全草稿: %s", task_id, exc)
            self._halt_for_manual_recovery(task_id, str(exc))
        except Exception:
            logger.exception("任务 %s 自动组装草稿失败", task_id)
            self._record_auto_advance_failure(task_id, failures)

    def _auto_advance_payload(
        self,
        task_id: str,
        task: object,
        failures: int,
    ) -> None:
        """在重试上限内自动准备发布参数；超出后转人工处理。"""
        if failures >= self.AUTO_ADVANCE_MAX_FAILURES:
            return
        workflow = self.payload_workflow
        assert workflow is not None
        logger.info("任务 %s 草稿就绪，自动准备发布参数（第 %d 次）", task_id, failures + 1)
        try:
            workflow.prepare(task_id)
            logger.info("任务 %s 发布参数准备完成", task_id)
            self._reset_auto_advance_failures(task_id)
        except AssetPendingError as exc:
            logger.info("任务 %s 资产仍在处理，后续自动续跑: %s", task_id, exc)
            self._reset_auto_advance_failures(task_id)
        except Exception:
            logger.exception("任务 %s 自动准备发布参数失败", task_id)
            self._record_auto_advance_failure(task_id, failures)

    def _record_auto_advance_failure(
        self,
        task_id: str,
        current_failures: int,
        *,
        last_error: str | None = None,
    ) -> None:
        """累加自动推进失败计数。"""
        next_failures = current_failures + 1
        halted = next_failures >= self.AUTO_ADVANCE_MAX_FAILURES
        current = self.task_repository.load(task_id)
        saved = self.task_repository.save(
            current.model_copy(
                update={
                    "automation_failure_count": next_failures,
                    "automation_halted": halted,
                    "last_error": last_error or current.last_error,
                }
            ),
            expected_revision=current.revision,
        )
        if halted:
            logger.warning(
                "任务 %s 自动推进已达重试上限（%d 次），"
                "已停止后续自动调度; last_error=%s",
                task_id,
                self.AUTO_ADVANCE_MAX_FAILURES,
                saved.last_error,
            )
        with self._locks_guard:
            self._auto_advance_failures[task_id] = next_failures

    def _halt_for_manual_recovery(self, task_id: str, last_error: str) -> None:
        """确定性草稿校验失败时立即转人工，不重复自动组装。"""
        current = self.task_repository.load(task_id)
        saved = self.task_repository.save(
            current.model_copy(
                update={
                    "automation_halted": True,
                    "last_error": last_error,
                }
            ),
            expected_revision=current.revision,
        )
        with self._locks_guard:
            self._auto_advance_failures[task_id] = saved.automation_failure_count

    def _auto_publish(self, task_id: str, task: object, failures: int) -> None:
        """在重试上限内触发自动发布，明确终态绝不重发。"""
        if failures >= self.AUTO_ADVANCE_MAX_FAILURES or getattr(
            task, "automation_halted", False
        ):
            return
        workflow = self.publish_workflow
        assert workflow is not None
        try:
            workflow.publish_automatically(task_id)
            self._reset_auto_advance_failures(task_id)
        except (PublishRejectedError, PublishUnknownError):
            logger.exception("任务 %s 自动发布已进入不可自动重试终态", task_id)
            self._reset_auto_advance_failures(task_id)
        except Exception as exc:
            logger.exception("任务 %s 自动发布失败", task_id)
            self._record_auto_advance_failure(task_id, failures, last_error=str(exc))

    def _reconcile_publish(self, task_id: str) -> None:
        """只核对已开始发布的持久化事实，不发起新的远程发布。"""
        workflow = self.publish_workflow
        assert workflow is not None
        try:
            workflow.reconcile(task_id)
        except Exception:
            logger.exception("任务 %s 发布状态核对失败", task_id)

    def _reset_auto_advance_failures(self, task_id: str) -> None:
        """清零自动推进失败计数（任务已离开目标状态或推进成功）。"""
        current = self.task_repository.load(task_id)
        if current.automation_failure_count or current.automation_halted:
            self.task_repository.save(
                current.model_copy(
                    update={
                        "automation_failure_count": 0,
                        "automation_halted": False,
                    }
                ),
                expected_revision=current.revision,
            )
        with self._locks_guard:
            self._auto_advance_failures.pop(task_id, None)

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
                if task.automation_halted:
                    continue
                if state is TaskState.WORKFLOW_FAILED and "任务尚未提交" not in (
                    task.last_error or ""
                ):
                    continue
                if state is TaskState.READY_FOR_PUBLISH and not task.auto_publish:
                    continue
                task_ids.append(task.task_id)
        return list(dict.fromkeys(task_ids))
