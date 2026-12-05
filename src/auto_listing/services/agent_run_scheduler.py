"""持久化调度和恢复 Listing Agent Graph。"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any
from uuid import NAMESPACE_URL, uuid5

from auto_listing.application.ports import AgentSessionRepository
from auto_listing.domain.agent_run import AgentRun, AgentRunStatus
from auto_listing.domain.agent_session import (
    AgentSessionStatus, PendingInteraction, PendingInteractionType,
)
from auto_listing.services.node_event_recorder import record_node_events

GraphExecutor = Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]
logger = logging.getLogger(__name__)


class AgentRunAlreadyActiveError(RuntimeError):
    """同一 Session 已存在可能产生外部副作用的活跃 Run。"""

    def __init__(self, session_id: str, run_id: str) -> None:
        self.session_id = session_id
        self.run_id = run_id
        super().__init__(f"Session {session_id} 已有活跃 Run: {run_id}")


class AgentRunScheduler:
    """在内存中执行 run，并把每次状态变化写入 Session DB。"""

    def __init__(
        self,
        session_repo: AgentSessionRepository,
        default_graph_executor: GraphExecutor | None = None,
        *,
        external_poll_interval_seconds: float = 10.0,
    ) -> None:
        """初始化当前对象所需的依赖和状态。"""
        self.session_repo = session_repo
        self.default_graph_executor = default_graph_executor
        if external_poll_interval_seconds < 0:
            raise ValueError("外部等待轮询间隔不能为负数")
        self.external_poll_interval_seconds = external_poll_interval_seconds
        self._runs: dict[str, AgentRun] = {}
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._session_locks: dict[str, asyncio.Lock] = {}
        self._lock = asyncio.Lock()

    async def schedule_run(
        self,
        session_id: str,
        graph_executor: GraphExecutor | None = None,
        input_data: dict[str, Any] | None = None,
    ) -> str:
        """持久化 PENDING 记录后启动后台任务。"""
        executor = graph_executor or self.default_graph_executor
        if executor is None:
            raise RuntimeError("Agent Graph executor 未配置")
        async with self._lock:
            self.session_repo.load(session_id)
            active = next(
                (
                    item
                    for item in self.session_repo.list_runnable_agent_runs()
                    if item.session_id == session_id
                ),
                None,
            )
            if active is not None:
                raise AgentRunAlreadyActiveError(session_id, active.run_id)
            run = AgentRun(
                run_id=self._generate_run_id(session_id),
                session_id=session_id,
                status=AgentRunStatus.PENDING,
                started_at=datetime.now(UTC),
                input_data=input_data or {},
            )
            self.session_repo.save_agent_run(run)
            self._runs[run.run_id] = run
            self._tasks[run.run_id] = asyncio.create_task(
                self._execute_run(run.run_id, executor)
            )
        return run.run_id

    async def schedule_resume_run(
        self,
        session_id: str,
        input_data: dict[str, Any],
        graph_executor: GraphExecutor | None = None,
    ) -> str:
        """接管等待外部结果的 Run，并从同一 checkpoint 调度恢复。"""
        executor = graph_executor or self.default_graph_executor
        if executor is None:
            raise RuntimeError("Agent Graph executor 未配置")
        async with self._lock:
            self.session_repo.load(session_id)
            active = next(
                (
                    item
                    for item in self.session_repo.list_runnable_agent_runs()
                    if item.session_id == session_id
                ),
                None,
            )
            if active is not None:
                if active.status is not AgentRunStatus.WAITING_EXTERNAL:
                    raise AgentRunAlreadyActiveError(session_id, active.run_id)
                task = self._tasks.get(active.run_id)
                if task is not None and not task.done():
                    task.cancel()
                active.status = AgentRunStatus.CANCELLED
                active.completed_at = datetime.now(UTC)
                active.error = "由能力恢复请求接管"
                self.session_repo.save_agent_run(active)
                self._runs[active.run_id] = active
                self.session_repo.append_event(
                    session_id,
                    "AGENT_RUN_SUPERSEDED",
                    {"run_id": active.run_id, "reason": "CAPABILITY_RESUME"},
                )
            run = AgentRun(
                run_id=self._generate_run_id(session_id),
                session_id=session_id,
                status=AgentRunStatus.PENDING,
                started_at=datetime.now(UTC),
                input_data=input_data,
            )
            self.session_repo.save_agent_run(run)
            self._runs[run.run_id] = run
            self._tasks[run.run_id] = asyncio.create_task(
                self._execute_run(run.run_id, executor)
            )
        return run.run_id

    async def recover_runs(self) -> list[str]:
        """在应用启动时重新调度进程中断留下的 run。"""
        if self.default_graph_executor is None:
            return []
        recovered: list[str] = []
        async with self._lock:
            active_sessions = {
                self._runs[run_id].session_id
                for run_id, task in self._tasks.items()
                if not task.done() and run_id in self._runs
            }
            for run in self.session_repo.list_runnable_agent_runs():
                if run.run_id in self._tasks and not self._tasks[run.run_id].done():
                    continue
                if run.session_id in active_sessions:
                    run.status = AgentRunStatus.FAILED
                    run.completed_at = datetime.now(UTC)
                    run.error = "同一 Session 恢复出多条活跃 Run，已阻止重复执行"
                    self.session_repo.save_agent_run(run)
                    self.session_repo.append_event(
                        run.session_id,
                        "AGENT_RUN_FAILED",
                        {"run_id": run.run_id, "error": run.error},
                    )
                    continue
                self._runs[run.run_id] = run
                self._tasks[run.run_id] = asyncio.create_task(
                    self._execute_run(run.run_id, self.default_graph_executor)
                )
                active_sessions.add(run.session_id)
                recovered.append(run.run_id)
        return recovered

    async def get_run_status(self, run_id: str) -> AgentRun | None:
        """执行 get_run_status 对应的处理逻辑。"""
        async with self._lock:
            in_memory = self._runs.get(run_id)
        return in_memory or self.session_repo.load_agent_run(run_id)

    async def cancel_run(self, run_id: str) -> bool:
        """执行 cancel_run 对应的处理逻辑。"""
        async with self._lock:
            task = self._tasks.get(run_id)
            if task is None or task.done():
                return False
            task.cancel()
            run = self._runs[run_id]
            run.status = AgentRunStatus.CANCELLED
            run.completed_at = datetime.now(UTC)
            self.session_repo.save_agent_run(run)
            return True

    async def wait_for_run(
        self,
        run_id: str,
        timeout: float | None = None,
    ) -> AgentRun:
        """执行 wait_for_run 对应的处理逻辑。"""
        task = self._tasks.get(run_id)
        if task is None:
            run = self.session_repo.load_agent_run(run_id)
            if run is None:
                raise KeyError(f"Run {run_id} not found")
            return run
        if timeout is None:
            await task
        else:
            await asyncio.wait_for(task, timeout=timeout)
        run = await self.get_run_status(run_id)
        if run is None:
            raise KeyError(f"Run {run_id} not found")
        return run

    async def _execute_run(
        self,
        run_id: str,
        graph_executor: GraphExecutor,
    ) -> None:
        """执行 _execute_run 对应的处理逻辑。"""
        run = self._runs[run_id]
        session_lock = self._session_locks.setdefault(run.session_id, asyncio.Lock())
        async with session_lock:
            await self._execute_run_locked(run, graph_executor)

    async def _execute_run_locked(
        self,
        run: AgentRun,
        graph_executor: GraphExecutor,
    ) -> None:
        """在 Session 互斥锁内执行主图，避免重复外部副作用。"""
        run_id = run.run_id
        run.status = AgentRunStatus.RUNNING
        run.completed_at = None
        run.error = None
        self.session_repo.save_agent_run(run)
        self._set_session_status(run.session_id, AgentSessionStatus.EXECUTING)
        waiting_event_emitted = False
        try:
            while True:
                with record_node_events(self.session_repo, run.session_id, run.run_id):
                    run.result = await graph_executor(run.input_data)
                resume_capability = str(
                    run.input_data.get("resume_capability") or ""
                )
                result_key = {
                    "title": "title_result",
                    "attributes": "attribute_result",
                    "images": "image_result",
                }.get(resume_capability)
                if result_key is not None and run.result.get(result_key) is not None:
                    recovered = run.result[result_key]
                    if hasattr(recovered, "model_dump"):
                        recovered = recovered.model_dump(mode="json")
                    run.input_data = {
                        key: value
                        for key, value in run.input_data.items()
                        if key != "resume_capability"
                    }
                    recovered_key = {
                        "title": "recovered_title_result",
                        "attributes": "recovered_attribute_result",
                        "images": "recovered_image_result",
                    }[resume_capability]
                    run.input_data[recovered_key] = recovered
                graph_session_status = self._graph_session_status(run.result)
                self._record_human_interaction(run)
                if graph_session_status is AgentSessionStatus.WAITING_EXTERNAL:
                    run.status = AgentRunStatus.WAITING_EXTERNAL
                    run.completed_at = None
                    # 后续 tick 必须真正恢复 LangGraph interrupt，才能重新查询
                    # 原外部任务；该标志持久化后也能覆盖服务重启恢复场景。
                    run.input_data = {**run.input_data, "resume_external": True}
                    self.session_repo.save_agent_run(run)
                    self._set_session_status(run.session_id, graph_session_status)
                    if not waiting_event_emitted:
                        self.session_repo.append_event(
                            run.session_id,
                            "AGENT_RUN_WAITING_EXTERNAL",
                            {"run_id": run.run_id},
                        )
                        waiting_event_emitted = True
                    await asyncio.sleep(self.external_poll_interval_seconds)
                    run.status = AgentRunStatus.RUNNING
                    self.session_repo.save_agent_run(run)
                    self._set_session_status(
                        run.session_id,
                        AgentSessionStatus.EXECUTING,
                    )
                    continue
                if graph_session_status is AgentSessionStatus.WAITING_FOR_USER:
                    run.status = AgentRunStatus.WAITING_USER
                    event_type = "AGENT_RUN_WAITING_USER"
                elif graph_session_status is AgentSessionStatus.ERROR:
                    run.status = AgentRunStatus.FAILED
                    run.error = self._graph_error(run.result)
                    event_type = "AGENT_RUN_FAILED"
                else:
                    run.status = AgentRunStatus.COMPLETED
                    event_type = "AGENT_RUN_COMPLETED"
                run.completed_at = datetime.now(UTC)
                self.session_repo.save_agent_run(run)
                self._set_session_status(run.session_id, graph_session_status)
                self.session_repo.append_event(
                    run.session_id,
                    event_type,
                    {"run_id": run.run_id, **({"error": run.error} if run.error else {})},
                )
                break
        except asyncio.CancelledError:
            if run.status is not AgentRunStatus.CANCELLED:
                run.status = AgentRunStatus.CANCELLED
                run.completed_at = datetime.now(UTC)
                self.session_repo.save_agent_run(run)
            raise
        except Exception as exc:
            logger.exception("Agent run 失败：%s", run_id)
            run.status = AgentRunStatus.FAILED
            run.completed_at = datetime.now(UTC)
            run.error = str(exc)
            self.session_repo.save_agent_run(run)
            self._set_session_status(
                run.session_id,
                AgentSessionStatus.ERROR,
                error=str(exc),
            )
            self.session_repo.append_event(
                run.session_id,
                "AGENT_RUN_FAILED",
                {"run_id": run.run_id, "error": run.error},
            )

    def _set_session_status(
        self,
        session_id: str,
        status: AgentSessionStatus,
        *,
        error: str | None = None,
    ) -> None:
        """执行 _set_session_status 对应的处理逻辑。"""
        session = self.session_repo.load(session_id)
        if session.status is status and session.last_error == error:
            return
        self.session_repo.save(
            session.model_copy(update={"status": status, "last_error": error})
        )

    def _record_human_interaction(self, run: AgentRun) -> None:
        """把主图的 Browser 人工等待稳定映射为待处理交互。"""
        pending = run.result.get("pending_interaction") if isinstance(run.result, dict) else None
        if not isinstance(pending, dict):
            return
        interaction_type = pending.get("type")
        if interaction_type == "CONFIRMATION":
            self._record_publish_confirmation(run, pending)
            return
        if interaction_type != "HUMAN_ACTION":
            return
        peer_task_id = pending.get("peer_task_id")
        if not isinstance(peer_task_id, str) or not peer_task_id:
            raise ValueError("浏览器人工等待缺少同行任务 ID")
        interaction_id = "human_" + uuid5(NAMESPACE_URL,
            f"{run.session_id}:browser:{peer_task_id}").hex
        if any(item.interaction_id == interaction_id for item in
               self.session_repo.get_pending_interactions(run.session_id)):
            return
        self.session_repo.save_interaction(PendingInteraction(
            interaction_id=interaction_id, session_id=run.session_id,
            type=PendingInteractionType.HUMAN_ACTION, reason_code="PEER_BROWSER_WAIT",
            message=str(pending.get("message") or "同行任务等待人工操作"),
            options=[{"peer_task_id": peer_task_id}],
        ))
        self.session_repo.append_event(run.session_id, "HUMAN_ACTION_REQUIRED",
            {"interaction_id": interaction_id, "peer_task_id": peer_task_id})

    def _record_publish_confirmation(
        self,
        run: AgentRun,
        pending: dict[str, Any],
    ) -> None:
        """把发布前确认持久化为可解析的 Session 交互。"""
        interaction_id = "confirm_" + uuid5(
            NAMESPACE_URL,
            f"{run.session_id}:publish:{run.input_data.get('session_id', run.session_id)}",
        ).hex
        if any(
            item.interaction_id == interaction_id
            for item in self.session_repo.get_pending_interactions(run.session_id)
        ):
            return
        self.session_repo.save_interaction(PendingInteraction(
            interaction_id=interaction_id,
            session_id=run.session_id,
            type=PendingInteractionType.CONFIRMATION,
            reason_code="PUBLISH_CONFIRMATION",
            message=str(pending.get("message") or "确认发布当前商品？"),
            options=[{"value": True, "label": "确认发布"}],
        ))
        self.session_repo.append_event(
            run.session_id,
            "PUBLISH_CONFIRMATION_REQUIRED",
            {"interaction_id": interaction_id},
        )

    @staticmethod
    def _graph_session_status(result: dict[str, Any] | None) -> AgentSessionStatus:
        """优先采用主图返回的 Session 状态，兼容未提供状态的旧执行器。"""
        raw_status = result.get("session_status") if isinstance(result, dict) else None
        try:
            return AgentSessionStatus(str(raw_status))
        except ValueError:
            return AgentSessionStatus.REVIEW_REQUIRED

    @staticmethod
    def _graph_error(result: dict[str, Any] | None) -> str:
        """从主图失败状态中提取稳定错误文本。"""
        if not isinstance(result, dict):
            return "Agent Graph 返回 ERROR"
        error = result.get("error")
        if error:
            return str(error)
        issues = result.get("draft_issues")
        if isinstance(issues, list) and issues:
            return "; ".join(str(item) for item in issues)
        return "Agent Graph 返回 ERROR"

    async def cleanup_completed_runs(self, max_age_seconds: int = 3600) -> int:
        """执行 cleanup_completed_runs 对应的处理逻辑。"""
        now = datetime.now(UTC)
        cleaned = 0
        async with self._lock:
            for run_id, run in list(self._runs.items()):
                if (
                    run.status
                    in {
                        AgentRunStatus.COMPLETED,
                        AgentRunStatus.FAILED,
                        AgentRunStatus.CANCELLED,
                    }
                    and run.completed_at is not None
                    and (now - run.completed_at).total_seconds() > max_age_seconds
                ):
                    self._runs.pop(run_id, None)
                    self._tasks.pop(run_id, None)
                    self.session_repo.delete_agent_run(run_id)
                    cleaned += 1
        return cleaned

    async def list_active_runs(self) -> list[AgentRun]:
        """执行 list_active_runs 对应的处理逻辑。"""
        return self.session_repo.list_runnable_agent_runs()

    @staticmethod
    def _generate_run_id(session_id: str) -> str:
        """执行 _generate_run_id 对应的处理逻辑。"""
        timestamp = datetime.now(UTC).strftime("%Y%m%d%H%M%S%f")
        return f"run_{session_id}_{timestamp}"


__all__ = [
    "AgentRun",
    "AgentRunAlreadyActiveError",
    "AgentRunScheduler",
    "AgentRunStatus",
]
