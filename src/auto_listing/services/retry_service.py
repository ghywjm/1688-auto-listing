"""工作流重试配置和策略。"""

from __future__ import annotations

import time
from dataclasses import dataclass
from enum import Enum
from typing import TypeVar, Callable

from auto_listing.domain.errors import ExternalWorkflowError


class RetryExhaustedError(Exception):
    """重试次数耗尽的异常，携带最终状态和原始异常。"""

    def __init__(self, message: str, state: RetryState, original_error: Exception):
        super().__init__(message)
        self.state = state
        self.original_error = original_error


class RetryStrategy(str, Enum):
    """重试策略类型。"""

    IMMEDIATE = "immediate"  # 立即重试
    FIXED_DELAY = "fixed_delay"  # 固定延迟
    EXPONENTIAL_BACKOFF = "exponential_backoff"  # 指数退避


@dataclass
class RetryConfig:
    """工作流重试配置。"""

    max_attempts: int = 3  # 最大尝试次数（包括首次）
    strategy: RetryStrategy = RetryStrategy.EXPONENTIAL_BACKOFF
    initial_delay: float = 1.0  # 初始延迟（秒）
    max_delay: float = 60.0  # 最大延迟（秒）
    backoff_multiplier: float = 2.0  # 退避倍数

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
        delay = self.initial_delay * (self.backoff_multiplier ** attempt)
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
        "参数错误",
        "输入不合法",
        "认证失败",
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
        "503",
        "504",
        "524",  # Cloudflare timeout
        "502",  # Bad Gateway
        "连接",
        "超时",
        "限流",
        "720712044",  # Coze HTTP request failed
        "720712043",  # Coze HTTP request failed (另一个变体)
        "http request failed",  # Coze HTTP 错误通用模式
    ]

    for pattern in retryable_patterns:
        if pattern in error_message:
            return True

    # 默认认为外部工作流错误可重试
    return isinstance(error, ExternalWorkflowError)


T = TypeVar('T')


def retry_with_backoff(
    func: Callable[[], T],
    config: RetryConfig,
    retry_state: RetryState | None = None,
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

    while state.attempt < config.max_attempts:
        try:
            # 如果不是首次尝试，先延迟
            if state.attempt > 0:
                delay = config.calculate_delay(state.attempt - 1)
                if delay > 0:
                    time.sleep(delay)

            # 执行函数
            result = func()

            # 成功，返回结果
            return result, state

        except Exception as exc:
            last_exception = exc
            state.last_error = str(exc)
            from datetime import datetime, UTC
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
            f"重试循环异常终止",
            state,
            last_exception,
        )
    raise RuntimeError("重试循环异常终止")
