"""测试工作流重试机制。"""

from __future__ import annotations

import pytest

from auto_listing.domain.errors import ExternalWorkflowError
from auto_listing.services.retry_service import (
    RetryConfig,
    RetryExhaustedError,
    RetryState,
    RetryStrategy,
    is_retryable_error,
    retry_with_backoff,
)


def test_retry_config_immediate():
    """测试立即重试策略。"""
    config = RetryConfig(strategy=RetryStrategy.IMMEDIATE)
    assert config.calculate_delay(0) == 0.0
    assert config.calculate_delay(1) == 0.0
    assert config.calculate_delay(5) == 0.0


def test_retry_config_fixed_delay():
    """测试固定延迟策略。"""
    config = RetryConfig(strategy=RetryStrategy.FIXED_DELAY, initial_delay=2.0)
    assert config.calculate_delay(0) == 2.0
    assert config.calculate_delay(1) == 2.0
    assert config.calculate_delay(5) == 2.0


def test_retry_config_exponential_backoff():
    """测试指数退避策略。"""
    config = RetryConfig(
        strategy=RetryStrategy.EXPONENTIAL_BACKOFF,
        initial_delay=1.0,
        max_delay=10.0,
        backoff_multiplier=2.0,
    )
    assert config.calculate_delay(0) == 1.0  # 1.0 * 2^0
    assert config.calculate_delay(1) == 2.0  # 1.0 * 2^1
    assert config.calculate_delay(2) == 4.0  # 1.0 * 2^2
    assert config.calculate_delay(3) == 8.0  # 1.0 * 2^3
    assert config.calculate_delay(4) == 10.0  # min(16.0, 10.0)


def test_retry_config_rejects_any_attempt_limit_other_than_three() -> None:
    """传输层重试上限必须固定为三次，禁止调用方放宽。"""
    with pytest.raises(ValueError, match="固定为 3"):
        RetryConfig(max_attempts=5)
    with pytest.raises(ValueError, match="固定为 3"):
        RetryConfig(max_attempts=2)


def test_is_retryable_error_network_errors():
    """测试网络相关错误可重试。"""
    assert is_retryable_error(ExternalWorkflowError("Connection timeout"))
    assert is_retryable_error(ExternalWorkflowError("Network unavailable"))
    assert is_retryable_error(ExternalWorkflowError("Rate limit exceeded"))
    assert is_retryable_error(ExternalWorkflowError("503 Service Unavailable"))
    assert is_retryable_error(ExternalWorkflowError("连接超时"))


def test_is_retryable_error_non_retryable():
    """测试输入错误不可重试。"""
    assert not is_retryable_error(ValueError("Invalid input"))
    assert not is_retryable_error(ExternalWorkflowError("Unauthorized"))
    assert not is_retryable_error(ExternalWorkflowError("Bad request"))
    assert not is_retryable_error(ExternalWorkflowError("Not found"))
    assert not is_retryable_error(ExternalWorkflowError("参数错误"))
    assert not is_retryable_error(ExternalWorkflowError("Authentication failed"))
    assert not is_retryable_error(ExternalWorkflowError("Unexpected workflow error"))


def test_retry_with_backoff_success_first_attempt():
    """测试首次尝试成功。"""
    call_count = 0

    def func():
        """记录首次成功函数的调用次数。"""
        nonlocal call_count
        call_count += 1
        return "success"

    config = RetryConfig(max_attempts=3, strategy=RetryStrategy.IMMEDIATE)
    result, state = retry_with_backoff(func, config)

    assert result == "success"
    assert call_count == 1
    assert state.attempt == 0
    assert state.last_error is None


def test_retry_with_backoff_success_after_retries():
    """测试重试后成功。"""
    call_count = 0

    def func():
        """前两次模拟网络失败，第三次返回成功。"""
        nonlocal call_count
        call_count += 1
        if call_count < 3:
            raise ExternalWorkflowError("Network timeout")
        return "success"

    config = RetryConfig(max_attempts=3, strategy=RetryStrategy.IMMEDIATE)
    result, state = retry_with_backoff(func, config)

    assert result == "success"
    assert call_count == 3
    assert state.attempt == 2  # 0-based, 第3次尝试成功
    assert state.last_error is not None


def test_retry_with_backoff_max_attempts_exceeded():
    """测试达到最大重试次数后失败。"""
    call_count = 0

    def func():
        """每次调用都模拟可重试网络失败。"""
        nonlocal call_count
        call_count += 1
        raise ExternalWorkflowError("Network timeout")

    config = RetryConfig(max_attempts=3, strategy=RetryStrategy.IMMEDIATE)

    with pytest.raises(RetryExhaustedError) as exc_info:
        retry_with_backoff(func, config)

    assert call_count == 3
    assert exc_info.value.state.attempt == 3
    assert isinstance(exc_info.value.original_error, ExternalWorkflowError)


def test_retry_guard_can_stop_before_a_second_remote_attempt() -> None:
    """任务停止检查必须在下一次远程请求之前生效。"""
    call_count = 0
    guard_count = 0

    def func() -> str:
        """记录远程调用并始终模拟网络超时。"""
        nonlocal call_count
        call_count += 1
        raise ExternalWorkflowError("Network timeout")

    def before_attempt() -> None:
        """在第二轮尝试前模拟任务已停止。"""
        nonlocal guard_count
        guard_count += 1
        if guard_count > 1:
            raise RuntimeError("任务已停止")

    with pytest.raises(RuntimeError, match="任务已停止"):
        retry_with_backoff(
            func,
            RetryConfig(strategy=RetryStrategy.IMMEDIATE),
            before_attempt=before_attempt,
        )

    assert call_count == 1


def test_retry_with_backoff_non_retryable_error():
    """测试不可重试错误立即失败。"""
    call_count = 0

    def func():
        """每次调用都模拟确定性输入错误。"""
        nonlocal call_count
        call_count += 1
        raise ValueError("Invalid input")

    config = RetryConfig(max_attempts=3, strategy=RetryStrategy.IMMEDIATE)

    with pytest.raises(ValueError, match="Invalid input"):
        retry_with_backoff(func, config)

    assert call_count == 1  # 不重试


def test_retry_with_backoff_resume_from_state():
    """测试从现有状态恢复重试。"""
    call_count = 0

    def func():
        """模拟恢复后先失败一次再成功。"""
        nonlocal call_count
        call_count += 1
        if call_count < 2:
            raise ExternalWorkflowError("Network timeout")
        return "success"

    # 模拟已经尝试过1次的状态（attempt=1意味着已经执行了2次：首次+1次重试）
    existing_state = RetryState(attempt=1, last_error="Previous error")

    config = RetryConfig(max_attempts=3, strategy=RetryStrategy.IMMEDIATE)
    result, state = retry_with_backoff(func, config, existing_state)

    assert result == "success"
    assert call_count == 2  # 从attempt=1继续，会执行attempt=1和attempt=2两次
    assert state.attempt == 2  # 最终停在attempt=2


def test_retry_with_backoff_reports_persisted_exhaustion_without_new_call() -> None:
    """重启后读取到三次已耗尽状态时，不得再次访问远端或抛出运行时错误。"""
    call_count = 0

    def func() -> str:
        """记录不应在预算耗尽后发生的额外调用。"""
        nonlocal call_count
        call_count += 1
        return "unexpected"

    state = RetryState(attempt=3, last_error="Connection timeout")

    with pytest.raises(RetryExhaustedError, match="3/3") as exc_info:
        retry_with_backoff(
            func,
            RetryConfig(strategy=RetryStrategy.IMMEDIATE),
            state,
        )

    assert call_count == 0
    assert "Connection timeout" in str(exc_info.value.original_error)


def test_retry_state_tracking():
    """测试重试状态跟踪。"""
    call_count = 0

    def func():
        """模拟两次网络失败后成功并记录状态。"""
        nonlocal call_count
        call_count += 1
        if call_count < 3:
            raise ExternalWorkflowError(f"Network error {call_count}")
        return "success"

    config = RetryConfig(max_attempts=3, strategy=RetryStrategy.IMMEDIATE)
    result, state = retry_with_backoff(func, config)

    assert result == "success"
    assert state.attempt == 2  # 成功时的attempt（0-based）
    assert "Network error 2" in state.last_error
    assert state.last_attempt_at is not None


def test_exponential_backoff_delays():
    """测试指数退避实际延迟（不真正sleep，只验证逻辑）。"""
    attempts = []

    def func():
        """模拟指数退避期间两次网络失败后成功。"""
        attempts.append(len(attempts))
        if len(attempts) < 3:
            raise ExternalWorkflowError("Network timeout")
        return "success"

    config = RetryConfig(
        max_attempts=3,
        strategy=RetryStrategy.EXPONENTIAL_BACKOFF,
        initial_delay=0.001,  # 使用很小的延迟以加快测试
        backoff_multiplier=2.0,
    )

    result, state = retry_with_backoff(func, config)

    assert result == "success"
    assert len(attempts) == 3
