"""验证百炼 Responses API 后台任务提交和单次状态查询适配器。"""

import json

import httpx
import pytest

from auto_listing.adapters.bailian_client import BailianAsyncClient
from auto_listing.domain.ai_workflows import RemoteRunStatus
from auto_listing.domain.errors import ExternalWorkflowError


def test_submit_sends_background_request_and_returns_task_id() -> None:
    """验证提交请求遵循官方路径并通过 biz_params 传递自定义变量。"""
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        """捕获请求并返回百炼排队响应。"""
        captured["path"] = request.url.path
        captured["authorization"] = request.headers.get("Authorization")
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json={"id": "resp-123", "status": "queued"})

    transport = httpx.MockTransport(handler)
    with httpx.Client(transport=transport) as http_client:
        client = BailianAsyncClient("key-123", "app-456", http_client)
        result = client.submit("生成标题", {"product_info": "保温杯"})

    assert captured == {
        "path": "/api/v2/apps/agent/app-456/compatible-mode/v1/responses",
        "authorization": "Bearer key-123",
        "body": {
            "input": "生成标题",
            "background": True,
            "biz_params": {"product_info": "保温杯"},
        },
    }
    assert result.remote_id == "resp-123"
    assert result.status is RemoteRunStatus.QUEUED


@pytest.mark.parametrize(
    ("remote_status", "expected"),
    [
        ("queued", RemoteRunStatus.QUEUED),
        ("in_progress", RemoteRunStatus.RUNNING),
        ("running", RemoteRunStatus.RUNNING),
        ("completed", RemoteRunStatus.COMPLETED),
        ("failed", RemoteRunStatus.FAILED),
        ("cancelled", RemoteRunStatus.CANCELLED),
    ],
)
def test_retrieve_normalizes_remote_status(
    remote_status: str,
    expected: RemoteRunStatus,
) -> None:
    """验证百炼生命周期状态统一映射为项目内部状态。"""

    def handler(request: httpx.Request) -> httpx.Response:
        """返回指定状态的查询响应。"""
        assert request.url.path.endswith("/responses/resp-123")
        return httpx.Response(
            200,
            json={"id": "resp-123", "status": remote_status, "output": []},
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as http_client:
        result = BailianAsyncClient("key", "app", http_client).retrieve("resp-123")

    assert result.status is expected


def test_retrieve_extracts_failed_error_message() -> None:
    """验证失败响应中的错误信息进入标准结果供任务状态记录。"""
    response = {
        "id": "resp-123",
        "status": "failed",
        "error": {"code": "workflow_error", "message": "节点执行失败"},
    }
    with httpx.Client(
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json=response))
    ) as http_client:
        result = BailianAsyncClient("key", "app", http_client).retrieve("resp-123")

    assert result.error_message == "节点执行失败"
    assert result.raw_response == response


def test_submit_rejects_response_without_id() -> None:
    """验证远程提交未返回任务 ID 时不能伪造本地可恢复任务。"""
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, json={"status": "queued"})
        )
    ) as http_client:
        client = BailianAsyncClient("key", "app", http_client)
        with pytest.raises(ExternalWorkflowError, match="任务 ID"):
            client.submit("生成标题", {})


def test_retrieve_rejects_unknown_status() -> None:
    """验证未知生命周期状态不会被错误当成仍在运行。"""
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                json={"id": "resp-123", "status": "mystery"},
            )
        )
    ) as http_client:
        client = BailianAsyncClient("key", "app", http_client)
        with pytest.raises(ExternalWorkflowError, match="未知状态"):
            client.retrieve("resp-123")


def test_submit_converts_http_error_without_leaking_key() -> None:
    """验证 HTTP 错误转换为领域异常且消息不包含 API Key。"""
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(401, json={"message": "未授权"})
        )
    ) as http_client:
        client = BailianAsyncClient("secret-key", "app", http_client)
        with pytest.raises(ExternalWorkflowError) as captured:
            client.submit("生成标题", {})

    assert "secret-key" not in str(captured.value)
