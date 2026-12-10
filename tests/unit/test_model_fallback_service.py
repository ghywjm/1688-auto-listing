"""统一备用模型客户端的行为约束。"""

from __future__ import annotations

from auto_listing.config.model_config import get_model_fallback_config
from auto_listing.services.model_fallback_service import (
    build_provider_model_call,
    invoke_listing_model,
)
from auto_listing.services.retry_service import ModelRetryConfig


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


def test_listing_uses_fallback_when_primary_key_is_empty(monkeypatch) -> None:
    """主通道未开通时，标题和属性直接使用备用服务。"""
    monkeypatch.setenv("LISTING_MODEL_BASE_URL", "https://primary.example/v1")
    monkeypatch.setenv("LISTING_MODEL_API_KEY", "")
    monkeypatch.setenv("LISTING_MODEL_FALLBACK_BASE_URL", "https://fallback.example/v1")
    monkeypatch.setenv("LISTING_MODEL_FALLBACK_API_KEY", "listing-fallback-key")
    monkeypatch.setenv("MODEL_FALLBACK_API_KEY", "assistant-fallback-key")

    options = invoke_listing_model(
        model_factory=dict,
        model_name="gpt-6.1-sol",
        temperature=0,
        invoke_model=lambda model: model,
        retry_config=ModelRetryConfig(max_attempts=1),
        operation="peer_attribute_relevance",
    )

    assert options["base_url"] == "https://fallback.example/v1"
    assert options["api_key"] == "listing-fallback-key"
    assert options["model"] == "gpt-6.1-sol"
    assert options["use_responses_api"] is False
