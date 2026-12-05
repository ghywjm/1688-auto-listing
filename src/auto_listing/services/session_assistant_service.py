"""基于真实 Session 事实处理助手回合并持久化待确认动作。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import hashlib
import json
from typing import Protocol
from uuid import uuid4

from auto_listing.application.ports import AgentSessionRepository, SessionAssetRepository
from auto_listing.domain.agent_session import AgentMessage
from auto_listing.domain.assistant import (
    AssistantAction,
    AssistantContextSnapshot,
    AssistantIntent,
    AssistantTurnIntent,
    AssistantTurnResult,
)
from auto_listing.services.assistant_context_service import AssistantContextService

_SIDE_EFFECT_INTENTS = {
    AssistantIntent.UPDATE_DRAFT,
    AssistantIntent.CREATE_TASK,
    AssistantIntent.RETRY_CAPABILITY,
    AssistantIntent.RESUME_CAPABILITY,
    AssistantIntent.STOP_TASK,
}


class AssistantIntentParserPort(Protocol):
    """自然语言到受控意图的可替换解析端口。"""

    def parse(
        self,
        content: str,
        snapshot: AssistantContextSnapshot,
    ) -> AssistantTurnIntent:
        """把用户消息和事实快照解析为受控意图。"""
        ...


class SessionAssistantService:
    """保存消息、读取事实并生成确定性回复或待确认动作。"""

    def __init__(
        self,
        *,
        session_repo: AgentSessionRepository,
        asset_store: SessionAssetRepository,
        intent_parser: AssistantIntentParserPort,
        context_service: AssistantContextService | None = None,
    ) -> None:
        """保存消息仓储、意图解析器和事实快照服务。"""
        self.session_repo = session_repo
        self.intent_parser = intent_parser
        self.context_service = context_service or AssistantContextService(
            session_repo=session_repo,
            asset_store=asset_store,
        )

    def handle_turn(self, session_id: str, content: str) -> AssistantTurnResult:
        """处理一轮对话；有副作用意图只创建 PENDING 动作。"""
        normalized = content.strip()
        if not normalized:
            raise ValueError("消息内容不能为空")
        user_message = AgentMessage(
            message_id=f"msg_{uuid4().hex}",
            session_id=session_id,
            role="user",
            content=normalized,
        )
        self.session_repo.save_message(user_message)
        self.session_repo.append_event(
            session_id,
            "ASSISTANT_USER_MESSAGE_ADDED",
            {"message_id": user_message.message_id},
        )

        snapshot = self.context_service.build(session_id)
        parsed = self._deterministic_intent(normalized)
        if parsed is None:
            try:
                parsed = self.intent_parser.parse(normalized, snapshot)
            except Exception:
                parsed = AssistantTurnIntent(intent=AssistantIntent.GENERAL_GUIDANCE)

        action = None
        if parsed.intent in _SIDE_EFFECT_INTENTS:
            action = self._pending_action(session_id, parsed, snapshot)
        reply = self._reply(parsed, snapshot, action)
        assistant_message = AgentMessage(
            message_id=f"msg_{uuid4().hex}",
            session_id=session_id,
            role="assistant",
            content=reply,
            metadata=(
                {"action_id": action.action_id, "intent": parsed.intent.value}
                if action
                else {"intent": parsed.intent.value}
            ),
        )
        self.session_repo.save_message(assistant_message)
        self.session_repo.append_event(
            session_id,
            "ASSISTANT_TURN_COMPLETED",
            {
                "message_id": assistant_message.message_id,
                "intent": parsed.intent.value,
                "action_id": action.action_id if action else None,
            },
        )
        return AssistantTurnResult(
            intent=parsed.intent,
            assistant_message=assistant_message,
            action=action,
            facts=snapshot.public_facts(),
        )

    @staticmethod
    def _deterministic_intent(content: str) -> AssistantTurnIntent | None:
        """优先识别无需模型推理的高频事实查询。"""
        if any(token in content for token in ("还缺", "缺什么", "缺少什么", "输入状态")):
            return AssistantTurnIntent(intent=AssistantIntent.QUERY_INPUT_STATUS)
        if any(token in content for token in ("为什么失败", "失败原因", "报错原因", "什么原因")):
            return AssistantTurnIntent(intent=AssistantIntent.EXPLAIN_ERROR)
        if any(token in content for token in ("进度", "跑到哪里", "任务状态", "完成了吗")):
            return AssistantTurnIntent(intent=AssistantIntent.QUERY_TASK_STATUS)
        return None

    def _pending_action(
        self,
        session_id: str,
        parsed: AssistantTurnIntent,
        snapshot: AssistantContextSnapshot,
    ) -> AssistantAction:
        """按意图、参数和 revision 幂等创建待确认动作。"""
        capability = parsed.capability
        argument_digest = hashlib.sha256(
            json.dumps(
                parsed.arguments,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()
        idempotency_key = ":".join(
            (
                session_id,
                parsed.intent.value,
                capability or "none",
                str(snapshot.session_revision),
                argument_digest,
            )
        )
        existing = self.session_repo.find_assistant_action_by_idempotency_key(
            idempotency_key
        )
        if existing is not None:
            return existing
        action = AssistantAction(
            action_id=f"action_{uuid4().hex}",
            session_id=session_id,
            task_id=snapshot.active_task_id,
            intent=parsed.intent,
            capability=capability,
            arguments=parsed.arguments,
            session_revision=snapshot.session_revision,
            idempotency_key=idempotency_key,
            expires_at=datetime.now(UTC) + timedelta(minutes=10),
        )
        self.session_repo.save_assistant_action(action)
        return action

    @staticmethod
    def _reply(
        parsed: AssistantTurnIntent,
        snapshot: AssistantContextSnapshot,
        action: AssistantAction | None,
    ) -> str:
        """使用后端事实生成可降级的简体中文回复。"""
        if parsed.intent is AssistantIntent.QUERY_INPUT_STATUS:
            if snapshot.missing_inputs:
                return "当前还缺少：" + "、".join(snapshot.missing_inputs) + "。"
            return "创建任务所需的商品信息和主图已经齐全，SKU 图片可在商品表单补充。"
        if parsed.intent is AssistantIntent.QUERY_TASK_STATUS:
            if snapshot.run_status:
                return f"当前任务状态为 {snapshot.run_status}，Run ID 为 {snapshot.run_id}。"
            if snapshot.active_task_id:
                return "任务已经创建，但当前没有可读取的运行记录。"
            return "当前仍是创建草稿，还没有生成任务。"
        if parsed.intent is AssistantIntent.EXPLAIN_ERROR:
            if snapshot.recent_errors:
                return "最近记录的失败原因：" + "；".join(snapshot.recent_errors) + "。"
            return "当前 Session、Run 和能力结果中没有记录到明确错误。"
        if action is not None:
            labels = {
                AssistantIntent.UPDATE_DRAFT: "修改草稿",
                AssistantIntent.CREATE_TASK: "创建任务",
                AssistantIntent.RETRY_CAPABILITY: "重试能力",
                AssistantIntent.RESUME_CAPABILITY: "恢复能力",
                AssistantIntent.STOP_TASK: "停止任务",
            }
            return f"已准备“{labels[action.intent]}”操作，请确认后执行。"
        if parsed.intent is AssistantIntent.QUERY_CAPABILITY_RESULT:
            return "已读取当前标题、属性和图片能力状态，请在工作台查看详细结果。"
        return "我可以检查输入、查询进度和错误，并在你确认后创建或恢复任务。"
