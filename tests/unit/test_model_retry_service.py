"""模块用途说明。"""
from __future__ import annotations

import httpx
import pytest
from openai import NotFoundError

from auto_listing.services.retry_service import (
    ModelFallbackExhaustedError,
    ModelRetryConfig,
    ModelRetryExhaustedError,
    invoke_model_with_fallback,
    is_model_failover_error,
    retry_model_call,
)


def test_model_retry_uses_exponential_backoff_and_same_request() -> None:
    """说明 test_model_retry_uses_exponential_backoff_and_same_request 的职责。"""
    attempts = 0
    request = {"messages": ["same payload"]}
    seen_requests: list[object] = []
    delays: list[float] = []

    def call() -> str:
        """说明 call 的职责。"""
        nonlocal attempts
        attempts += 1
        seen_requests.append(request)
        if attempts < 3:
            raise ValueError("structured output parse failed")
        return "ok"

    result = retry_model_call(
        call,
        config=ModelRetryConfig(
            max_attempts=3,
            initial_delay=0.5,
            max_delay=10,
            backoff_multiplier=2,
        ),
        sleep=delays.append,
    )

    assert result == "ok"
    assert attempts == 3
    assert seen_requests == [request, request, request]
    assert [item is request for item in seen_requests] == [True, True, True]
    assert delays == [0.5, 1.0]


def test_model_retry_does_not_retry_authentication_error() -> None:
    """说明 test_model_retry_does_not_retry_authentication_error 的职责。"""
    attempts = 0

    def call() -> None:
        """说明 call 的职责。"""
        nonlocal attempts
        attempts += 1
        raise RuntimeError("401 unauthorized")

    with pytest.raises(RuntimeError, match="401 unauthorized"):
        retry_model_call(call, sleep=lambda _: None)

    assert attempts == 1


def test_model_retry_reports_all_errors_after_exhaustion() -> None:
    """说明 test_model_retry_reports_all_errors_after_exhaustion 的职责。"""
    attempts = 0

    def call() -> None:
        """说明 call 的职责。"""
        nonlocal attempts
        attempts += 1
        raise ValueError(f"invalid structured response {attempts}")

    with pytest.raises(ModelRetryExhaustedError) as exc_info:
        retry_model_call(
            call,
            config=ModelRetryConfig(max_attempts=3, initial_delay=0),
            sleep=lambda _: None,
        )

    error = exc_info.value
    assert attempts == 3
    assert error.attempts == 3
    assert len(error.errors) == 3
    assert "invalid structured response 1" in str(error)
    assert "invalid structured response 3" in str(error)


def test_model_fallback_is_not_called_when_primary_succeeds() -> None:
    """说明 test_model_fallback_is_not_called_when_primary_succeeds 的职责。"""
    fallback_calls = 0

    def fallback() -> str:
        """说明 fallback 的职责。"""
        nonlocal fallback_calls
        fallback_calls += 1
        return "fallback"

    result = invoke_model_with_fallback(
        lambda: "primary",
        fallback,
        config=ModelRetryConfig(max_attempts=3, initial_delay=0),
        sleep=lambda _: None,
    )

    assert result == "primary"
    assert fallback_calls == 0


@pytest.mark.parametrize(
    "error",
    [
        TimeoutError("request timed out"),
        RuntimeError("HTTP 402 payment required"),
        RuntimeError("429 insufficient_quota"),
        RuntimeError("账户余额不足"),
    ],
)
def test_model_fallback_switches_immediately_for_timeout_or_quota(error: Exception) -> None:
    """说明 test_model_fallback_switches_immediately_for_timeout_or_quota 的职责。"""
    primary_calls = 0
    fallback_calls = 0

    def primary() -> str:
        """说明 primary 的职责。"""
        nonlocal primary_calls
        primary_calls += 1
        raise error

    def fallback() -> str:
        """说明 fallback 的职责。"""
        nonlocal fallback_calls
        fallback_calls += 1
        return "fallback-ok"

    result = invoke_model_with_fallback(
        primary,
        fallback,
        config=ModelRetryConfig(max_attempts=3, initial_delay=0),
        sleep=lambda _: None,
        operation="test_operation",
    )

    assert result == "fallback-ok"
    assert primary_calls == 1
    assert fallback_calls == 1
    assert is_model_failover_error(error)


def test_model_fallback_missing_keeps_original_primary_retry_behavior() -> None:
    """说明 test_model_fallback_missing_keeps_original_primary_retry_behavior 的职责。"""
    primary_calls = 0

    def primary() -> str:
        """说明 primary 的职责。"""
        nonlocal primary_calls
        primary_calls += 1
        raise TimeoutError("request timed out")

    with pytest.raises(ModelRetryExhaustedError):
        invoke_model_with_fallback(
            primary,
            None,
            config=ModelRetryConfig(max_attempts=3, initial_delay=0),
            sleep=lambda _: None,
        )

    assert primary_calls == 3


@pytest.mark.parametrize(
    "error",
    [
        RuntimeError("Error code: 404 - Model not exist. (model_not_found)"),
        RuntimeError("Error code: 404 - Model not exist."),
        NotFoundError(
            "Requested model is unavailable",
            response=httpx.Response(
                404, request=httpx.Request("POST", "https://primary.example/v1/chat/completions")
            ),
            body={"error": {"code": "model_not_found"}},
        ),
    ],
)
def test_missing_primary_model_switches_to_fallback(error: Exception) -> None:
    calls = []

    def primary() -> str:
        calls.append("primary")
        raise error

    def fallback() -> str:
        calls.append("fallback")
        return "fallback-ok"

    assert invoke_model_with_fallback(
        primary,
        fallback,
        config=ModelRetryConfig(max_attempts=3, initial_delay=0),
        sleep=lambda _: None,
    ) == "fallback-ok"
    assert calls == ["primary", "fallback"]


@pytest.mark.parametrize(
    "message",
    [
        "HTTP 404 route not found",
        "401 unauthorized",
        "403 permission denied",
        "422 invalid request payload",
    ],
)
def test_unrelated_client_errors_do_not_switch_models(message: str) -> None:
    calls = []

    def primary() -> str:
        calls.append("primary")
        raise RuntimeError(message)

    def fallback() -> str:
        calls.append("fallback")
        return "fallback"

    with pytest.raises(RuntimeError, match=message):
        invoke_model_with_fallback(primary, fallback, sleep=lambda _: None)

    assert calls == ["primary"]


def test_structured_output_error_retries_primary_without_switching_provider() -> None:
    """说明 test_structured_output_error_retries_primary_without_switching_provider 的职责。"""
    primary_calls = 0
    fallback_calls = 0

    def primary() -> str:
        """说明 primary 的职责。"""
        nonlocal primary_calls
        primary_calls += 1
        if primary_calls == 1:
            raise ValueError("structured output parse failed")
        return "primary-recovered"

    def fallback() -> str:
        """说明 fallback 的职责。"""
        nonlocal fallback_calls
        fallback_calls += 1
        return "fallback"

    result = invoke_model_with_fallback(
        primary,
        fallback,
        config=ModelRetryConfig(max_attempts=3, initial_delay=0),
        sleep=lambda _: None,
    )

    assert result == "primary-recovered"
    assert primary_calls == 2
    assert fallback_calls == 0


def test_model_fallback_retries_and_reports_both_provider_errors() -> None:
    """说明 test_model_fallback_retries_and_reports_both_provider_errors 的职责。"""
    fallback_calls = 0

    def fallback() -> str:
        """说明 fallback 的职责。"""
        nonlocal fallback_calls
        fallback_calls += 1
        raise TimeoutError(f"fallback timeout {fallback_calls}")

    with pytest.raises(ModelFallbackExhaustedError) as exc_info:
        invoke_model_with_fallback(
            lambda: (_ for _ in ()).throw(RuntimeError("quota exceeded")),
            fallback,
            config=ModelRetryConfig(max_attempts=3, initial_delay=0),
            sleep=lambda _: None,
            operation="title_generator",
        )

    error = exc_info.value
    assert fallback_calls == 3
    assert "quota exceeded" in str(error)
    assert "fallback timeout 3" in str(error)
