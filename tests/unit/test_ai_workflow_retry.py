"""测试 AI 工作流的网络重试机制。"""

from pathlib import Path

import pytest

from auto_listing.domain.ai_workflows import RemoteRunResult, RemoteRunStatus, TitleWorkflowInput
from auto_listing.domain.errors import ExternalWorkflowError
from auto_listing.orchestration.ai_workflow import AiWorkflow
from auto_listing.services.retry_service import RetryConfig, RetryStrategy
from auto_listing.storage.artifact_store import ArtifactStore
from auto_listing.storage.sqlite_task_repository import SQLiteTaskRepository


class RetryableBailianClient:
    """模拟百炼客户端，支持模拟重试场景。"""

    def __init__(self, retrieve_results: list[RemoteRunResult | Exception]) -> None:
        self.retrieve_results = retrieve_results
        self.retrieve_call_count = 0
        self.submit_result = RemoteRunResult(
            remote_id="REMOTE-123",
            status=RemoteRunStatus.RUNNING,
            raw_response={},
        )

    def submit(self, prompt: str, biz_params: dict) -> RemoteRunResult:
        return self.submit_result

    def retrieve(self, task_id: str) -> RemoteRunResult:
        self.retrieve_call_count += 1
        result = self.retrieve_results[self.retrieve_call_count - 1]
        if isinstance(result, Exception):
            raise result
        return result


def _create_workflow(
    tmp_path: Path,
    bailian_client: RetryableBailianClient,
    retry_config: RetryConfig | None = None,
) -> AiWorkflow:
    """创建带有重试配置的 AI 工作流。"""
    db_path = tmp_path / "tasks.db"
    task_repo = SQLiteTaskRepository(str(db_path))
    task_repo.create("JOB-1")  # 使用仓库的 create 方法

    artifact_store = ArtifactStore(tmp_path / "artifacts")

    return AiWorkflow(
        task_repository=task_repo,
        artifact_store=artifact_store,
        bailian_client=bailian_client,
        retry_config=retry_config,
    )


def test_refresh_title_retries_on_network_error(tmp_path: Path) -> None:
    """标题工作流遇到网络错误时应自动重试。"""
    # 模拟：第1次网络超时，第2次成功
    bailian = RetryableBailianClient([
        ExternalWorkflowError("Connection timeout"),
        RemoteRunResult(
            remote_id="REMOTE-123",
            status=RemoteRunStatus.COMPLETED,
            raw_response={
                "id": "REMOTE-123",
                "status": "completed",
                "output": [{"content": [{"type": "output_text", "text": '{"titles": ["标题1", "标题2"]}'}]}],
            },
        ),
    ])

    # 使用立即重试策略加快测试
    retry_config = RetryConfig(
        max_attempts=3,
        strategy=RetryStrategy.IMMEDIATE,
    )

    workflow = _create_workflow(tmp_path, bailian, retry_config)

    # 先提交任务（保存 submission）
    workflow.submit_title(
        "JOB-1",
        TitleWorkflowInput(
            image_url=["http://example.com/image.jpg"],
            product_info="测试商品",
        ),
    )

    # 刷新状态，应该成功（经过1次重试）
    result = workflow.refresh_title("JOB-1")

    assert result.status == RemoteRunStatus.COMPLETED
    assert bailian.retrieve_call_count == 2  # 第1次失败，第2次成功

    # 验证重试状态已清除
    artifact_store = workflow.artifact_store
    assert not artifact_store.exists("JOB-1", "title/retry_state.json")


def test_refresh_title_saves_retry_state_on_exhaustion(tmp_path: Path) -> None:
    """标题工作流重试耗尽时应保存重试状态。"""
    # 模拟：连续3次都失败
    bailian = RetryableBailianClient([
        ExternalWorkflowError("Connection timeout"),
        ExternalWorkflowError("Connection timeout"),
        ExternalWorkflowError("Connection timeout"),
    ])

    retry_config = RetryConfig(
        max_attempts=3,
        strategy=RetryStrategy.IMMEDIATE,
    )

    workflow = _create_workflow(tmp_path, bailian, retry_config)

    # 先提交
    workflow.submit_title(
        "JOB-1",
        TitleWorkflowInput(
            image_url=["http://example.com/image.jpg"],
            product_info="测试商品",
        ),
    )

    # 刷新状态，应该抛出异常
    with pytest.raises(ExternalWorkflowError, match="Connection timeout"):
        workflow.refresh_title("JOB-1")

    assert bailian.retrieve_call_count == 3  # 尝试了3次

    # 验证重试状态已保存
    artifact_store = workflow.artifact_store
    assert artifact_store.exists("JOB-1", "title/retry_state.json")

    retry_state = artifact_store.read_json("JOB-1", "title/retry_state.json")
    assert retry_state["attempt"] == 3
    assert "timeout" in retry_state["last_error"].lower()


def test_refresh_title_retries_up_to_max_attempts(tmp_path: Path) -> None:
    """标题工作流应该自动重试直到达到最大尝试次数。"""
    # 模拟：前4次失败，第5次成功
    bailian = RetryableBailianClient([
        ExternalWorkflowError("Connection timeout"),
        ExternalWorkflowError("Connection timeout"),
        ExternalWorkflowError("Connection timeout"),
        ExternalWorkflowError("Connection timeout"),
        RemoteRunResult(
            remote_id="REMOTE-123",
            status=RemoteRunStatus.COMPLETED,
            raw_response={
                "id": "REMOTE-123",
                "status": "completed",
                "output": [{"content": [{"type": "output_text", "text": '{"titles": ["标题1"]}'}]}],
            },
        ),
    ])

    retry_config = RetryConfig(
        max_attempts=5,  # 允许5次尝试
        strategy=RetryStrategy.IMMEDIATE,
    )

    workflow = _create_workflow(tmp_path, bailian, retry_config)

    # 先提交
    workflow.submit_title(
        "JOB-1",
        TitleWorkflowInput(
            image_url=["http://example.com/image.jpg"],
            product_info="测试商品",
        ),
    )

    # 刷新状态：应该在第5次尝试成功
    result = workflow.refresh_title("JOB-1")

    assert result.status == RemoteRunStatus.COMPLETED
    assert bailian.retrieve_call_count == 5  # 总共5次尝试


def test_refresh_title_does_not_retry_on_invalid_error(tmp_path: Path) -> None:
    """标题工作流遇到不可重试错误时应立即失败。"""
    # 模拟：参数错误（不可重试）
    bailian = RetryableBailianClient([
        ExternalWorkflowError("Invalid parameter: remote_id"),
    ])

    retry_config = RetryConfig(
        max_attempts=3,
        strategy=RetryStrategy.IMMEDIATE,
    )

    workflow = _create_workflow(tmp_path, bailian, retry_config)

    # 先提交
    workflow.submit_title(
        "JOB-1",
        TitleWorkflowInput(
            image_url=["http://example.com/image.jpg"],
            product_info="测试商品",
        ),
    )

    # 刷新状态，应该立即失败
    with pytest.raises(ExternalWorkflowError, match="Invalid parameter"):
        workflow.refresh_title("JOB-1")

    # 只尝试了1次，没有重试
    assert bailian.retrieve_call_count == 1

    # 不应该保存重试状态
    artifact_store = workflow.artifact_store
    assert not artifact_store.exists("JOB-1", "title/retry_state.json")
