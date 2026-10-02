"""统一备用模型客户端的行为约束。"""

from __future__ import annotations

from auto_listing.services.model_fallback_service import build_fallback_model_call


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

    call = build_fallback_model_call(
        model_factory=model_factory,
        primary_model_name="primary-model",
        temperature=0.3,
        invoke_model=lambda model: model,
    )

    assert call is not None
    assert isinstance(call(), FakeModel)
    assert created_kwargs["streaming"] is True
