"""使用统一模型重试边界解析 Session 助手受控意图。"""

from __future__ import annotations

import json
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field, JsonValue

from auto_listing.config.model_config import (
    get_model_fallback_config,
    get_service_model,
    get_service_temperature,
)
from auto_listing.domain.assistant import (
    AssistantContextSnapshot,
    AssistantIntent,
    AssistantTurnIntent,
)
from auto_listing.services.model_fallback_service import (
    build_provider_model_call,
    model_request_timeout_seconds,
)
from auto_listing.services.retry_service import (
    ModelRetryConfig,
    invoke_model_with_fallback,
)

_CAPABILITIES = {"title", "attributes"}


class _AssistantIntentCandidate(BaseModel):
    """模型边界的松散候选，最终仍由代码白名单校验。"""

    intent: str = AssistantIntent.GENERAL_GUIDANCE.value
    capability: str | None = None
    arguments: dict[str, JsonValue] = Field(default_factory=dict)


class AssistantIntentParser:
    """把自然语言转换为不具执行权的受控意图。"""

    def __init__(
        self,
        *,
        model: Any | None = None,
        fallback_model: Any | None = None,
        model_name: str | None = None,
        temperature: float | None = None,
        retry_config: ModelRetryConfig | None = None,
    ) -> None:
        """配置主模型、备用模型和统一重试策略。"""
        self.model_name = model_name or get_service_model("assistant")
        self.temperature = (
            temperature
            if temperature is not None
            else get_service_temperature("assistant")
        )
        self.model = model or ChatOpenAI(
            model=self.model_name,
            temperature=self.temperature,
            timeout=model_request_timeout_seconds(),
            max_retries=0,
        )
        self.fallback_model = fallback_model
        self.retry_config = retry_config or ModelRetryConfig.from_env()

    def parse(
        self,
        content: str,
        snapshot: AssistantContextSnapshot,
    ) -> AssistantTurnIntent:
        """解析意图并用代码白名单收敛模型输出。"""
        messages = [
            SystemMessage(content=self._system_prompt()),
            HumanMessage(
                content=json.dumps(
                    {
                        "user_message": content,
                        "session_facts": snapshot.model_dump(mode="json"),
                    },
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
            ),
        ]
        structured_models: dict[int, Any] = {}

        def invoke(model: Any) -> _AssistantIntentCandidate:
            """调用指定模型并校验结构化意图结果。"""
            structured = structured_models.get(id(model))
            if structured is None:
                structured = model.with_structured_output(_AssistantIntentCandidate)
                structured_models[id(model)] = structured
            return _AssistantIntentCandidate.model_validate(structured.invoke(messages))

        if self.fallback_model is not None:
            def fallback_call() -> _AssistantIntentCandidate:
                """使用注入的备用模型解析同一组消息。"""
                return invoke(self.fallback_model)
        else:
            fallback_call = build_provider_model_call(
                get_model_fallback_config(),
                model_factory=ChatOpenAI,
                model_name=self.model_name,
                temperature=self.temperature,
                invoke_model=invoke,
            )
        candidate = invoke_model_with_fallback(
            lambda: invoke(self.model),
            fallback_call,
            self.retry_config,
            operation="session_assistant_intent",
        )
        return self._sanitize(candidate)

    @staticmethod
    def _sanitize(candidate: _AssistantIntentCandidate) -> AssistantTurnIntent:
        """拒绝未知意图和未知能力，避免模型获得任意工具执行权。"""
        try:
            intent = AssistantIntent(candidate.intent)
        except ValueError:
            return AssistantTurnIntent(intent=AssistantIntent.GENERAL_GUIDANCE)
        capability = candidate.capability
        if capability is not None and capability not in _CAPABILITIES:
            return AssistantTurnIntent(intent=AssistantIntent.GENERAL_GUIDANCE)
        return AssistantTurnIntent(
            intent=intent,
            capability=capability,
            arguments=candidate.arguments,
        )

    @staticmethod
    def _system_prompt() -> str:
        """返回不包含凭证和实现细节的受控意图提示词。"""
        intents = "、".join(item.value for item in AssistantIntent)
        return (
            "你是1688商品发布系统的意图解析器。"
            "你没有执行权限，只能根据用户消息和服务端事实选择一个受控意图。"
            f"允许的意图：{intents}。"
            "能力名称只允许 title、attributes。"
            "不得输出SQL、URL、函数名、凭证、外部任务ID或未注册工具。"
            "无法确定时选择 GENERAL_GUIDANCE，并返回空参数。"
        )
