"""为所有 OpenAI 兼容模型节点构造统一的备用调用。"""

from __future__ import annotations

import os
from collections.abc import Callable
from typing import Any, TypeVar

from auto_listing.config.model_config import get_model_fallback_config


TResult = TypeVar("TResult")


def model_request_timeout_seconds() -> float:
    """返回主、备用模型共用的单次请求超时。"""
    return float(os.getenv("MODEL_REQUEST_TIMEOUT_SECONDS", "360"))


def build_fallback_model_call(
    *,
    model_factory: Callable[..., Any],
    primary_model_name: str,
    temperature: float,
    invoke_model: Callable[[Any], TResult],
    timeout_seconds: float | None = None,
) -> Callable[[], TResult] | None:
    """配置完整时返回惰性备用调用，否则明确关闭故障转移。"""
    config = get_model_fallback_config()
    if not config.enabled:
        return None

    fallback_model: Any | None = None

    def invoke() -> TResult:
        """说明 invoke 的职责。"""
        nonlocal fallback_model
        if fallback_model is None:
            fallback_model = model_factory(
                model=config.model or primary_model_name,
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
            )
        return invoke_model(fallback_model)

    return invoke
