"""验证百炼 Responses API 后台任务提交和单次状态查询适配器。"""

import json

import httpx
import pytest

from auto_listing.adapters.bailian_client import BailianAsyncClient
from auto_listing.domain.ai_workflows import RemoteRunStatus
from auto_listing.domain.errors import ExternalWorkflowError


def test_submit_sends_background_request_and_returns_task_id() -> None:
    """提交必须使用 background 模式并返回远程任务 ID。"""
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        """捕获请求并返回排队响应。"""
        captured["path"] = request.url.path
        captured["authorization"] = request.headers.get("Authorization")
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json={"id": "resp-123", "status": "queued"})

    with httpx.Client(transport=httpx.MockTransport(handler)) as http_client:
        result = BailianAsyncClient("key-123", "app-456", http_client).submit(
            "生成标题",
            {"product_info": "保温杯"},
        )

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
    """百炼生命周期状态必须映射为统一状态。"""

    def handler(request: httpx.Request) -> httpx.Response:
        """返回指定远程状态。"""
        assert request.url.path.endswith("/responses/resp-123")
        return httpx.Response(
            200,
            json={"id": "resp-123", "status": remote_status, "output": []},
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as http_client:
        result = BailianAsyncClient("key", "app", http_client).retrieve("resp-123")

    assert result.status is expected


def test_retrieve_keeps_requested_task_id_when_response_id_changes() -> None:
    """完成响应 ID 变化时保留查询任务 ID，并保存原始结果 ID。"""

    def handler(request: httpx.Request) -> httpx.Response:
        """模拟百炼以任务 ID 查询、以不同结果 ID 返回完成响应。"""
        assert request.url.path.endswith("/responses/task-123")
        return httpx.Response(
            200,
            json={
                "id": "result-456",
                "status": "completed",
                "output": [],
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as http_client:
        result = BailianAsyncClient("key", "app", http_client).retrieve("task-123")

    assert result.remote_id == "task-123"
    assert result.raw_response["id"] == "result-456"
    assert result.status is RemoteRunStatus.COMPLETED


def test_retrieve_extracts_error_and_never_leaks_api_key() -> None:
    """失败消息可以展示，但异常不得泄露 API Key。"""
    response = {
        "id": "resp-123",
        "status": "failed",
        "error": {"message": "节点执行失败"},
    }
    with httpx.Client(
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json=response))
    ) as http_client:
        result = BailianAsyncClient("secret-key", "app", http_client).retrieve("resp-123")
    assert result.error_message == "节点执行失败"

    with httpx.Client(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(401, json={"message": "未授权"})
        )
    ) as http_client:
        with pytest.raises(ExternalWorkflowError) as captured:
            BailianAsyncClient("secret-key", "app", http_client).submit("生成标题", {})
    assert "secret-key" not in str(captured.value)


def test_rejects_missing_id_and_unknown_status() -> None:
    """缺少任务 ID 或出现未知状态必须显式失败。"""
    responses = iter(
        [
            httpx.Response(200, json={"status": "queued"}),
            httpx.Response(200, json={"id": "resp-123", "status": "mystery"}),
        ]
    )
    with httpx.Client(
        transport=httpx.MockTransport(lambda request: next(responses))
    ) as http_client:
        client = BailianAsyncClient("key", "app", http_client)
        with pytest.raises(ExternalWorkflowError, match="任务 ID"):
            client.submit("生成标题", {})
        with pytest.raises(ExternalWorkflowError, match="未知状态"):
            client.retrieve("resp-123")
