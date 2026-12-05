"""统一执行页面按钮和 Session AI 助手确认后的业务命令。"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, JsonValue

from auto_listing.application.ports import AgentSessionRepository
from auto_listing.domain.agent_run import AgentRunStatus
from auto_listing.domain.agent_session import (
    AgentSession,
    AgentSessionStatus,
    ListingAction,
    ListingExecutionInput,
    ListingGoal,
    ProductContext,
    PublishPolicy,
)
from auto_listing.domain.assistant import (
    AssistantAction,
    AssistantActionStatus,
    AssistantIntent,
)

CapabilityName = Literal["title", "attributes", "images"]


class AgentSessionCommandError(RuntimeError):
    """命令因业务状态、revision 或可执行权限不满足而拒绝。"""


class CommandResult(BaseModel):
    """所有 Session 命令共用的稳定结果。"""

    command: str
    session_id: str
    status: str
    task_id: str | None = None
    run_id: str | None = None
    detail: str | None = None
    data: dict[str, JsonValue] = Field(default_factory=dict)


class AgentSessionCommandService:
    """在模型之外校验并执行白名单 Session 命令。"""

    def __init__(
        self,
        *,
        session_repo: AgentSessionRepository,
        task_commit_service: Any,
        agent_run_scheduler: Any,
        task_stop_service: Any,
        ai_workflow: Any | None = None,
        available_actions_provider: (
            Callable[[str, CapabilityName], set[str]] | None
        ) = None,
    ) -> None:
        """保存命令执行所需的仓储、调度器和能力权限来源。"""
        self.session_repo = session_repo
        self.task_commit_service = task_commit_service
        self.agent_run_scheduler = agent_run_scheduler
        self.task_stop_service = task_stop_service
        self.ai_workflow = ai_workflow
        self.available_actions_provider = available_actions_provider

    async def create_task(
        self,
        session_id: str,
        *,
        album_name: str | None = None,
        expected_revision: int,
        user_instruction: str = "",
    ) -> CommandResult:
        """Commit 草稿并只启动一次主 Agent Run。"""
        session = self.session_repo.load(session_id)
        if session.active_task_id:
            run = self.session_repo.latest_agent_run(session_id)
            return CommandResult(
                command="create_task",
                session_id=session_id,
                status=run.status.value if run else "COMMITTED",
                task_id=session.active_task_id,
                run_id=run.run_id if run else None,
                detail="任务已经创建，返回既有任务和运行记录",
            )
        self._require_session_revision(session, expected_revision)
        task_result = await self.commit_task(
            session_id,
            album_name=album_name,
            expected_revision=expected_revision,
        )
        run_result = await self.start_run(
            session_id,
            user_instruction=user_instruction,
        )
        return CommandResult(
            command="create_task",
            session_id=session_id,
            status=run_result.status,
            task_id=task_result.task_id,
            run_id=run_result.run_id,
            detail="任务已提交并进入执行队列",
            data={"intent_id": task_result.data.get("intent_id")},
        )

    async def commit_task(
        self,
        session_id: str,
        *,
        album_name: str | None = None,
        expected_revision: int | None = None,
        task_id: str | None = None,
    ) -> CommandResult:
        """复用正式 TaskCommitService 提交草稿。"""
        session = self.session_repo.load(session_id)
        if session.active_task_id:
            return CommandResult(
                command="commit_task",
                session_id=session_id,
                status="COMMITTED",
                task_id=session.active_task_id,
                detail="Session 已经提交",
            )
        if expected_revision is not None:
            self._require_session_revision(session, expected_revision)
        if session.status not in {
            AgentSessionStatus.ACTIVE,
            AgentSessionStatus.REVIEW_REQUIRED,
            AgentSessionStatus.COMPLETED,
        }:
            raise AgentSessionCommandError(
                f"Session {session_id} 当前状态 {session.status.value} 不能提交"
            )
        execution_input = self._build_execution_input(session)
        intent_id = await self.task_commit_service.prepare_commit_intent(
            session,
            execution_input,
            task_id=task_id,
            album_name=album_name,
        )
        task = await self.task_commit_service.commit_to_task(session, intent_id)
        return CommandResult(
            command="commit_task",
            session_id=session_id,
            status="COMMITTED",
            task_id=task.task_id,
            data={
                "intent_id": intent_id,
                "committed_at": task.updated_at.isoformat(),
            },
        )

    async def start_run(
        self,
        session_id: str,
        *,
        user_instruction: str = "",
    ) -> CommandResult:
        """为已经 Commit 的 Session 启动一次主 Agent Run。"""
        session = self.session_repo.load(session_id)
        if not session.active_task_id:
            raise AgentSessionCommandError("Session 尚未 commit 为 ListingTask")
        if self.agent_run_scheduler is None:
            raise AgentSessionCommandError("Agent Run 调度器尚未配置")
        existing = self.session_repo.latest_agent_run(session_id)
        if existing and existing.status in {
            AgentRunStatus.PENDING,
            AgentRunStatus.RUNNING,
            AgentRunStatus.WAITING_USER,
            AgentRunStatus.WAITING_EXTERNAL,
        }:
            return CommandResult(
                command="start_run",
                session_id=session_id,
                status=existing.status.value,
                task_id=session.active_task_id,
                run_id=existing.run_id,
                detail="Session 已有活跃 Run",
            )
        run_id = await self.agent_run_scheduler.schedule_run(
            session_id,
            input_data={
                "session_id": session_id,
                "user_instruction": user_instruction,
            },
        )
        return CommandResult(
            command="start_run",
            session_id=session_id,
            status=AgentRunStatus.PENDING.value,
            task_id=session.active_task_id,
            run_id=run_id,
        )

    def refresh_capability(
        self,
        session_id: str,
        capability: CapabilityName,
    ) -> CommandResult:
        """只刷新已有图片远端任务，不创建新提交。"""
        session = self._require_committed_session(session_id)
        self._require_capability_action(session_id, capability, "refresh")
        if capability != "images":
            raise AgentSessionCommandError(
                f"{capability} 为代码化能力，请从原 checkpoint 恢复"
            )
        if self.ai_workflow is None:
            raise AgentSessionCommandError("图片工作流尚未配置")
        result = self.ai_workflow.refresh_images(session.active_task_id)
        return CommandResult(
            command="refresh_capability",
            session_id=session_id,
            status=result.status.value,
            task_id=session.active_task_id,
            detail=result.error_message,
            data={"capability": capability, "action": "refresh"},
        )

    def retry_capability(
        self,
        session_id: str,
        capability: CapabilityName,
    ) -> CommandResult:
        """执行服务端允许的单能力重试。"""
        session = self._require_committed_session(session_id)
        self._require_capability_action(session_id, capability, "retry")
        if capability != "images":
            raise AgentSessionCommandError(f"{capability} 尚未接入单能力重试")
        if self.ai_workflow is None:
            raise AgentSessionCommandError("AI 工作流尚未配置")
        result = self.ai_workflow.retry_images(session.active_task_id)
        return CommandResult(
            command="retry_capability",
            session_id=session_id,
            status=result.status.value,
            task_id=session.active_task_id,
            detail=result.error_message,
            data={"capability": capability, "action": "retry"},
        )

    async def resume_capability(
        self,
        session_id: str,
        capability: CapabilityName,
        *,
        peer_task_id: str | None = None,
    ) -> CommandResult:
        """从同一个主 Agent checkpoint 恢复指定能力。"""
        session = self._require_committed_session(session_id)
        self._require_capability_action(session_id, capability, "resume")
        input_data: dict[str, object] = {
            "session_id": session_id,
            "user_instruction": "",
            "resume_human": True,
            "resume_external": True,
            "resume_capability": capability,
        }
        input_data.update(
            self._successful_sibling_results(session_id, excluding=capability)
        )
        if peer_task_id:
            input_data["peer_task_id"] = peer_task_id
        run_id = await self.agent_run_scheduler.schedule_resume_run(
            session_id,
            input_data=input_data,
        )
        return CommandResult(
            command="resume_capability",
            session_id=session_id,
            status=AgentRunStatus.PENDING.value,
            task_id=session.active_task_id,
            run_id=run_id,
            detail="已从主 Agent checkpoint 排队恢复",
            data={"capability": capability, "action": "resume"},
        )

    def _successful_sibling_results(
        self,
        session_id: str,
        *,
        excluding: CapabilityName,
    ) -> dict[str, object]:
        """恢复单能力时携带同一 Session 已成功的兄弟能力结果。"""
        result_keys = {
            "title": ("title_result", "recovered_title_result"),
            "attributes": ("attribute_result", "recovered_attribute_result"),
            "images": ("image_result", "recovered_image_result"),
        }
        recovered: dict[str, object] = {}
        for run in self.session_repo.list_agent_runs(session_id):
            if not run.result:
                continue
            for name, (result_key, recovered_key) in result_keys.items():
                if name == excluding or recovered_key in recovered:
                    continue
                value = run.result.get(result_key)
                if hasattr(value, "model_dump"):
                    value = value.model_dump(mode="json")
                if not isinstance(value, dict):
                    continue
                if (
                    value.get("execution_status") == "COMPLETED"
                    and value.get("business_status") == "SUCCESS"
                    and value.get("publishable") is True
                ):
                    recovered[recovered_key] = value
        return recovered

    def stop_task(
        self,
        session_id: str,
        *,
        expected_task_revision: int,
    ) -> CommandResult:
        """使用任务 revision 执行持久停止。"""
        session = self._require_committed_session(session_id)
        task = self.task_stop_service.stop(
            session.active_task_id,
            expected_revision=expected_task_revision,
        )
        return CommandResult(
            command="stop_task",
            session_id=session_id,
            status=task.state.value,
            task_id=task.task_id,
            data={"task_revision": task.revision},
        )

    async def confirm_assistant_action(self, action_id: str) -> CommandResult:
        """原子确认动作；重复确认返回第一次执行结果。"""
        action = self.session_repo.load_assistant_action(action_id)
        if action.status in {
            AssistantActionStatus.EXECUTED,
            AssistantActionStatus.REJECTED,
            AssistantActionStatus.CANCELLED,
            AssistantActionStatus.EXPIRED,
        }:
            return self._stored_action_result(action)
        action = self.session_repo.claim_assistant_action(action_id)
        if action.status is not AssistantActionStatus.EXECUTING:
            return self._stored_action_result(action)
        session = self.session_repo.load(action.session_id)
        if session.revision != action.session_revision:
            return self._finish_action(
                action,
                AssistantActionStatus.REJECTED,
                CommandResult(
                    command=action.intent.value,
                    session_id=action.session_id,
                    status="REJECTED",
                    task_id=action.task_id,
                    detail=(
                        "Session revision 已变化："
                        f"期望 {action.session_revision}，实际 {session.revision}"
                    ),
                ),
            )
        try:
            result = await self._execute_action(action)
        except Exception as exc:
            return self._finish_action(
                action,
                AssistantActionStatus.REJECTED,
                CommandResult(
                    command=action.intent.value,
                    session_id=action.session_id,
                    status="REJECTED",
                    task_id=action.task_id,
                    detail=str(exc),
                ),
            )
        return self._finish_action(action, AssistantActionStatus.EXECUTED, result)

    def cancel_assistant_action(self, action_id: str) -> CommandResult:
        """取消尚未抢占的待确认动作。"""
        action = self.session_repo.load_assistant_action(action_id)
        if action.status is not AssistantActionStatus.PENDING:
            return self._stored_action_result(action)
        result = CommandResult(
            command=action.intent.value,
            session_id=action.session_id,
            status="CANCELLED",
            task_id=action.task_id,
            detail="动作已取消",
        )
        return self._finish_action(action, AssistantActionStatus.CANCELLED, result)

    async def _execute_action(self, action: AssistantAction) -> CommandResult:
        """把已确认动作分派到受控命令，拒绝未开放意图。"""
        if action.intent is AssistantIntent.CREATE_TASK:
            return await self.create_task(
                action.session_id,
                album_name=self._string_argument(action, "album_name"),
                expected_revision=action.session_revision,
                user_instruction=self._string_argument(action, "instruction") or "",
            )
        if action.intent is AssistantIntent.UPDATE_DRAFT:
            return self._update_draft(action)
        if action.intent is AssistantIntent.RETRY_CAPABILITY:
            return self.retry_capability(action.session_id, self._capability(action))
        if action.intent is AssistantIntent.RESUME_CAPABILITY:
            return await self.resume_capability(
                action.session_id,
                self._capability(action),
                peer_task_id=self._string_argument(action, "peer_task_id"),
            )
        if action.intent is AssistantIntent.STOP_TASK:
            if action.task_revision is None:
                raise AgentSessionCommandError("停止任务动作缺少 task revision")
            return self.stop_task(
                action.session_id,
                expected_task_revision=action.task_revision,
            )
        raise AgentSessionCommandError(f"意图 {action.intent.value} 不需要确认执行")

    def _update_draft(self, action: AssistantAction) -> CommandResult:
        """按动作白名单更新尚未 Commit 的 Session 商品事实。"""
        session = self.session_repo.load(action.session_id)
        if session.active_task_id:
            raise AgentSessionCommandError("已提交 Session 不能修改草稿")
        allowed_context = {
            "product_name",
            "product_code",
            "category_intent",
            "category_id",
            "sku_colors",
            "pricing_intent",
        }
        context_updates = {
            key: value
            for key, value in action.arguments.items()
            if key in allowed_context
        }
        product_context = ProductContext.model_validate(
            session.product_context.model_copy(update=context_updates).model_dump()
        )
        goal = session.goal or ListingGoal(action=ListingAction.CREATE_LISTING)
        if "publish_policy" in action.arguments:
            goal = goal.model_copy(
                update={
                    "publish_policy": PublishPolicy(
                        str(action.arguments["publish_policy"])
                    )
                }
            )
        if "instruction" in action.arguments:
            goal = goal.model_copy(
                update={"instruction": str(action.arguments["instruction"]).strip()}
            )
        metadata = dict(session.metadata)
        if "album_name" in action.arguments:
            metadata["album_name"] = str(action.arguments["album_name"]).strip()
        self.session_repo.save(
            session.model_copy(
                update={
                    "product_context": product_context,
                    "goal": goal,
                    "metadata": metadata,
                    "updated_at": datetime.now(UTC),
                }
            )
        )
        saved = self.session_repo.load(action.session_id)
        self.session_repo.append_event(
            action.session_id,
            "SESSION_DRAFT_UPDATED",
            {"fields": sorted(action.arguments), "revision": saved.revision},
        )
        return CommandResult(
            command="update_draft",
            session_id=action.session_id,
            status="UPDATED",
            data={"session_revision": saved.revision},
        )

    def _require_capability_action(
        self,
        session_id: str,
        capability: CapabilityName,
        action: str,
    ) -> None:
        """校验指定能力当前是否允许执行目标操作。"""
        if self.available_actions_provider is not None:
            available = self.available_actions_provider(session_id, capability)
            if action not in available:
                raise AgentSessionCommandError(
                    f"{capability} 当前不允许执行 {action}"
                )
            return
        if action in {"refresh", "retry"} and capability != "images":
            raise AgentSessionCommandError(
                f"{capability} 当前不允许执行 {action}"
            )
        if action == "resume":
            run = self.session_repo.latest_agent_run(session_id)
            if run is None or run.status not in {
                AgentRunStatus.WAITING_USER,
                AgentRunStatus.WAITING_EXTERNAL,
            }:
                raise AgentSessionCommandError(
                    f"{capability} 当前不允许执行 resume"
                )

    def _require_committed_session(self, session_id: str) -> AgentSession:
        """读取已绑定任务的 Session，否则拒绝后续任务命令。"""
        session = self.session_repo.load(session_id)
        if not session.active_task_id:
            raise AgentSessionCommandError("Session 尚未绑定 ListingTask")
        return session

    @staticmethod
    def _require_session_revision(session: AgentSession, expected: int) -> None:
        """校验动作基于的 Session revision 尚未变化。"""
        if session.revision != expected:
            raise AgentSessionCommandError(
                f"Session revision 已变化：期望 {expected}，实际 {session.revision}"
            )

    def _finish_action(
        self,
        action: AssistantAction,
        status: AssistantActionStatus,
        result: CommandResult,
    ) -> CommandResult:
        """持久化动作终态、执行结果和审计事件。"""
        finished = action.model_copy(
            update={
                "status": status,
                "resolved_at": datetime.now(UTC),
                "result": result.model_dump(mode="json"),
            }
        )
        self.session_repo.update_assistant_action(finished)
        self.session_repo.append_event(
            action.session_id,
            "ASSISTANT_ACTION_RESOLVED",
            {
                "action_id": action.action_id,
                "intent": action.intent.value,
                "status": status.value,
            },
        )
        return result

    @staticmethod
    def _stored_action_result(action: AssistantAction) -> CommandResult:
        """返回动作首次执行结果或当前持久化状态。"""
        if action.result is not None:
            return CommandResult.model_validate(action.result)
        return CommandResult(
            command=action.intent.value,
            session_id=action.session_id,
            status=action.status.value,
            task_id=action.task_id,
            detail="动作正在执行或没有可用结果",
        )

    @staticmethod
    def _capability(action: AssistantAction) -> CapabilityName:
        """提取并校验动作携带的能力名称。"""
        if action.capability not in {"title", "attributes", "images"}:
            raise AgentSessionCommandError("动作缺少有效能力名称")
        return action.capability

    @staticmethod
    def _string_argument(action: AssistantAction, key: str) -> str | None:
        """读取动作字符串参数并规范化空白值。"""
        value = action.arguments.get(key)
        return str(value).strip() if value is not None and str(value).strip() else None

    @staticmethod
    def _build_execution_input(session: AgentSession) -> ListingExecutionInput:
        """从已确认 Session 事实构造不可变任务执行输入。"""
        context = session.product_context
        goal = session.goal
        return ListingExecutionInput(
            product_name=context.product_name or "",
            product_code=context.product_code or session.session_id,
            sku_colors=context.sku_colors,
            category_id=context.category_id,
            category_intent=context.category_intent or "",
            brand_name=context.brand_name,
            current_title=context.current_title,
            image_instruction=",".join(context.sku_colors),
            pricing_intent=context.pricing_intent or "specification",
            publish_policy=(
                goal.publish_policy
                if goal
                else PublishPolicy.CONFIRM_BEFORE_PUBLISH
            ),
            preferences=context.listing_preferences,
        )
