"""验证百炼属性异步任务的提交、刷新、幂等和恢复边界。"""

from __future__ import annotations

from pathlib import Path
from typing import Callable

import pytest

import auto_listing.domain.errors as domain_errors
from auto_listing.domain.ai_workflows import RemoteRunResult, RemoteRunStatus
from auto_listing.domain.attribute_workflows import AttributeWorkflowTaskInputV2
from auto_listing.domain.directory_workflows import (
    DirectoryInputFile,
    DirectoryInputManifest,
)
from auto_listing.domain.errors import (
    ExternalWorkflowError,
    TaskExecutionStoppedError,
    TaskNotFoundError,
    WorkflowExecutionLimitError,
    WorkflowInputError,
    WorkflowOutputError,
)
from auto_listing.domain.task import TaskState
from auto_listing.orchestration.attribute_ai_workflow import AttributeAiWorkflow
from auto_listing.services.task_cleanup_service import TaskCleanupService
from auto_listing.services.task_stop_service import TaskStopService
from auto_listing.storage.artifact_store import ArtifactStore
from auto_listing.storage.sqlite_task_repository import SQLiteTaskRepository

FIXTURE = Path(__file__).parents[1] / "fixtures/attribute_workflow_output_v2.json"


class FakeAttributeGateway:
    """记录提交和查询，并允许测试控制返回结果。"""

    def __init__(self) -> None:
        """初始化固定排队提交和运行中查询。"""
        self.submit_calls: list[tuple[str, dict[str, object]]] = []
        self.retrieve_calls: list[str] = []
        self.on_retrieve: Callable[[], None] | None = None
        self.submission = RemoteRunResult(
            remote_id="resp-attr-1",
            status=RemoteRunStatus.QUEUED,
            raw_response={"id": "resp-attr-1", "status": "queued"},
        )
        self.refreshed = RemoteRunResult(
            remote_id="resp-attr-1",
            status=RemoteRunStatus.RUNNING,
            raw_response={"id": "resp-attr-1", "status": "running"},
        )

    def submit(self, prompt: str, biz_params: dict[str, object]) -> RemoteRunResult:
        """记录提交并返回固定结果。"""
        self.submit_calls.append((prompt, biz_params))
        return self.submission

    def retrieve(self, task_id: str) -> RemoteRunResult:
        """记录查询并返回测试指定结果。"""
        self.retrieve_calls.append(task_id)
        if self.on_retrieve is not None:
            self.on_retrieve()
        return self.refreshed

    def resume_human(self, task_id: str) -> RemoteRunResult:
        self.resume_calls = getattr(self, "resume_calls", []) + [task_id]
        return RemoteRunResult(remote_id=task_id, status=RemoteRunStatus.RUNNING,
            raw_response={"peer_task_id": "browser-task-1"})


def _input(product_code: str = "ADXPC") -> AttributeWorkflowTaskInputV2:
    """构造最小属性工作流输入。"""
    return AttributeWorkflowTaskInputV2(
        job_id="TASK-1",
        product_code=product_code,
        product_name="按动橡皮擦",
        input_ref="TEST-001-images",
        facts={"platform": "1688"},
    )


def _service(
    tmp_path: Path,
    gateway: FakeAttributeGateway,
) -> tuple[AttributeAiWorkflow, ArtifactStore]:
    """创建真实任务仓储和产物存储的属性编排器。"""
    repository = SQLiteTaskRepository(tmp_path / ".state/tasks.sqlite3")
    repository.create("TASK-1")
    artifacts = ArtifactStore(tmp_path)
    return (
        AttributeAiWorkflow(
            repository,
            artifacts,
            gateway,
            prompt="生成商品属性",
        ),
        artifacts,
    )


def test_submit_persists_intent_remote_id_and_versioned_input(tmp_path: Path) -> None:
    """远程提交前后必须留下可恢复意图、输入和任务 ID。"""
    gateway = FakeAttributeGateway()
    service, artifacts = _service(tmp_path, gateway)

    result = service.submit("TASK-1", _input())

    assert result.remote_id == "resp-attr-1"
    assert artifacts.exists("TASK-1", "attributes/submission_intent.json")
    assert artifacts.exists("TASK-1", "attributes/submission.json")
    assert artifacts.read_json("TASK-1", "attributes/input.v2.json")["contract_version"] == "2.0"
    prompt, biz_params = gateway.submit_calls[0]
    assert prompt == "生成商品属性"
    assert biz_params["product_code"] == "ADXPC"
    assert biz_params["job_id"] == "TASK-1"


def test_refresh_attribute_without_submission_reports_pending_state(tmp_path: Path) -> None:
    """属性远程 ID 尚未落盘时应保持等待语义。"""
    gateway = FakeAttributeGateway()
    service, _ = _service(tmp_path, gateway)
    not_submitted_error = getattr(domain_errors, "WorkflowNotSubmittedError")

    with pytest.raises(not_submitted_error, match="属性工作流任务尚未提交"):
        service.refresh("TASK-1")


def test_human_wait_is_persisted_and_resumed_with_matching_peer_id(tmp_path: Path) -> None:
    gateway = FakeAttributeGateway()
    service, artifacts = _service(tmp_path, gateway)
    service.submit("TASK-1", _input())
    gateway.refreshed = RemoteRunResult(remote_id="resp-attr-1",
        status=RemoteRunStatus.WAITING_USER,
        raw_response={"peer_task_id": "browser-task-1", "interaction_type": "HUMAN_ACTION",
            "message": "请完成浏览器验证"})

    assert service.refresh("TASK-1").status is RemoteRunStatus.WAITING_USER
    assert service.pending_human_interaction("TASK-1") == {
        "peer_task_id": "browser-task-1", "message": "请完成浏览器验证"}
    with pytest.raises(WorkflowInputError, match="任务 ID"):
        service.resume_human("TASK-1", "another-task")
    assert getattr(gateway, "resume_calls", []) == []
    resumed = service.resume_human("TASK-1", "browser-task-1")
    assert resumed.status is RemoteRunStatus.RUNNING
    assert gateway.resume_calls == ["resp-attr-1"]
    assert artifacts.read_json("TASK-1", "attributes/status.json")["status"] == "RUNNING"


def test_refresh_attribute_does_not_recreate_deleted_task_artifacts(tmp_path: Path) -> None:
    """远程属性状态返回前删除任务后，迟到结果必须被本地丢弃。"""
    gateway = FakeAttributeGateway()
    service, artifacts = _service(tmp_path, gateway)
    service.submit("TASK-1", _input())

    def delete_during_retrieve() -> None:
        """模拟属性远程查询期间用户删除任务。"""
        task = service.task_repository.load("TASK-1")
        TaskCleanupService(service.task_repository, artifacts).delete_manual(
            "TASK-1",
            expected_revision=task.revision,
        )

    gateway.on_retrieve = delete_during_retrieve

    with pytest.raises(TaskNotFoundError):
        service.refresh("TASK-1")

    assert (artifacts.root / "TASK-1").exists() is False


def test_refresh_attribute_discards_late_result_after_task_is_stopped(tmp_path: Path) -> None:
    """属性查询期间停止后，迟到结果不得改写任务产物。"""
    gateway = FakeAttributeGateway()
    service, artifacts = _service(tmp_path, gateway)
    service.submit("TASK-1", _input())
    created = service.task_repository.load("TASK-1")
    running = service.task_repository.save(
        created.model_copy(update={"state": TaskState.CONTEXT_READY}),
        expected_revision=created.revision,
    )
    gateway.on_retrieve = lambda: TaskStopService(service.task_repository).stop(
        "TASK-1",
        expected_revision=running.revision,
    )

    with pytest.raises(TaskExecutionStoppedError):
        service.refresh("TASK-1")

    assert artifacts.exists("TASK-1", "attributes/status.json") is True
    assert artifacts.read_json("TASK-1", "attributes/status.json")["status"] == "QUEUED"


def test_submit_prepared_uses_remote_mapping_without_persisting_base64(
    tmp_path: Path,
) -> None:
    """目录属性提交只保存图片证据，不得把 Base64 写入任务产物。"""
    gateway = FakeAttributeGateway()
    service, artifacts = _service(tmp_path, gateway)
    data_url = "data:image/png;base64,AAAA"
    manifest = DirectoryInputManifest(
        input_ref="TEST-001-images",
        files=[
            DirectoryInputFile(
                relative_path="main/main.png",
                size_bytes=4,
                media_type="image/png",
                sha256="a" * 64,
            )
        ],
    )

    service.submit_prepared(
        "TASK-1",
        _input(),
        {
            "image": [{"name": "image-1.jpg", "url": data_url}],
            "lieu": "橡皮擦",
            "product_name": "按动橡皮擦",
        },
        manifest,
    )

    _, biz_params = gateway.submit_calls[0]
    assert biz_params["image"] == [{"name": "image-1.jpg", "url": data_url}]
    saved_input = artifacts.read_json("TASK-1", "attributes/input.v2.json")
    assert data_url not in str(saved_input)
    assert artifacts.read_json(
        "TASK-1",
        "attributes/input_manifest.json",
    ) == manifest.model_dump(mode="json")


def test_submit_reuses_remote_id_and_rejects_changed_input(tmp_path: Path) -> None:
    """相同输入复用远程任务，不同输入不得覆盖锁定事实。"""
    gateway = FakeAttributeGateway()
    service, _ = _service(tmp_path, gateway)
    first = service.submit("TASK-1", _input())

    second = service.submit("TASK-1", _input())

    assert second == first
    assert len(gateway.submit_calls) == 1
    with pytest.raises(WorkflowInputError, match="锁定"):
        service.submit("TASK-1", _input("OTHER"))


def test_submit_rejects_unknown_result_when_only_intent_exists(tmp_path: Path) -> None:
    """只有提交意图时不能自动创建第二个远程任务。"""
    gateway = FakeAttributeGateway()
    service, artifacts = _service(tmp_path, gateway)
    artifacts.write_json(
        "TASK-1",
        "attributes/input.v2.json",
        _input().model_dump(mode="json"),
    )
    artifacts.write_json(
        "TASK-1",
        "attributes/submission_intent.json",
        {"status": "SUBMISSION_STARTED"},
    )

    with pytest.raises(ExternalWorkflowError, match="结果不确定"):
        service.submit("TASK-1", _input())

    assert gateway.submit_calls == []


def test_repeated_attribute_refresh_does_not_consume_execution_budget(
    tmp_path: Path,
) -> None:
    """重复查询同一个属性失败执行不能被误算成新的远程执行。"""
    gateway = FakeAttributeGateway()
    service, artifacts = _service(tmp_path, gateway)
    service.submit("TASK-1", _input())
    gateway.refreshed = RemoteRunResult(
        remote_id="resp-attr-1",
        status=RemoteRunStatus.FAILED,
        raw_response={"id": "resp-attr-1", "status": "failed"},
        error_message="属性节点失败",
    )
    service.refresh("TASK-1")
    service.refresh("TASK-1")
    service.refresh("TASK-1")

    assert len(gateway.submit_calls) == 1
    ledger = artifacts.read_json(
        "TASK-1",
        "attributes/execution_attempts.v1.json",
    )
    assert len(ledger["attempts"]) == 1


def test_refresh_attribute_preserves_retryable_failure_without_resubmitting(
    tmp_path: Path,
) -> None:
    """属性刷新只同步远程失败，不得用审计快照直接创建下一次执行。"""
    gateway = FakeAttributeGateway()
    service, artifacts = _service(tmp_path, gateway)
    service.submit("TASK-1", _input())
    gateway.refreshed = RemoteRunResult(
        remote_id="resp-attr-1",
        status=RemoteRunStatus.FAILED,
        raw_response={"id": "resp-attr-1", "status": "failed"},
        error_message="自动化服务暂时不可达",
    )

    result = service.refresh("TASK-1")

    assert result.status is RemoteRunStatus.FAILED
    assert len(gateway.submit_calls) == 1
    assert artifacts.read_json(
        "TASK-1", "attributes/submission.json"
    )["remote_id"] == "resp-attr-1"
    ledger = artifacts.read_json(
        "TASK-1", "attributes/execution_attempts.v1.json"
    )
    assert len(ledger["attempts"]) == 1
    assert ledger["attempts"][0]["status"] == "FAILED"


def test_retry_prepared_attributes_uses_directory_remote_mapping(
    tmp_path: Path,
) -> None:
    """属性重提必须使用目录层重建的开始节点参数，而不是 input.v2 快照。"""
    gateway = FakeAttributeGateway()
    service, artifacts = _service(tmp_path, gateway)
    manifest = DirectoryInputManifest(
        input_ref="TEST-001-images",
        files=[
            DirectoryInputFile(
                relative_path="main/main.png",
                size_bytes=4,
                media_type="image/png",
                sha256="a" * 64,
            )
        ],
    )
    remote_mapping = {
        "image": [{"name": "image-1.jpg", "url": "data:image/png;base64,AAAA"}],
        "lieu": "橡皮擦",
        "product_name": "按动橡皮擦",
    }
    service.submit_prepared("TASK-1", _input(), remote_mapping, manifest)
    failed = RemoteRunResult(
        remote_id="resp-attr-1",
        status=RemoteRunStatus.FAILED,
        raw_response={"status": "failed"},
        error_message="自动化服务暂时不可达",
    )
    gateway.refreshed = failed
    service.refresh("TASK-1")
    gateway.submission = RemoteRunResult(
        remote_id="resp-attr-2",
        status=RemoteRunStatus.QUEUED,
        raw_response={"status": "queued"},
    )

    result = service.retry_prepared(
        "TASK-1",
        failed,
        _input(),
        remote_mapping,
        manifest,
    )

    assert result.remote_id == "resp-attr-2"
    assert gateway.submit_calls[-1][1] == remote_mapping
    ledger = artifacts.read_json(
        "TASK-1", "attributes/execution_attempts.v1.json"
    )
    assert len(ledger["attempts"]) == 2
    assert ledger["attempts"][1]["retry_of_remote_id"] == "resp-attr-1"
    assert artifacts.exists("TASK-1", "attributes/history/attempt-01.json")


def test_retry_prepared_attributes_rejects_changed_manifest_before_budget(
    tmp_path: Path,
) -> None:
    """主图发生变化时必须在预留第二次远程执行以前停止。"""
    gateway = FakeAttributeGateway()
    service, artifacts = _service(tmp_path, gateway)
    original = DirectoryInputManifest(
        input_ref="TEST-001-images",
        files=[
            DirectoryInputFile(
                relative_path="main/main.png",
                size_bytes=4,
                media_type="image/png",
                sha256="a" * 64,
            )
        ],
    )
    service.submit_prepared(
        "TASK-1",
        _input(),
        {"image": [], "lieu": "橡皮擦", "product_name": "按动橡皮擦"},
        original,
    )
    failed = RemoteRunResult(
        remote_id="resp-attr-1",
        status=RemoteRunStatus.FAILED,
        raw_response={"status": "failed"},
        error_message="自动化服务暂时不可达",
    )
    gateway.refreshed = failed
    service.refresh("TASK-1")
    changed = original.model_copy(
        update={
            "files": [
                original.files[0].model_copy(update={"sha256": "b" * 64})
            ]
        }
    )

    with pytest.raises(WorkflowInputError, match="图片清单"):
        service.retry_prepared(
            "TASK-1",
            failed,
            _input(),
            {"image": [], "lieu": "橡皮擦", "product_name": "按动橡皮擦"},
            changed,
        )

    assert len(gateway.submit_calls) == 1
    ledger = artifacts.read_json(
        "TASK-1", "attributes/execution_attempts.v1.json"
    )
    assert len(ledger["attempts"]) == 1


def test_attribute_retry_is_strictly_limited_to_three_remote_executions(
    tmp_path: Path,
) -> None:
    """属性安全重提累计只能创建三次真实远程执行。"""
    gateway = FakeAttributeGateway()
    service, artifacts = _service(tmp_path, gateway)
    manifest = DirectoryInputManifest(
        input_ref="TEST-001-images",
        files=[
            DirectoryInputFile(
                relative_path="main/main.png",
                size_bytes=4,
                media_type="image/png",
                sha256="a" * 64,
            )
        ],
    )
    mapping = {
        "image": [{"name": "image-1.jpg", "url": "data:image/png;base64,AAAA"}],
        "lieu": "橡皮擦",
        "product_name": "按动橡皮擦",
    }
    service.submit_prepared("TASK-1", _input(), mapping, manifest)

    for number in (1, 2):
        failed = RemoteRunResult(
            remote_id=f"resp-attr-{number}",
            status=RemoteRunStatus.FAILED,
            raw_response={"status": "failed"},
            error_message="自动化服务暂时不可达",
        )
        gateway.refreshed = failed
        service.refresh("TASK-1")
        gateway.submission = RemoteRunResult(
            remote_id=f"resp-attr-{number + 1}",
            status=RemoteRunStatus.QUEUED,
            raw_response={"status": "queued"},
        )
        service.retry_prepared(
            "TASK-1", failed, _input(), mapping, manifest
        )

    third_failed = RemoteRunResult(
        remote_id="resp-attr-3",
        status=RemoteRunStatus.FAILED,
        raw_response={"status": "failed"},
        error_message="自动化服务暂时不可达",
    )
    gateway.refreshed = third_failed
    service.refresh("TASK-1")

    with pytest.raises(WorkflowExecutionLimitError, match="3/3"):
        service.retry_prepared(
            "TASK-1", third_failed, _input(), mapping, manifest
        )

    assert len(gateway.submit_calls) == 3
    ledger = artifacts.read_json(
        "TASK-1", "attributes/execution_attempts.v1.json"
    )
    assert len(ledger["attempts"]) == 3


def test_unauthorized_attribute_failure_does_not_create_another_execution(
    tmp_path: Path,
) -> None:
    """1688 授权失效属于确定性失败，不得自动重提。"""
    gateway = FakeAttributeGateway()
    service, artifacts = _service(tmp_path, gateway)
    service.submit("TASK-1", _input())
    gateway.refreshed = RemoteRunResult(
        remote_id="resp-attr-1",
        status=RemoteRunStatus.FAILED,
        raw_response={"status": 502, "detail": "401 Unauthorized"},
        error_message="1688 category search failed: 401 Unauthorized",
    )

    result = service.refresh("TASK-1")

    assert result.status is RemoteRunStatus.FAILED
    assert len(gateway.submit_calls) == 1
    assert artifacts.read_json("TASK-1", "attributes/status.json")["status"] == "FAILED"


def test_refresh_completed_result_saves_raw_and_normalized_output(tmp_path: Path) -> None:
    """完成响应必须先留存原始证据，再保存严格 V2 结果。"""
    gateway = FakeAttributeGateway()
    service, artifacts = _service(tmp_path, gateway)
    service.submit("TASK-1", _input())
    output_text = FIXTURE.read_text(encoding="utf-8")
    gateway.refreshed = RemoteRunResult(
        remote_id="resp-attr-1",
        status=RemoteRunStatus.COMPLETED,
        raw_response={
            "id": "resp-attr-1",
            "status": "completed",
            "output": [
                {
                    "type": "message",
                    "content": [{"type": "output_text", "text": output_text}],
                }
            ],
        },
    )

    result = service.refresh("TASK-1")

    assert result.status is RemoteRunStatus.COMPLETED
    assert artifacts.exists("TASK-1", "attributes/raw_response.json")
    assert artifacts.exists("TASK-1", "attributes/normalized.v2.json")
    assert service.has_result("TASK-1") is True
    assert service.load_result("TASK-1").category_id == 1033061


def test_completed_transport_with_business_failure_is_saved_as_failed(
    tmp_path: Path,
) -> None:
    """百炼请求完成但业务失败时，账本和接口都不得显示 COMPLETED。"""
    gateway = FakeAttributeGateway()
    service, artifacts = _service(tmp_path, gateway)
    service.submit("TASK-1", _input())
    gateway.refreshed = RemoteRunResult(
        remote_id="resp-attr-1",
        status=RemoteRunStatus.COMPLETED,
        raw_response={
            "output": [
                {
                    "type": "message",
                    "content": [
                        {
                            "type": "output_text",
                            "text": (
                                '{"success":false,"retryable":false,"result":{},'
                                '"error_code":"DATA_CLEAN_FAILED",'
                                '"message":"同行采集结果中没有找到 products 数组"}'
                            ),
                        }
                    ],
                }
            ]
        },
    )

    result = service.refresh("TASK-1")

    assert result.status is RemoteRunStatus.FAILED
    assert result.retryable is False
    assert result.error_message == "DATA_CLEAN_FAILED: 同行采集结果中没有找到 products 数组"
    assert artifacts.exists("TASK-1", "attributes/normalized.v2.json") is False
    assert artifacts.read_json("TASK-1", "attributes/status.json")["status"] == "FAILED"
    ledger = artifacts.read_json("TASK-1", "attributes/execution_attempts.v1.json")
    assert ledger["attempts"][0]["status"] == "FAILED"


def test_refresh_reuses_completed_normalized_result_without_remote_query(
    tmp_path: Path,
) -> None:
    """完成并规范化后重复查询不得再次访问百炼。"""
    gateway = FakeAttributeGateway()
    service, _ = _service(tmp_path, gateway)
    service.submit("TASK-1", _input())
    gateway.refreshed = RemoteRunResult(
        remote_id="resp-attr-1",
        status=RemoteRunStatus.COMPLETED,
        raw_response={
            "id": "resp-attr-1",
            "status": "completed",
            "output": [
                {
                    "type": "message",
                    "content": [
                        {
                            "type": "output_text",
                            "text": FIXTURE.read_text(encoding="utf-8"),
                        }
                    ],
                }
            ],
        },
    )
    first = service.refresh("TASK-1")

    second = service.refresh("TASK-1")

    assert second == first
    assert gateway.retrieve_calls == ["resp-attr-1"]


def test_refresh_rejects_remote_id_mismatch(tmp_path: Path) -> None:
    """查询结果必须属于最初保存的远程任务。"""
    gateway = FakeAttributeGateway()
    service, _ = _service(tmp_path, gateway)
    service.submit("TASK-1", _input())
    gateway.refreshed = RemoteRunResult(
        remote_id="different",
        status=RemoteRunStatus.RUNNING,
        raw_response={"id": "different", "status": "running"},
    )

    with pytest.raises(WorkflowOutputError, match="任务 ID"):
        service.refresh("TASK-1")


def test_refresh_requires_submission(tmp_path: Path) -> None:
    """未提交的任务不能直接查询。"""
    service, _ = _service(tmp_path, FakeAttributeGateway())

    with pytest.raises(WorkflowOutputError, match="尚未提交"):
        service.refresh("TASK-1")
