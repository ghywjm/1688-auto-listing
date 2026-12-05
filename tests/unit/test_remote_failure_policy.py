"""验证远程失败只在可恢复场景消耗重试次数。"""

import auto_listing.domain.ai_workflows as ai_workflows


def _failed(message: str, raw_response: dict[str, object] | None = None):
    """构造失败的远程执行结果。"""
    return ai_workflows.RemoteRunResult(
        remote_id="remote-1",
        status=ai_workflows.RemoteRunStatus.FAILED,
        raw_response=raw_response or {},
        error_message=message,
    )


def test_disabled_api_key_is_not_retryable() -> None:
    """远程图片服务 节点的已禁用 API Key 必须人工修复配置。"""
    result = _failed(
        "401 Unauthorized",
        {"code": "API_KEY_DISABLED", "message": "API key is disabled"},
    )

    assert ai_workflows.is_retryable_remote_failure(result) is False


def test_wrapped_unauthorized_error_is_not_retryable() -> None:
    """外层502包裹的1688内层401不得被误判为短暂故障。"""
    result = _failed(
        "502 Bad Gateway: upstream returned 401 Unauthorized",
        {"detail": {"status": 401, "message": "Unauthorized"}},
    )

    assert ai_workflows.is_retryable_remote_failure(result) is False


def test_malformed_json_is_not_retryable() -> None:
    """工作流固定输出不合法 JSON 时自动重试不能修复。"""
    result = _failed("JSON格式数据不合法: Invalid JSON")

    assert ai_workflows.is_retryable_remote_failure(result) is False


def test_cancelled_execution_is_not_automatically_recreated() -> None:
    """取消表示终止意图，不应自动创建新执行。"""
    result = ai_workflows.RemoteRunResult(
        remote_id="remote-1",
        status=ai_workflows.RemoteRunStatus.CANCELLED,
        raw_response={},
        error_message="cancelled",
    )

    assert ai_workflows.is_retryable_remote_failure(result) is False


def test_unknown_platform_failure_remains_retryable() -> None:
    """未识别的平台短暂调度失败仍可使用三次执行预算。"""
    result = _failed("模型调度暂时失败")

    assert ai_workflows.is_retryable_remote_failure(result) is True


def test_quota_failure_is_not_retryable() -> None:
    """明确的免费额度耗尽必须等待配置恢复，不能消耗远程重试次数。"""
    result = _failed(
        "AllocationQuota.FreeTierOnly",
        {"message": "free quota exhausted"},
    )

    assert ai_workflows.is_retryable_remote_failure(result) is False


def test_invalid_request_422_is_not_retryable() -> None:
    """远程接口明确拒绝请求参数时，重复提交相同参数不能恢复。"""
    result = _failed(
        'Status Code:422,Response:{"detail":"请求参数无效"}',
        {"detail": "请求参数无效"},
    )

    assert ai_workflows.is_retryable_remote_failure(result) is False
