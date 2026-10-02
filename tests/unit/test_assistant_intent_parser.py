"""助手模型意图解析器的白名单和故障转移测试。"""

from auto_listing.domain.assistant import (
    AssistantContextSnapshot,
    AssistantIntent,
)
from auto_listing.services.assistant_intent_parser import AssistantIntentParser
from auto_listing.services.retry_service import ModelRetryConfig


class FakeStructuredModel:
    """记录模型输入并返回指定结构化结果。"""

    def __init__(self, response=None, error: Exception | None = None) -> None:
        self.response = response
        self.error = error
        self.messages = None
        self.schema = None

    def with_structured_output(self, schema):
        self.schema = schema
        return self

    def invoke(self, messages):
        self.messages = messages
        if self.error is not None:
            raise self.error
        return self.response


def _snapshot() -> AssistantContextSnapshot:
    return AssistantContextSnapshot(
        session_id="SESSION-1",
        session_status="ACTIVE",
        session_revision=2,
        missing_inputs=["主图"],
    )


def test_parser_rejects_unknown_tool_and_falls_back_to_guidance() -> None:
    model = FakeStructuredModel({"intent": "RUN_SQL", "arguments": {"sql": "DROP"}})
    parser = AssistantIntentParser(
        model=model,
        retry_config=ModelRetryConfig(max_attempts=1, initial_delay=0),
    )

    result = parser.parse("执行 SQL", _snapshot())

    assert result.intent is AssistantIntent.GENERAL_GUIDANCE
    assert result.arguments == {}


def test_parser_rejects_unknown_capability_and_does_not_leak_secrets(
    monkeypatch,
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "primary-secret")
    monkeypatch.setenv("MODEL_FALLBACK_API_KEY", "fallback-secret")
    model = FakeStructuredModel(
        {"intent": "RETRY_CAPABILITY", "capability": "publish", "arguments": {}}
    )
    parser = AssistantIntentParser(
        model=model,
        retry_config=ModelRetryConfig(max_attempts=1, initial_delay=0),
    )

    result = parser.parse("重试发布", _snapshot())

    assert result.intent is AssistantIntent.GENERAL_GUIDANCE
    prompt = str(model.messages)
    assert "primary-secret" not in prompt
    assert "fallback-secret" not in prompt


def test_parser_switches_to_injected_fallback_after_primary_timeout() -> None:
    primary = FakeStructuredModel(error=TimeoutError("request timed out"))
    fallback = FakeStructuredModel(
        {"intent": "QUERY_TASK_STATUS", "capability": None, "arguments": {}}
    )
    parser = AssistantIntentParser(
        model=primary,
        fallback_model=fallback,
        retry_config=ModelRetryConfig(max_attempts=1, initial_delay=0),
    )

    result = parser.parse("现在到哪里了", _snapshot())

    assert result.intent is AssistantIntent.QUERY_TASK_STATUS
    assert primary.messages is not None
    assert fallback.messages is not None
