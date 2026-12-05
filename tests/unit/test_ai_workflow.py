"""验证百炼标题与 Coze 图片分支的幂等提交、查询和断点恢复。"""

import json
from pathlib import Path
from typing import Callable

import pytest

import auto_listing.domain.errors as domain_errors
from auto_listing.domain.ai_workflows import (
    ImageWorkflowInput,
    RemoteRunResult,
    RemoteRunStatus,
    TitleWorkflowInput,
)
from auto_listing.domain.task import TaskState
from auto_listing.domain.directory_workflows import (
    DirectoryInputFile,
    DirectoryInputManifest,
    DirectoryImageWorkflowInput,
    DirectoryTitleWorkflowInput,
)
from auto_listing.domain.errors import (
    ExternalWorkflowError,
    TaskExecutionStoppedError,
    TaskNotFoundError,
    WorkflowExecutionLimitError,
    WorkflowInputError,
)
from auto_listing.orchestration.ai_workflow import AiWorkflow
from auto_listing.services.task_cleanup_service import TaskCleanupService
from auto_listing.storage.artifact_store import ArtifactStore
from auto_listing.storage.sqlite_task_repository import SQLiteTaskRepository
from auto_listing.services.task_stop_service import TaskStopService


class FakeBailianClient:
    """记录百炼调用并返回可切换结果。"""

    def __init__(self) -> None:
        """初始化调用记录和排队结果。"""
        self.submit_calls: list[tuple[str, dict[str, object]]] = []
        self.retrieve_calls: list[str] = []
        self.on_retrieve: Callable[[], None] | None = None
        self.result = RemoteRunResult(
            remote_id="resp-1",
            status=RemoteRunStatus.QUEUED,
            raw_response={"id": "resp-1", "status": "queued"},
        )

    def submit(self, prompt: str, biz_params: dict[str, object]) -> RemoteRunResult:
        """记录提交并返回当前结果。"""
        self.submit_calls.append((prompt, biz_params))
        return self.result

    def retrieve(self, task_id: str) -> RemoteRunResult:
        """记录查询并返回当前结果。"""
        self.retrieve_calls.append(task_id)
        if self.on_retrieve is not None:
            self.on_retrieve()
        return self.result


class FakeCozeClient:
    """记录 Coze 上传、提交和查询调用。"""

    def __init__(self) -> None:
        """初始化调用记录和排队结果。"""
        self.upload_calls: list[dict[str, object]] = []
        self.submit_calls: list[tuple[str, dict[str, object]]] = []
        self.retrieve_calls: list[tuple[str, str]] = []
        self.result = RemoteRunResult(
            remote_id="exec-1",
            status=RemoteRunStatus.QUEUED,
            raw_response={"execute_id": "exec-1"},
        )

    def upload_parameters(self, parameters: dict[str, object]) -> dict[str, object]:
        """记录上传前参数并返回模拟 file_id。"""
        self.upload_calls.append(parameters)
        return {**parameters, "main_image": [{"file_id": "file-1"}]}

    def submit(
        self,
        workflow_id: str,
        parameters: dict[str, object],
    ) -> RemoteRunResult:
        """记录工作流提交并返回当前结果。"""
        self.submit_calls.append((workflow_id, parameters))
        return self.result

    def retrieve(self, workflow_id: str, execute_id: str) -> RemoteRunResult:
        """记录历史查询并返回当前结果。"""
        self.retrieve_calls.append((workflow_id, execute_id))
        return self.result


def _title_input(name: str = "保温杯") -> TitleWorkflowInput:
    """创建最小合法标题输入。"""
    return TitleWorkflowInput(
        image_url=["https://example.com/main.jpg"],
        product_info=name,
        task_type="generate",
    )


def _image_input() -> ImageWorkflowInput:
    """创建最小合法图片输入。"""
    return ImageWorkflowInput(
        main_image=["input/main.jpg"],
        moban="input/template.jpg",
    )


def _input_manifest(input_ref: str = "product") -> DirectoryInputManifest:
    """创建不含绝对路径和图片正文的稳定输入清单。"""
    return DirectoryInputManifest(
        input_ref=input_ref,
        files=[
            DirectoryInputFile(
                relative_path="main/main.png",
                size_bytes=79,
                media_type="image/png",
                sha256="a" * 64,
            )
        ],
    )


def _workflow(
    tmp_path: Path,
) -> tuple[AiWorkflow, FakeBailianClient, FakeCozeClient]:
    """创建真实仓储和两个假平台客户端的编排器。"""
    repository = SQLiteTaskRepository(tmp_path / "tasks.sqlite3")
    repository.create("JOB-1")
    bailian = FakeBailianClient()
    coze = FakeCozeClient()
    workflow = AiWorkflow(
        repository,
        ArtifactStore(tmp_path / "artifacts"),
        bailian_client=bailian,
        coze_client=coze,
        bailian_prompt="根据输入参数生成标题",
        coze_workflow_id="workflow-1",
    )
    return workflow, bailian, coze


def test_submit_title_is_idempotent_and_locks_input(tmp_path: Path) -> None:
    """重复标题提交必须复用远程 ID 并锁定输入。"""
    workflow, bailian, _ = _workflow(tmp_path)

    first = workflow.submit_title("JOB-1", _title_input())
    second = workflow.submit_title("JOB-1", _title_input())

    assert first.remote_id == second.remote_id == "resp-1"
    assert len(bailian.submit_calls) == 1
    assert workflow.artifact_store.exists("JOB-1", "title/submission_intent.json")
    assert workflow.artifact_store.exists("JOB-1", "title/submission.json")

    with pytest.raises(WorkflowInputError, match="输入.*不一致"):
        workflow.submit_title("JOB-1", _title_input("另一个商品"))


def test_refresh_title_does_not_recreate_deleted_task_artifacts(tmp_path: Path) -> None:
    """远程查询期间删除任务后，迟到状态不得重新创建任务目录。"""
    workflow, bailian, _ = _workflow(tmp_path)
    workflow.submit_title("JOB-1", _title_input())

    def delete_during_retrieve() -> None:
        """模拟远程查询期间用户删除任务。"""
        task = workflow.task_repository.load("JOB-1")
        TaskCleanupService(
            workflow.task_repository,
            workflow.artifact_store,
        ).delete_manual("JOB-1", expected_revision=task.revision)

    bailian.on_retrieve = delete_during_retrieve

    with pytest.raises(TaskNotFoundError):
        workflow.refresh_title("JOB-1")

    assert (workflow.artifact_store.root / "JOB-1").exists() is False


def test_refresh_title_discards_late_result_after_task_is_stopped(tmp_path: Path) -> None:
    """远程查询期间停止任务后，迟到状态不得写入本地。"""
    workflow, bailian, _ = _workflow(tmp_path)
    workflow.submit_title("JOB-1", _title_input())
    created = workflow.task_repository.load("JOB-1")
    running = workflow.task_repository.save(
        created.model_copy(update={"state": TaskState.CONTEXT_READY}),
        expected_revision=created.revision,
    )

    bailian.on_retrieve = lambda: TaskStopService(workflow.task_repository).stop(
        "JOB-1",
        expected_revision=running.revision,
    )

    with pytest.raises(TaskExecutionStoppedError):
        workflow.refresh_title("JOB-1")

    assert workflow.artifact_store.read_json("JOB-1", "title/status.json")["status"] == "QUEUED"


def test_stopping_task_prevents_transport_retry_from_calling_remote_again(tmp_path: Path) -> None:
    """第一次网络失败后若任务已停止，不得发出第二次远程请求。"""
    workflow, bailian, _ = _workflow(tmp_path)
    workflow.submit_title("JOB-1", _title_input())
    created = workflow.task_repository.load("JOB-1")
    running = workflow.task_repository.save(
        created.model_copy(update={"state": TaskState.CONTEXT_READY}),
        expected_revision=created.revision,
    )
    calls = 0

    def failing_retrieve(task_id: str) -> RemoteRunResult:
        """首次查询时停止任务并模拟网络失败。"""
        nonlocal calls
        calls += 1
        if calls == 1:
            TaskStopService(workflow.task_repository).stop(
                "JOB-1",
                expected_revision=running.revision,
            )
        raise ExternalWorkflowError("Network timeout")

    bailian.retrieve = failing_retrieve  # type: ignore[method-assign]

    with pytest.raises(TaskExecutionStoppedError):
        workflow.refresh_title("JOB-1")

    assert calls == 1

def test_refresh_title_without_submission_reports_pending_state(tmp_path: Path) -> None:
    """远程 ID 尚未落盘时应返回可等待异常，不能当成输出失败。"""
    workflow, _, _ = _workflow(tmp_path)
    not_submitted_error = getattr(domain_errors, "WorkflowNotSubmittedError")

    with pytest.raises(not_submitted_error, match="百炼标题任务尚未提交"):
        workflow.refresh_title("JOB-1")


def test_deferred_title_retry_reuses_submission_before_reading_source(
    tmp_path: Path,
) -> None:
    """成功提交后即使源目录已清理，重试也必须直接复用远程任务。"""
    workflow, bailian, _ = _workflow(tmp_path)
    snapshot = DirectoryTitleWorkflowInput(
        input_ref="product",
        product_info="保温杯",
        task_type="generate",
    )
    prepare_calls = 0

    def prepare() -> tuple[TitleWorkflowInput, DirectoryInputManifest]:
        """模拟首次仍可读取的目录输入。"""
        nonlocal prepare_calls
        prepare_calls += 1
        return _title_input(), _input_manifest()

    first = workflow.submit_title_deferred("JOB-1", snapshot, prepare)

    def missing_source() -> tuple[TitleWorkflowInput, DirectoryInputManifest]:
        """模拟本轮结束后已经释放的源目录。"""
        raise AssertionError("幂等重试不应再次读取目录")

    second = workflow.submit_title_deferred("JOB-1", snapshot, missing_source)

    assert first.remote_id == second.remote_id == "resp-1"
    assert prepare_calls == 1
    assert len(bailian.submit_calls) == 1
    assert workflow.artifact_store.read_json(
        "JOB-1",
        "title/input_manifest.json",
    ) == _input_manifest().model_dump(mode="json")


def test_failed_deferred_title_prepare_does_not_lock_task_input(
    tmp_path: Path,
) -> None:
    """首次目录校验失败不得阻止同一任务改用合法目录重试。"""
    workflow, bailian, _ = _workflow(tmp_path)
    invalid_snapshot = DirectoryTitleWorkflowInput(
        input_ref="",
        product_info="保温杯",
        task_type="generate",
    )

    def invalid_prepare() -> tuple[TitleWorkflowInput, DirectoryInputManifest]:
        """模拟目录解析或图片校验失败。"""
        raise WorkflowInputError("输入目录引用无效")

    with pytest.raises(WorkflowInputError, match="输入目录引用"):
        workflow.submit_title_deferred(
            "JOB-1",
            invalid_snapshot,
            invalid_prepare,
        )

    assert not workflow.artifact_store.exists("JOB-1", "title/input.json")

    valid_snapshot = invalid_snapshot.model_copy(update={"input_ref": "product"})
    result = workflow.submit_title_deferred(
        "JOB-1",
        valid_snapshot,
        lambda: (_title_input(), _input_manifest()),
    )

    assert result.remote_id == "resp-1"
    assert len(bailian.submit_calls) == 1


def test_submit_title_persists_explicit_snapshot_instead_of_remote_data(
    tmp_path: Path,
) -> None:
    """目录提交只保存目录请求，不能把 Base64 远程输入写入产物。"""
    workflow, _, _ = _workflow(tmp_path)
    remote_value = _title_input().model_copy(update={"image_url": ["data:image/png;base64,AAAA"]})
    snapshot = DirectoryTitleWorkflowInput(
        input_ref="TEST-001-images",
        product_info="保温杯",
        task_type="generate",
    )

    workflow.submit_title(
        "JOB-1",
        remote_value,
        input_snapshot=snapshot,
    )

    saved = workflow.artifact_store.read_json("JOB-1", "title/input.json")
    assert saved == snapshot.model_dump(mode="json", by_alias=True)
    assert "base64" not in json.dumps(saved)


def test_submit_title_redacts_data_urls_from_all_persisted_evidence(
    tmp_path: Path,
) -> None:
    """兼容接口的输入及平台回显也不得把 Base64 图片写入磁盘。"""
    workflow, bailian, _ = _workflow(tmp_path)
    data_url = "data:image/png;base64,QUFBQQ=="
    bailian.result = RemoteRunResult(
        remote_id="resp-1",
        status=RemoteRunStatus.QUEUED,
        raw_response={
            "id": "resp-1",
            "status": "queued",
            "echo": {"image_url": [data_url]},
        },
    )
    value = _title_input().model_copy(update={"image_url": [data_url]})

    workflow.submit_title("JOB-1", value)

    for relative_path in ("title/input.json", "title/submission.json"):
        saved = json.dumps(
            workflow.artifact_store.read_json("JOB-1", relative_path),
        )
        assert "data:image" not in saved
        assert "base64" not in saved
        assert "sha256=" in saved


def test_submission_intent_without_result_blocks_unsafe_resubmit(
    tmp_path: Path,
) -> None:
    """未知提交结果必须阻止自动重发。"""
    workflow, bailian, _ = _workflow(tmp_path)
    workflow.artifact_store.write_json(
        "JOB-1",
        "title/submission_intent.json",
        {"status": "SUBMISSION_STARTED"},
    )

    with pytest.raises(ExternalWorkflowError, match="结果不确定"):
        workflow.submit_title("JOB-1", _title_input())

    assert bailian.submit_calls == []


def test_refresh_title_persists_normalized_result_and_resumes(tmp_path: Path) -> None:
    """完成标题应规范化保存并支持进程重启恢复。"""
    workflow, bailian, coze = _workflow(tmp_path)
    workflow.submit_title("JOB-1", _title_input())
    bailian.result = RemoteRunResult(
        remote_id="resp-1",
        status=RemoteRunStatus.COMPLETED,
        raw_response={
            "id": "resp-1",
            "status": "completed",
            "output": [{"content": [{"type": "output_text", "text": '{"titles":["标题甲"]}'}]}],
        },
    )

    result = workflow.refresh_title("JOB-1")

    assert result.status is RemoteRunStatus.COMPLETED
    normalized = workflow.artifact_store.read_json(
        "JOB-1",
        "title/normalized.json",
    )
    assert normalized["candidates"] == ["标题甲"]

    resumed = AiWorkflow(
        workflow.task_repository,
        workflow.artifact_store,
        bailian_client=bailian,
        coze_client=coze,
        coze_workflow_id="workflow-1",
    )
    resumed.refresh_title("JOB-1")
    assert bailian.retrieve_calls == ["resp-1"]


def test_refresh_title_keeps_empty_completed_result_for_manual_completion(tmp_path: Path) -> None:
    """远程标题完成但无可用内容时应留下空规范化结果而非丢失其它结果。"""
    workflow, bailian, _ = _workflow(tmp_path)
    workflow.submit_title("JOB-1", _title_input())
    bailian.result = RemoteRunResult(
        remote_id="resp-1",
        status=RemoteRunStatus.COMPLETED,
        raw_response={"id": "resp-1", "status": "completed", "output": []},
    )

    result = workflow.refresh_title("JOB-1")

    assert result.status is RemoteRunStatus.COMPLETED
    assert workflow.artifact_store.read_json("JOB-1", "title/normalized.json")["candidates"] == []


def test_refresh_title_redacts_data_urls_from_remote_evidence(tmp_path: Path) -> None:
    """刷新响应与状态快照中的平台回显不得持久化 Base64 图片。"""
    workflow, bailian, _ = _workflow(tmp_path)
    workflow.submit_title("JOB-1", _title_input())
    data_url = "data:image/jpeg;base64,QUFBQQ=="
    bailian.result = RemoteRunResult(
        remote_id="resp-1",
        status=RemoteRunStatus.COMPLETED,
        raw_response={
            "id": "resp-1",
            "status": "completed",
            "echo": data_url,
            "output": [
                {
                    "content": [
                        {
                            "type": "output_text",
                            "text": '{"titles":["标题甲"]}',
                        }
                    ]
                }
            ],
        },
    )

    workflow.refresh_title("JOB-1")

    for relative_path in ("title/raw_response.json", "title/status.json"):
        saved = json.dumps(
            workflow.artifact_store.read_json("JOB-1", relative_path),
        )
        assert "data:image" not in saved
        assert "base64" not in saved
        assert "sha256=" in saved


def test_submit_and_refresh_images_persists_groups(tmp_path: Path) -> None:
    """Coze 提交必须幂等且完成结果保存三类分组。"""
    workflow, _, coze = _workflow(tmp_path)

    first = workflow.submit_images("JOB-1", _image_input())
    second = workflow.submit_images("JOB-1", _image_input())

    assert first.remote_id == second.remote_id == "exec-1"
    assert len(coze.upload_calls) == 1
    assert len(coze.submit_calls) == 1

    coze.result = RemoteRunResult(
        remote_id="exec-1",
        status=RemoteRunStatus.COMPLETED,
        raw_response={
            "execute_status": "Success",
            "output": {
                "image_urls": [
                    "https://example.com/detail.jpg",
                    "https://example.com/main.jpg",
                    "https://example.com/sku.jpg",
                ],
                "image_urls_id": ["1", "1", "1"],
            },
        },
    )

    workflow.refresh_images("JOB-1")

    groups = workflow.artifact_store.read_json("JOB-1", "images/groups.json")
    assert groups["main_images"] == ["https://example.com/main.jpg"]
    assert groups["detail_images"] == ["https://example.com/detail.jpg"]
    assert groups["sku_images"] == ["https://example.com/sku.jpg"]


def test_completed_image_run_without_groups_is_business_failure(tmp_path: Path) -> None:
    """Coze 远端完成但输出为空时，必须落为可审计的业务失败。"""
    workflow, _, coze = _workflow(tmp_path)
    workflow.submit_images("JOB-1", _image_input())
    coze.result = RemoteRunResult(
        remote_id="exec-1",
        status=RemoteRunStatus.COMPLETED,
        raw_response={"execute_status": "Success", "output": {}},
    )

    result = workflow.refresh_images("JOB-1")

    assert result.status is RemoteRunStatus.FAILED
    assert result.retryable is True
    assert result.error_message == "image_urls 必须是字符串数组"
    assert not workflow.artifact_store.exists("JOB-1", "images/groups.json")
    saved = workflow.artifact_store.read_json("JOB-1", "images/status.json")
    assert saved["status"] == "FAILED"
    assert saved["retryable"] is True


def test_retry_images_creates_new_execution_from_locked_upload(tmp_path: Path) -> None:
    """图片业务失败重试只复用已上传参数，并创建下一次远端执行。"""
    workflow, _, coze = _workflow(tmp_path)
    workflow.submit_images("JOB-1", _image_input())
    coze.result = RemoteRunResult(
        remote_id="exec-1",
        status=RemoteRunStatus.COMPLETED,
        raw_response={"execute_status": "Success", "output": {}},
    )
    failed = workflow.refresh_images("JOB-1")

    coze.result = RemoteRunResult(
        remote_id="exec-2",
        status=RemoteRunStatus.QUEUED,
        raw_response={"execute_id": "exec-2", "status": "queued"},
    )
    retried = workflow.retry_images("JOB-1", failed)

    assert retried.remote_id == "exec-2"
    assert len(coze.upload_calls) == 1
    assert len(coze.submit_calls) == 2
    uploaded = workflow.artifact_store.read_json("JOB-1", "images/uploaded_parameters.json")
    assert coze.submit_calls[1][1] == uploaded
    assert workflow.artifact_store.exists("JOB-1", "images/history/attempt-01.json")
    ledger = workflow.artifact_store.read_json("JOB-1", "images/execution_attempts.v1.json")
    assert len(ledger["attempts"]) == 2
    assert ledger["attempts"][-1]["remote_id"] == "exec-2"


def test_deferred_image_retry_reuses_submission_before_reading_source(
    tmp_path: Path,
) -> None:
    """Coze 成功提交后重试不得因临时源图片已释放而失败。"""
    workflow, _, coze = _workflow(tmp_path)
    snapshot = DirectoryImageWorkflowInput(
        input_ref="product",
        Product_Name="保温杯",
        filename="cup-1",
    )
    prepare_calls = 0

    def prepare() -> tuple[ImageWorkflowInput, DirectoryInputManifest]:
        """模拟首次仍可读取的目录输入。"""
        nonlocal prepare_calls
        prepare_calls += 1
        return _image_input(), _input_manifest()

    first = workflow.submit_images_deferred("JOB-1", snapshot, prepare)

    def missing_source() -> tuple[ImageWorkflowInput, DirectoryInputManifest]:
        """模拟本轮结束后已经释放的源目录。"""
        raise AssertionError("幂等重试不应再次读取目录")

    second = workflow.submit_images_deferred("JOB-1", snapshot, missing_source)

    assert first.remote_id == second.remote_id == "exec-1"
    assert prepare_calls == 1
    assert len(coze.upload_calls) == 1
    assert len(coze.submit_calls) == 1


def test_deferred_image_resume_uses_uploaded_parameters_without_source(
    tmp_path: Path,
) -> None:
    """已完成 Coze 文件上传的中间态应跳过源目录并继续异步提交。"""
    workflow, _, coze = _workflow(tmp_path)
    snapshot = DirectoryImageWorkflowInput(
        input_ref="product",
        Product_Name="保温杯",
        filename="cup-1",
    )
    uploaded = {
        "main_image": [{"file_id": "main-1"}],
        "moban": {"file_id": "template-1"},
    }
    workflow.artifact_store.write_json(
        "JOB-1",
        "images/input.json",
        snapshot.model_dump(mode="json", by_alias=True),
    )
    workflow.artifact_store.write_json(
        "JOB-1",
        "images/input_manifest.json",
        _input_manifest().model_dump(mode="json"),
    )
    workflow.artifact_store.write_json(
        "JOB-1",
        "images/uploaded_parameters.json",
        uploaded,
    )

    def missing_source() -> tuple[ImageWorkflowInput, DirectoryInputManifest]:
        """模拟文件上传成功后源目录已被释放。"""
        raise AssertionError("恢复中间态不应读取源目录")

    result = workflow.submit_images_deferred("JOB-1", snapshot, missing_source)

    assert result.remote_id == "exec-1"
    assert coze.upload_calls == []
    assert coze.submit_calls == [("workflow-1", uploaded)]


def test_failed_deferred_image_prepare_does_not_lock_task_input(
    tmp_path: Path,
) -> None:
    """首次 Coze 目录校验失败后应允许合法目录重新提交。"""
    workflow, _, coze = _workflow(tmp_path)
    invalid_snapshot = DirectoryImageWorkflowInput(
        input_ref="missing",
        Product_Name="保温杯",
        filename="cup-1",
    )

    def invalid_prepare() -> tuple[ImageWorkflowInput, DirectoryInputManifest]:
        """模拟目录不存在。"""
        raise WorkflowInputError("工作流输入目录不存在")

    with pytest.raises(WorkflowInputError, match="不存在"):
        workflow.submit_images_deferred(
            "JOB-1",
            invalid_snapshot,
            invalid_prepare,
        )

    assert not workflow.artifact_store.exists("JOB-1", "images/input.json")

    valid_snapshot = invalid_snapshot.model_copy(update={"input_ref": "product"})
    result = workflow.submit_images_deferred(
        "JOB-1",
        valid_snapshot,
        lambda: (_image_input(), _input_manifest()),
    )

    assert result.remote_id == "exec-1"
    assert len(coze.upload_calls) == 1
    assert len(coze.submit_calls) == 1


def test_submit_images_persists_explicit_directory_snapshot(tmp_path: Path) -> None:
    """目录图片提交应保存稳定引用，而不是机器相关的绝对文件路径。"""
    workflow, _, _ = _workflow(tmp_path)
    snapshot = DirectoryImageWorkflowInput(
        input_ref="TEST-001-images",
        Product_Name="保温杯",
        filename="cup-1",
    )

    workflow.submit_images(
        "JOB-1",
        _image_input(),
        input_snapshot=snapshot,
    )

    saved = workflow.artifact_store.read_json("JOB-1", "images/input.json")
    assert saved == snapshot.model_dump(mode="json", by_alias=True)
    assert "input/main.jpg" not in json.dumps(saved)


def test_remote_failure_status_is_persisted_for_recovery(tmp_path: Path) -> None:
    """远程失败状态和错误消息必须持久化。"""
    workflow, bailian, _ = _workflow(tmp_path)
    workflow.submit_title("JOB-1", _title_input())
    bailian.result = RemoteRunResult(
        remote_id="resp-1",
        status=RemoteRunStatus.FAILED,
        raw_response={"id": "resp-1", "status": "failed"},
        error_message="标题节点失败",
    )

    workflow.refresh_title("JOB-1")

    status = workflow.artifact_store.read_json("JOB-1", "title/status.json")
    assert status["status"] == "FAILED"
    assert status["error_message"] == "标题节点失败"


def test_refresh_title_preserves_retryable_failure_without_resubmitting(
    tmp_path: Path,
) -> None:
    """刷新只同步失败事实，不能在缺少目录上下文时自行创建第二次执行。"""
    workflow, bailian, _ = _workflow(tmp_path)
    workflow.submit_title("JOB-1", _title_input())
    bailian.result = RemoteRunResult(
        remote_id="resp-1",
        status=RemoteRunStatus.FAILED,
        raw_response={"id": "resp-1", "status": "failed"},
        error_message="模型调度暂时失败",
    )

    result = workflow.refresh_title("JOB-1")

    assert result.status is RemoteRunStatus.FAILED
    assert len(bailian.submit_calls) == 1
    assert workflow.artifact_store.read_json(
        "JOB-1", "title/submission.json"
    )["remote_id"] == "resp-1"
    assert workflow.artifact_store.read_json(
        "JOB-1", "title/status.json"
    )["status"] == "FAILED"
    ledger = workflow.artifact_store.read_json(
        "JOB-1", "title/execution_attempts.v1.json"
    )
    assert len(ledger["attempts"]) == 1
    assert ledger["attempts"][0]["status"] == "FAILED"


def test_retry_title_deferred_prepare_failure_does_not_consume_budget(
    tmp_path: Path,
) -> None:
    """目录输入重建失败发生在远程边界以前，不得生成幽灵执行。"""
    workflow, bailian, _ = _workflow(tmp_path)
    snapshot = DirectoryTitleWorkflowInput(
        input_ref="product",
        product_info="保温杯",
    )
    workflow.submit_title_deferred(
        "JOB-1",
        snapshot,
        lambda: (_title_input(), _input_manifest()),
    )
    bailian.result = RemoteRunResult(
        remote_id="resp-1",
        status=RemoteRunStatus.FAILED,
        raw_response={"id": "resp-1", "status": "failed"},
        error_message="模型调度暂时失败",
    )
    failed = workflow.refresh_title("JOB-1")

    def fail_prepare() -> tuple[TitleWorkflowInput, DirectoryInputManifest]:
        """模拟重建目录输入时主图已经缺失。"""
        raise WorkflowInputError("主图已经缺失")

    with pytest.raises(WorkflowInputError, match="主图已经缺失"):
        workflow.retry_title_deferred("JOB-1", failed, snapshot, fail_prepare)

    assert len(bailian.submit_calls) == 1
    ledger = workflow.artifact_store.read_json(
        "JOB-1", "title/execution_attempts.v1.json"
    )
    assert len(ledger["attempts"]) == 1
    assert ledger["attempts"][0]["status"] == "FAILED"
    assert workflow.artifact_store.read_json(
        "JOB-1", "title/submission.json"
    )["remote_id"] == "resp-1"
    assert workflow.artifact_store.read_json(
        "JOB-1", "title/status.json"
    )["status"] == "FAILED"


def test_retry_title_deferred_rebuilds_input_before_second_submission(
    tmp_path: Path,
) -> None:
    """准备成功后才预留第二次预算，并保存新远程执行。"""
    workflow, bailian, _ = _workflow(tmp_path)
    snapshot = DirectoryTitleWorkflowInput(
        input_ref="product",
        product_info="保温杯",
    )
    workflow.submit_title_deferred(
        "JOB-1",
        snapshot,
        lambda: (_title_input(), _input_manifest()),
    )
    failed = RemoteRunResult(
        remote_id="resp-1",
        status=RemoteRunStatus.FAILED,
        raw_response={"id": "resp-1", "status": "failed"},
        error_message="模型调度暂时失败",
    )
    bailian.result = failed
    workflow.refresh_title("JOB-1")
    bailian.result = RemoteRunResult(
        remote_id="resp-2",
        status=RemoteRunStatus.QUEUED,
        raw_response={"id": "resp-2", "status": "queued"},
    )

    result = workflow.retry_title_deferred(
        "JOB-1",
        failed,
        snapshot,
        lambda: (_title_input("重新构建的保温杯"), _input_manifest()),
    )

    assert result.remote_id == "resp-2"
    assert len(bailian.submit_calls) == 2
    assert bailian.submit_calls[-1][1]["product_info"] == "重新构建的保温杯"
    ledger = workflow.artifact_store.read_json(
        "JOB-1", "title/execution_attempts.v1.json"
    )
    assert len(ledger["attempts"]) == 2
    assert ledger["attempts"][1]["retry_of_remote_id"] == "resp-1"
    assert ledger["attempts"][1]["remote_id"] == "resp-2"
    assert workflow.artifact_store.exists(
        "JOB-1", "title/history/attempt-01.json"
    )


def test_repeated_title_refresh_does_not_consume_execution_budget(tmp_path: Path) -> None:
    """重复查询同一个失败执行不能被误算成新的远程执行。"""
    workflow, bailian, _ = _workflow(tmp_path)
    workflow.submit_title("JOB-1", _title_input())
    bailian.result = RemoteRunResult(
        remote_id="resp-1",
        status=RemoteRunStatus.FAILED,
        raw_response={"id": "resp-1", "status": "failed"},
        error_message="标题节点失败",
    )

    workflow.refresh_title("JOB-1")
    workflow.refresh_title("JOB-1")
    workflow.refresh_title("JOB-1")

    assert len(bailian.submit_calls) == 1
    ledger = workflow.artifact_store.read_json(
        "JOB-1",
        "title/execution_attempts.v1.json",
    )
    assert len(ledger["attempts"]) == 1


def test_image_remote_execution_is_strictly_limited_to_three(tmp_path: Path) -> None:
    """图片分支连续远端失败时不得创建第四个执行。"""
    workflow, _, coze = _workflow(tmp_path)
    workflow.submit_images("JOB-1", _image_input())
    coze.result = RemoteRunResult(
        remote_id="exec-1",
        status=RemoteRunStatus.FAILED,
        raw_response={"execute_id": "exec-1", "status": "failed"},
        error_message="图片节点暂时调度失败",
    )

    workflow.refresh_images("JOB-1")
    workflow.refresh_images("JOB-1")
    with pytest.raises(WorkflowExecutionLimitError, match="3/3"):
        workflow.refresh_images("JOB-1")

    assert len(coze.submit_calls) == 3
    ledger = workflow.artifact_store.read_json(
        "JOB-1",
        "images/execution_attempts.v1.json",
    )
    assert len(ledger["attempts"]) == 3


def test_deterministic_title_failure_does_not_create_another_execution(tmp_path: Path) -> None:
    """标题工作流输出非法 JSON 时必须保留失败证据并停止重试。"""
    workflow, bailian, _ = _workflow(tmp_path)
    workflow.submit_title("JOB-1", _title_input())
    bailian.result = RemoteRunResult(
        remote_id="resp-1",
        status=RemoteRunStatus.FAILED,
        raw_response={"output": '{"core_keywords":'},
        error_message="JSON格式数据不合法",
    )

    result = workflow.refresh_title("JOB-1")

    assert result.status is RemoteRunStatus.FAILED
    assert len(bailian.submit_calls) == 1
    assert workflow.artifact_store.read_json("JOB-1", "title/status.json")["status"] == "FAILED"


def test_disabled_coze_api_key_does_not_create_another_execution(tmp_path: Path) -> None:
    """Coze 内部 API Key 被禁用时必须终止而非消耗余下次数。"""
    workflow, _, coze = _workflow(tmp_path)
    workflow.submit_images("JOB-1", _image_input())
    coze.result = RemoteRunResult(
        remote_id="exec-1",
        status=RemoteRunStatus.FAILED,
        raw_response={"code": "API_KEY_DISABLED", "message": "API key is disabled"},
        error_message="401 Unauthorized",
    )

    result = workflow.refresh_images("JOB-1")

    assert result.status is RemoteRunStatus.FAILED
    assert len(coze.submit_calls) == 1
    assert workflow.artifact_store.read_json("JOB-1", "images/status.json")["status"] == "FAILED"
