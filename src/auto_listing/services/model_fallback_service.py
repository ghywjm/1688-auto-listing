"""构造 OpenAI 兼容模型调用，并统一标题和属性的主备路由。"""

from __future__ import annotations

import os
from collections.abc import Callable
from functools import partial
from typing import Any, TypeVar

from auto_listing.config.model_config import ModelProviderConfig, get_listing_model_provider
from auto_listing.domain.errors import ExternalConfigurationError
from auto_listing.services.retry_service import (
    ModelRetryConfig,
    invoke_model_with_fallback,
    retry_model_call,
)

TResult = TypeVar("TResult")


def model_request_timeout_seconds() -> float:
    """返回主、备用模型共用的单次请求超时。"""
    return float(os.getenv("MODEL_REQUEST_TIMEOUT_SECONDS", "360"))


def build_provider_model_call(
    config: ModelProviderConfig,
    *,
    model_factory: Callable[..., Any],
    model_name: str,
    temperature: float,
    invoke_model: Callable[[Any], TResult],
    timeout_seconds: float | None = None,
) -> Callable[[], TResult] | None:
    """仅在配置完整时提供调用，并在首次调用时创建客户端。"""
    if not config.enabled:
        return None

    model: Any | None = None

    def invoke() -> TResult:
        """复用当前通道的客户端完成调用。"""
        nonlocal model
        if model is None:
            model = model_factory(
                model=config.model or model_name,
                temperature=temperature,
                api_key=config.api_key,
                base_url=config.base_url,
                timeout=(
                    timeout_seconds
                    if timeout_seconds is not None
                    else model_request_timeout_seconds()
                ),
                max_retries=0,
                streaming=True,
                use_responses_api=config.use_responses_api,
                store=False if config.use_responses_api else None,
                default_headers=config.default_headers,
            )
        return invoke_model(model)

    return invoke


def invoke_listing_model(
    *,
    model_factory: Callable[..., Any],
    model_name: str,
    temperature: float,
    invoke_model: Callable[[Any], TResult],
    retry_config: ModelRetryConfig,
    operation: str,
    timeout_seconds: float | None = None,
    primary_model: Any | None = None,
) -> TResult:
    """标题和属性优先使用主通道，主通道未启用时直接调用备用。"""
    build_call = partial(
        build_provider_model_call,
        model_factory=model_factory,
        model_name=model_name,
        temperature=temperature,
        invoke_model=invoke_model,
        timeout_seconds=timeout_seconds,
    )
    primary_call = (
        partial(invoke_model, primary_model)
        if primary_model is not None
        else build_call(get_listing_model_provider())
    )
    fallback_call = build_call(get_listing_model_provider(fallback=True))
    if primary_call is not None:
        return invoke_model_with_fallback(
            primary_call,
            fallback_call,
            retry_config,
            operation=operation,
        )
    if fallback_call is not None:
        return retry_model_call(fallback_call, retry_config, operation=f"{operation}.fallback")
    raise ExternalConfigurationError("标题和属性模型需要配置至少一个通道的地址和 API Key")
