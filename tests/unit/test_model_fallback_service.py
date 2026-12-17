"""统一备用模型客户端的行为约束。"""

from __future__ import annotations

import json

import httpx
import pytest
from langchain_core.prompts import ChatPromptTemplate
from langchain_openai import ChatOpenAI

from auto_listing.config.model_config import ModelProviderConfig, get_model_fallback_config
from auto_listing.services.keyword_planner_service import KeywordPlanningResult
from auto_listing.services.model_fallback_service import (
    build_provider_model_call,
    build_title_chain,
    invoke_listing_model,
)
from auto_listing.services.retry_service import ModelFallbackExhaustedError, ModelRetryConfig


@pytest.mark.parametrize(
    ("enabled", "successful", "expected"),
    [
        ("abc", "a", "a"),
        ("abc", "b", "ab"),
        ("abc", "c", "abc"),
        ("ac", "c", "ac"),
        ("bc", "c", "bc"),
        ("c", "c", "c"),
        ("abc", "", "abccc"),
    ],
)
def test_listing_provider_order(monkeypatch, enabled, successful, expected):
    """同名 Luna 也按通道切换，只有末级在持续超时时重试。"""
    for key, prefix in zip("abc", ("LISTING_MODEL", "LISTING_MODEL_FALLBACK", "LISTING_MODEL_FALLBACK_2")):
        monkeypatch.setenv(f"{prefix}_BASE_URL", f"https://{key}.example/v1")
        monkeypatch.setenv(f"{prefix}_API_KEY", key if key in enabled else "")
        monkeypatch.setenv(f"{prefix}_HEADERS", "{}")
    monkeypatch.setenv("LISTING_MODEL_FALLBACK_MODEL", "gpt-6.1-sol")
    monkeypatch.setenv("LISTING_MODEL_FALLBACK_2_MODEL", "gpt-6-luna")
    monkeypatch.setenv("MODEL_FALLBACK_API_KEY", "assistant-only")
    calls = []

    def invoke(options):
        key = options["api_key"]
        calls.append(key)
        assert options["base_url"] == f"https://{key}.example/v1"
        assert options["model"] == ("gpt-6.1-sol" if key == "b" else "gpt-6-luna")
        if key != successful:
            raise TimeoutError(f"timeout {key}")
        return key

    def run():
        return invoke_listing_model(
            model_factory=dict, model_name="gpt-6-luna", temperature=0,
            invoke_model=invoke, retry_config=ModelRetryConfig(initial_delay=0),
            operation="title_generator",
        )

    if successful:
        assert run() == successful
    else:
        with pytest.raises(ModelFallbackExhaustedError, match="timeout a.*timeout b.*timeout c"):
            run()
    assert "".join(calls) == expected


def test_fallback_model_uses_streaming_to_keep_long_requests_alive(monkeypatch) -> None:
    """备用端应流式传输，避免长请求被中转站 60 秒网关断开。"""
    created_kwargs: dict[str, object] = {}

    class FakeModel:
        """用于记录统一构造器参数的测试模型。"""

    def model_factory(**kwargs):
        """保存备用模型构造参数并返回测试模型。"""
        created_kwargs.update(kwargs)
        return FakeModel()

    monkeypatch.setenv("MODEL_FALLBACK_BASE_URL", "https://fallback.example/v1")
    monkeypatch.setenv("MODEL_FALLBACK_API_KEY", "test-key")
    monkeypatch.setenv("MODEL_FALLBACK_MODEL", "fallback-model")

    call = build_provider_model_call(
        get_model_fallback_config(),
        model_factory=model_factory,
        model_name="primary-model",
        temperature=0.3,
        invoke_model=lambda model: model,
    )

    assert call is not None
    assert isinstance(call(), FakeModel)
    assert created_kwargs["streaming"] is True


def test_provider_headers_reach_responses_model_and_http_request() -> None:
    """主通道客户端标识必须实际进入模型的 HTTP 请求。"""
    received = []
    headers = {"User-Agent": "codex_cli_rs/test", "originator": "codex_cli_rs"}

    def handle(request):
        """记录请求并返回最小的 Responses API 流式响应。"""
        received.append(request)
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text='data: {"type":"response.completed","response":{"id":"resp-test",'
            '"object":"response","created_at":1,"model":"test-model","status":"completed",'
            '"output":[{"id":"msg-test","type":"message","role":"assistant",'
            '"status":"completed","content":[{"type":"output_text","text":"ok",'
            '"annotations":[]}]}],"usage":{"input_tokens":1,"output_tokens":1,'
            '"total_tokens":2}}}\n\n',
        )

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        call = build_provider_model_call(
            ModelProviderConfig(
                base_url="https://primary.example/v1",
                api_key="test-key",
                use_responses_api=True,
                default_headers=headers,
            ),
            model_factory=lambda **kwargs: ChatOpenAI(http_client=client, **kwargs),
            model_name="test-model",
            temperature=0,
            invoke_model=lambda model: model.invoke("hello"),
        )
        assert call is not None
        call()

    assert len(received) == 1
    assert received[0].url.path == "/v1/responses"
    assert received[0].headers["User-Agent"] == headers["User-Agent"]
    assert received[0].headers["originator"] == headers["originator"]


def test_listing_failure_routes_to_independent_astra_provider(monkeypatch) -> None:
    """主模型故障后实际创建 Astra Responses 客户端，不沿用 Luna。"""
    monkeypatch.setenv("LISTING_MODEL_BASE_URL", "https://primary.example/v1")
    monkeypatch.setenv("LISTING_MODEL_API_KEY", "primary-test")
    monkeypatch.setenv("LISTING_MODEL_PROTOCOL", "chat_completions")
    monkeypatch.setenv("LISTING_MODEL_HEADERS", "{}")
    monkeypatch.setenv("LISTING_MODEL_FALLBACK_BASE_URL", "https://fallback.example/v1")
    monkeypatch.setenv("LISTING_MODEL_FALLBACK_API_KEY", "fallback-test")
    monkeypatch.setenv("LISTING_MODEL_FALLBACK_MODEL", "gpt-6.3-astra")
    monkeypatch.setenv("LISTING_MODEL_FALLBACK_PROTOCOL", "responses")
    monkeypatch.setenv("LISTING_MODEL_FALLBACK_HEADERS", '{"originator":"test-client"}')
    calls = []

    def invoke(options):
        """记录当前请求使用的模型选项。"""
        calls.append(options)
        if options["model"] == "gpt-6-luna":
            raise httpx.ReadTimeout("request timed out")
        return options

    result = invoke_listing_model(
        model_factory=dict, model_name="gpt-6-luna", temperature=0,
        invoke_model=invoke, retry_config=ModelRetryConfig(max_attempts=1),
        operation="fallback-test",
    )
    assert len(calls) == 2
    assert result["model"] == "gpt-6.3-astra"
    assert result["use_responses_api"] is True
    assert result["default_headers"] == {"originator": "test-client"}


@pytest.mark.parametrize("valid", [True, False])
@pytest.mark.parametrize("model_name", ["gpt-6.3-astra", "gpt-6.1-sol"])
def test_astra_title_responses_supplies_schema_and_validates_result(valid, model_name) -> None:
    """星池按 JSON 模式请求，必填字段仍由原规划模型校验。"""
    payload = {"keyword_groups": {}}
    if valid:
        payload["product_anchor"] = "渔夫帽"
    answer = json.dumps(payload, ensure_ascii=False)

    def handle(request):
        """模拟模型请求与切换响应。"""
        body = json.loads(request.content)
        assert request.url.path == "/v1/responses"
        assert body["text"]["format"]["type"] == "json_object"
        assert body["input"][0]["content"] == "商品：豹纹渔夫帽"
        instruction = body["input"][-1]["content"]
        assert (
            json.loads(instruction[instruction.index("{") :])
            == KeywordPlanningResult.model_json_schema()
        )
        return httpx.Response(
            200,
            json={
                "id": "resp-test",
                "object": "response",
                "created_at": 1,
                "model": body["model"],
                "status": "completed",
                "output": [
                    {
                        "id": "msg-test",
                        "type": "message",
                        "role": "assistant",
                        "status": "completed",
                        "content": [{"type": "output_text", "text": answer, "annotations": []}],
                    }
                ],
            },
        )

    prompt = ChatPromptTemplate.from_messages([("human", "商品：{product}")])
    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        model = ChatOpenAI(
            model=model_name,
            use_responses_api=True,
            api_key="test-key",
            base_url="https://primary.example/v1",
            http_client=client,
        )
        chain = build_title_chain(prompt, model, KeywordPlanningResult, include_raw=True)
        result = chain.invoke({"product": "豹纹渔夫帽"})
    assert len(prompt.messages) == 1
    assert result["raw"].text == answer
    if valid:
        assert result["parsed"].product_anchor == "渔夫帽"
    else:
        assert result["parsed"] is None
        assert "product_anchor" in str(result["parsing_error"])


def test_listing_uses_fallback_when_primary_key_is_empty(monkeypatch) -> None:
    """主通道未开通时，标题和属性直接使用备用服务。"""
    monkeypatch.setenv("LISTING_MODEL_BASE_URL", "https://primary.example/v1")
    monkeypatch.setenv("LISTING_MODEL_API_KEY", "")
    monkeypatch.setenv("LISTING_MODEL_FALLBACK_BASE_URL", "https://fallback.example/v1")
    monkeypatch.setenv("LISTING_MODEL_FALLBACK_API_KEY", "listing-fallback-key")
    monkeypatch.setenv("MODEL_FALLBACK_API_KEY", "assistant-fallback-key")

    options = invoke_listing_model(
        model_factory=dict,
        model_name="gpt-6.3-astra",
        temperature=0,
        invoke_model=lambda model: model,
        retry_config=ModelRetryConfig(max_attempts=1),
        operation="peer_attribute_relevance",
    )

    assert options["base_url"] == "https://fallback.example/v1"
    assert options["api_key"] == "listing-fallback-key"
    assert options["model"] == "gpt-6.3-astra"
    assert options["use_responses_api"] is False
