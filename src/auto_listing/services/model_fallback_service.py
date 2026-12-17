"""构造 OpenAI 兼容模型调用，并统一标题和属性的主备路由。"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from functools import partial
from typing import Any, TypeVar

from langchain_core.messages import HumanMessage
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import Runnable
from langchain_openai import ChatOpenAI
from pydantic import BaseModel

from auto_listing.config.model_config import ModelProviderConfig, get_listing_model_provider
from auto_listing.domain.errors import ExternalConfigurationError
from auto_listing.services.retry_service import (
    ModelRetryConfig,
    invoke_model_with_fallback,
)

TResult = TypeVar("TResult")


def build_title_chain(
    prompt: ChatPromptTemplate,
    model: ChatOpenAI,
    schema: type[BaseModel],
    *,
    include_raw: bool = False,
) -> Runnable:
    """星池 Responses 通道通过 JSON 模式承载标题节点的嵌套结构。"""
    if getattr(model, "use_responses_api", False) and model.model_name in {
        "gpt-6.3-astra", "gpt-6.1-sol",
    }:
        prompt = prompt + HumanMessage(
            content=(
                "请按以下 JSON Schema 只输出一个完整的 JSON 对象，须包含全部必填字段，"
                "字段名严格一致。遵守原有业务规则和输入事实。"
                + json.dumps(schema.model_json_schema(), ensure_ascii=False)
            )
        )
        return prompt | model.with_structured_output(
            schema, method="json_mode", include_raw=include_raw
        )
    return prompt | model.with_structured_output(schema, include_raw=include_raw)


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
    """按主通道、第一备用、第二备用的顺序调用，跳过未配置的通道。"""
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
    fallback_call = build_call(get_listing_model_provider(fallback=1))
    second_call = build_call(get_listing_model_provider(fallback=2))
    calls = [call for call in (primary_call, fallback_call, second_call) if call is not None]
    if not calls:
        raise ExternalConfigurationError("标题和属性模型需要配置至少一个通道的地址和 API Key")
    return invoke_model_with_fallback(
        calls[0],
        calls[1] if len(calls) > 1 else None,
        retry_config,
        second_fallback_func=calls[2] if len(calls) > 2 else None,
        operation=operation if primary_call else f"{operation}.fallback",
    )
