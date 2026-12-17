"""工作流重试配置和策略。"""

from __future__ import annotations

import time
import os
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import Enum
from collections.abc import Callable
from typing import TypeVar

from auto_listing.domain.errors import ExternalWorkflowError


class RetryExhaustedError(Exception):
    """重试次数耗尽的异常，携带最终状态和原始异常。"""

    def __init__(self, message: str, state: RetryState, original_error: Exception):
        """保存错误消息、最终重试状态和触发耗尽的原始异常。"""
        super().__init__(message)
        self.state = state
        self.original_error = original_error


class ModelRetryExhaustedError(RuntimeError):
    """模型调用达到统一重试上限后的错误。"""

    def __init__(self, operation: str, attempts: int, errors: list[Exception]):
        """保存操作名、尝试次数和每次失败，供日志和工作台诊断。"""
        self.operation = operation
        self.attempts = attempts
        self.errors = list(errors)
        summary = " | ".join(str(error) for error in self.errors)
        super().__init__(f"模型操作 {operation} 在 {attempts} 次尝试后仍失败: {summary}")


class ModelFallbackExhaustedError(RuntimeError):
    """主模型触发切换后，备用模型也未能完成调用。"""

    def __init__(
        self,
        operation: str,
        primary_error: Exception,
        fallback_error: Exception,
    ) -> None:
        """说明 __init__ 的职责。"""
        self.operation = operation
        self.primary_error = primary_error
        self.fallback_error = fallback_error
        super().__init__(
            f"模型操作 {operation} 主模型与备用模型均失败: "
            f"primary={primary_error}; fallback={fallback_error}"
        )


class ModelOutputError(ValueError):
    """模型响应不符合节点契约，允许统一重试。"""


@dataclass(frozen=True)
class ModelRetryConfig:
    """所有同步模型调用共用的重试配置。"""

    max_attempts: int = 3
    initial_delay: float = 0.5
    max_delay: float = 8.0
    backoff_multiplier: float = 2.0

    def __post_init__(self) -> None:
        """校验模型调用的统一重试边界。"""
        if self.max_attempts < 1:
            raise ValueError("模型重试次数必须大于等于 1")
        if self.initial_delay < 0 or self.max_delay < 0:
            raise ValueError("模型重试延迟不能为负数")
        if self.backoff_multiplier < 1:
            raise ValueError("模型指数退避倍数必须大于等于 1")

    @classmethod
    def from_env(cls) -> "ModelRetryConfig":
        """从环境变量读取全局模型重试策略。"""
        return cls(
            max_attempts=int(os.getenv("MODEL_RETRY_MAX_ATTEMPTS", "3")),
            initial_delay=float(os.getenv("MODEL_RETRY_INITIAL_DELAY_SECONDS", "0.5")),
            max_delay=float(os.getenv("MODEL_RETRY_MAX_DELAY_SECONDS", "8")),
            backoff_multiplier=float(os.getenv("MODEL_RETRY_BACKOFF_MULTIPLIER", "2")),
        )

    def calculate_delay(self, retry_index: int) -> float:
        """计算第 retry_index 次重试前的指数退避时间。"""
        return min(
            self.initial_delay * (self.backoff_multiplier**retry_index),
            self.max_delay,
        )


def is_retryable_model_error(error: Exception) -> bool:
    """判断模型边界错误是否值得再次调用。"""
    message = str(error).lower()
    non_retryable_patterns = (
        "401",
        "403",
        "404",
        "422",
        "unauthorized",
        "forbidden",
        "authentication",
        "api key",
        "permission",
        "bad request",
        "invalid api",
        "quota exceeded",
        "配置错误",
        "鉴权失败",
    )
    if any(pattern in message for pattern in non_retryable_patterns):
        return False

    retryable_patterns = (
        "timeout",
        "timed out",
        "connection",
        "network",
        "unavailable",
        "rate limit",
        "too many requests",
        "429",
        "500",
        "502",
        "503",
        "504",
        "524",
        "parse",
        "parsing",
        "json",
        "schema",
        "structured output",
        "validation error",
        "input should be",
        "http/2 stream failed",
        "未返回文本",
        "格式",
        "结构化",
        "解析",
        "候选为空",
        "跨属性",
    )
    if isinstance(error, (TimeoutError, ConnectionError, OSError)):
        return True
    if any(pattern in message for pattern in retryable_patterns):
        return True
    # 模型边界的 ValueError 通常代表响应契约不满足；调用方不应把业务副作用放在这里。
    return isinstance(error, ValueError)


TModel = TypeVar("TModel")
logger = logging.getLogger(__name__)


def is_model_failover_error(error: Exception) -> bool:
    """主模型超时、额度不足、模型不可用或拒绝当前客户端时启用备用。"""
    if isinstance(error, TimeoutError):
        return True
    if getattr(error, "status_code", None) in (500, 502, 503, 504, 524):
        return True

    details = getattr(error, "body", None)
    if isinstance(details, dict):
        details = details.get("error", details)
        if isinstance(details, dict) and details.get("code") in (
            "model_not_found",
            "model_not_exist",
            "model_not_available",
            "client_not_allowed",
        ):
            return True

    message = str(error).lower()
    failover_patterns = (
        "model_not_found",
        "model_not_exist",
        "model_not_available",
        "model not exist",
        "model does not exist",
        "model not found",
        "timeout",
        "timed out",
        "request timeout",
        "read timeout",
        "connect timeout",
        "http 402",
        "error code: 402",
        "status code: 402",
        "status_code=402",
        "payment required",
        "http 429",
        "error code: 429",
        "status code: 429",
        "status_code=429",
        "too many requests",
        "rate limit",
        "insufficient_quota",
        "quota exceeded",
        "quota_exceeded",
        "balance",
        "额度不足",
        "余额不足",
        "额度已用完",
    )
    return any(pattern in message for pattern in failover_patterns)


def invoke_model_with_fallback(
    primary_func: Callable[[], TModel],
    fallback_func: Callable[[], TModel] | None,
    config: ModelRetryConfig | None = None,
    *,
    second_fallback_func: Callable[[], TModel] | None = None,
    operation: str = "model_call",
    sleep: Callable[[float], None] | None = None,
) -> TModel:
    """调用主模型，遇到可切换的供应商错误立即调用备用模型。"""
    policy = config or ModelRetryConfig.from_env()
    sleep_fn = sleep or time.sleep
    primary_errors: list[Exception] = []

    for attempt in range(policy.max_attempts):
        if attempt:
            sleep_fn(policy.calculate_delay(attempt - 1))
        try:
            return primary_func()
        except Exception as exc:
            primary_errors.append(exc)
            if fallback_func is not None and is_model_failover_error(exc):
                logger.warning(
                    "模型操作 %s 的主模型不可用，切换备用模型: %s",
                    operation,
                    exc,
                )
                try:
                    return invoke_model_with_fallback(
                        fallback_func,
                        second_fallback_func,
                        policy,
                        operation=f"{operation}.fallback",
                        sleep=sleep_fn,
                    )
                except Exception as fallback_exc:
                    raise ModelFallbackExhaustedError(
                        operation,
                        exc,
                        fallback_exc,
                    ) from fallback_exc

            if not is_retryable_model_error(exc):
                raise
            if attempt + 1 >= policy.max_attempts:
                raise ModelRetryExhaustedError(
                    operation,
                    attempt + 1,
                    primary_errors,
                ) from exc

    raise AssertionError("模型故障转移循环异常终止")


def retry_model_call(
    func: Callable[[], TModel],
    config: ModelRetryConfig | None = None,
    *,
    operation: str = "model_call",
    sleep: Callable[[float], None] | None = None,
) -> TModel:
    """以统一指数退避调用模型，并在结果校验成功后返回。"""
    policy = config or ModelRetryConfig.from_env()
    sleep_fn = sleep or time.sleep
    errors: list[Exception] = []

    for attempt in range(policy.max_attempts):
        if attempt:
            sleep_fn(policy.calculate_delay(attempt - 1))
        try:
            return func()
        except Exception as exc:
            errors.append(exc)
            if not is_retryable_model_error(exc):
                raise
            if attempt + 1 >= policy.max_attempts:
                raise ModelRetryExhaustedError(operation, attempt + 1, errors) from exc

    raise AssertionError("模型重试循环异常终止")


class RetryStrategy(str, Enum):
    """重试策略类型。"""

    IMMEDIATE = "immediate"  # 立即重试
    FIXED_DELAY = "fixed_delay"  # 固定延迟
    EXPONENTIAL_BACKOFF = "exponential_backoff"  # 指数退避


@dataclass(frozen=True)
class RetryConfig:
    """工作流重试配置。"""

    max_attempts: int = 3  # 最大尝试次数（包括首次）
    strategy: RetryStrategy = RetryStrategy.EXPONENTIAL_BACKOFF
    initial_delay: float = 1.0  # 初始延迟（秒）
    max_delay: float = 60.0  # 最大延迟（秒）
    backoff_multiplier: float = 2.0  # 退避倍数

    def __post_init__(self) -> None:
        """禁止调用方把生产传输重试次数放宽或缩短。"""
        if self.max_attempts != 3:
            raise ValueError("工作流传输重试次数必须固定为 3")

    def calculate_delay(self, attempt: int) -> float:
        """计算第N次重试的延迟时间。

        Args:
            attempt: 当前尝试次数（0-based，首次执行为0）

        Returns:
            延迟秒数
        """
        if self.strategy == RetryStrategy.IMMEDIATE:
            return 0.0

        if self.strategy == RetryStrategy.FIXED_DELAY:
            return self.initial_delay

        # 指数退避: initial_delay * (multiplier ^ attempt)
        delay = self.initial_delay * (self.backoff_multiplier**attempt)
        return min(delay, self.max_delay)


@dataclass
class RetryState:
    """工作流重试状态。"""

    attempt: int = 0  # 当前尝试次数（0-based）
    last_error: str | None = None  # 最后一次错误信息
    last_attempt_at: str | None = None  # 最后一次尝试时间（ISO格式）


def is_retryable_error(error: Exception) -> bool:
    """判断错误是否可重试。

    可重试错误包括：
    - 网络超时
    - 临时服务不可用
    - 限流错误

    不可重试错误包括：
    - 输入参数错误
    - 认证失败
    - 资源不存在
    """
    error_message = str(error).lower()

    # 不可重试的错误模式
    non_retryable_patterns = [
        "invalid",
        "unauthorized",
        "forbidden",
        "not found",
        "bad request",
        "validation error",
        "authentication",
        "api key",
        "permission",
        "401",
        "403",
        "404",
        "422",
        "参数错误",
        "输入不合法",
        "认证失败",
        "权限不足",
        "不存在",
        "签名错误",
    ]

    for pattern in non_retryable_patterns:
        if pattern in error_message:
            return False

    # 可重试的错误模式
    retryable_patterns = [
        "timeout",
        "connection",
        "network",
        "unavailable",
        "rate limit",
        "too many requests",
        "429",
        "500",
        "503",
        "504",
        "524",  # Cloudflare timeout
        "502",  # Bad Gateway
        "连接",
        "超时",
        "限流",
        "暂时不可用",
        "临时不可用",
        "http request failed",  # HTTP 错误
    ]

    for pattern in retryable_patterns:
        if pattern in error_message:
            return True

    # 未明确识别为瞬时故障时不自动重试，避免确定性错误反复消耗请求。
    return False


T = TypeVar("T")


def retry_with_backoff(
    func: Callable[[], T],
    config: RetryConfig,
    retry_state: RetryState | None = None,
    *,
    before_attempt: Callable[[], None] | None = None,
) -> tuple[T, RetryState]:
    """使用退避策略重试函数执行。

    Args:
        func: 要执行的函数
        config: 重试配置
        retry_state: 现有重试状态（用于恢复）

    Returns:
        (函数返回值, 最终重试状态)

    Raises:
        RetryExhaustedError: 达到最大重试次数，携带状态和原始异常
        其他异常: 不可重试的错误直接抛出
    """
    state = retry_state or RetryState()
    last_exception: Exception | None = None
    if state.attempt >= config.max_attempts:
        original_error = ExternalWorkflowError(state.last_error or "上次传输重试错误未记录")
        raise RetryExhaustedError(
            f"重试次数已耗尽（{state.attempt}/{config.max_attempts}）",
            state,
            original_error,
        )

    while state.attempt < config.max_attempts:
        try:
            # 如果不是首次尝试，先延迟
            if state.attempt > 0:
                delay = config.calculate_delay(state.attempt - 1)
                if delay > 0:
                    _sleep_with_guard(delay, before_attempt)

            if before_attempt is not None:
                before_attempt()

            # 执行函数
            result = func()

            # 成功，返回结果
            return result, state

        except Exception as exc:
            last_exception = exc
            state.last_error = str(exc)
            state.last_attempt_at = datetime.now(UTC).isoformat()

            # 判断是否可重试
            if not is_retryable_error(exc):
                # 不可重试的错误，直接抛出
                raise

            # 增加尝试次数
            state.attempt += 1

            # 如果已达最大尝试次数，抛出携带状态的异常
            if state.attempt >= config.max_attempts:
                raise RetryExhaustedError(
                    f"重试次数已耗尽（{state.attempt}/{config.max_attempts}）",
                    state,
                    exc,
                )

            # 否则继续重试循环
            continue

    # 理论上不会到这里，但为了类型安全
    if last_exception:
        raise RetryExhaustedError(
            "重试循环异常终止",
            state,
            last_exception,
        )
    raise RuntimeError("重试循环异常终止")


def _sleep_with_guard(
    delay: float,
    before_attempt: Callable[[], None] | None,
) -> None:
    """分段等待退避时间，使持久化停止能在等待期间快速生效。"""
    if before_attempt is None:
        time.sleep(delay)
        return
    deadline = time.monotonic() + delay
    while True:
        before_attempt()
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        time.sleep(min(remaining, 0.25))
