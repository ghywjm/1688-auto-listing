"""编排百炼属性工作流的异步提交、查询和结果恢复。"""

from __future__ import annotations

from auto_listing.application.ports import (
    ArtifactRepository,
    AttributeWorkflowAsyncGateway,
    TaskRepository,
)
from auto_listing.domain.ai_workflows import (
    RemoteRunResult,
    RemoteRunStatus,
    is_retryable_remote_failure,
)
from auto_listing.domain.attribute_workflows import (
    AttributeWorkflowOutputV2,
    AttributeWorkflowTaskInputV2,
)
from auto_listing.domain.directory_workflows import DirectoryInputManifest
from auto_listing.domain.errors import (
    ExternalWorkflowError,
    TaskExecutionStoppedError,
    WorkflowInputError,
    WorkflowNotSubmittedError,
    WorkflowOutputError,
)
from auto_listing.domain.task import TaskState
from auto_listing.services.attribute_workflow_output_service import (
    AttributeWorkflowBusinessFailure,
    parse_attribute_outcome,
)
from auto_listing.services.workflow_execution_budget import WorkflowExecutionBudget

INPUT_PATH = "attributes/input.v2.json"
INTENT_PATH = "attributes/submission_intent.json"
SUBMISSION_PATH = "attributes/submission.json"
STATUS_PATH = "attributes/status.json"
RAW_RESPONSE_PATH = "attributes/raw_response.json"
NORMALIZED_PATH = "attributes/normalized.v2.json"
PARSE_ERROR_PATH = "attributes/parse_error.json"
INPUT_MANIFEST_PATH = "attributes/input_manifest.json"


class AttributeAiWorkflow:
    """以任务级产物恢复百炼属性工作流的异步生命周期。"""

    def __init__(
        self,
        task_repository: TaskRepository,
        artifact_repository: ArtifactRepository,
        gateway: AttributeWorkflowAsyncGateway,
        *,
        prompt: str,
    ) -> None:
        """保存任务、产物、百炼端口和固定提示词。"""
        self.task_repository = task_repository
        self.artifact_repository = artifact_repository
        self.gateway = gateway
        self.prompt = prompt
        self.execution_budget = WorkflowExecutionBudget(artifact_repository)

    def submit(
        self,
        job_id: str,
        value: AttributeWorkflowTaskInputV2,
    ) -> RemoteRunResult:
        """幂等提交属性任务并在远程调用前保存保守意图。"""
        return self._submit(
            job_id,
            value,
            biz_params=value.model_dump(mode="json"),
            manifest=None,
        )

    def submit_prepared(
        self,
        job_id: str,
        value: AttributeWorkflowTaskInputV2,
        biz_params: dict[str, object],
        manifest: DirectoryInputManifest,
    ) -> RemoteRunResult:
        """提交已由受限目录适配器生成的真实百炼参数和图片证据。"""
        return self._submit(
            job_id,
            value,
            biz_params=biz_params,
            manifest=manifest,
        )

    def retry_prepared(
        self,
        job_id: str,
        failed: RemoteRunResult,
        value: AttributeWorkflowTaskInputV2,
        biz_params: dict[str, object],
        manifest: DirectoryInputManifest,
    ) -> RemoteRunResult:
        """在目录参数完整重建后，为指定失败属性执行安全创建一次重提。"""
        self._ensure_task_active(job_id)
        if value.job_id != job_id:
            raise WorkflowInputError("属性工作流输入 job_id 与路径任务标识不一致")
        if not is_retryable_remote_failure(failed):
            raise WorkflowOutputError("百炼属性执行不是可自动重试的失败状态")
        submission = self._load_optional_run(job_id, SUBMISSION_PATH)
        if submission is None or submission.remote_id != failed.remote_id:
            raise WorkflowOutputError("百炼属性活动远程 ID 与待重试执行不一致")

        # 输入、图片清单和远程开始节点参数必须在预算预留以前完成校验。
        self._save_or_verify_input(job_id, value)
        self._save_or_verify_manifest(job_id, manifest)
        self._validate_prepared_biz_params(biz_params)

        ledger = self.execution_budget.load(job_id, "attributes")
        if not ledger.attempts:
            raise WorkflowOutputError("attributes 工作流缺少待重试执行")
        previous = ledger.attempts[-1]
        self.artifact_repository.write_json(
            job_id,
            f"attributes/history/attempt-{previous.number:02d}.json",
            failed.model_dump(mode="json"),
        )
        self.artifact_repository.write_json(
            job_id,
            INTENT_PATH,
            {
                "status": "RETRY_PREPARED",
                "retry_of_remote_id": failed.remote_id,
                "next_attempt": previous.number + 1,
            },
        )
        attempt = self.execution_budget.reserve_retry(
            job_id,
            "attributes",
            failed.remote_id,
        )
        self.artifact_repository.write_json(
            job_id,
            INTENT_PATH,
            {
                "status": "SUBMISSION_STARTED",
                "retry_of_remote_id": failed.remote_id,
                "attempt": attempt.number,
            },
        )
        result = self.gateway.submit(self.prompt, biz_params)
        # 远程提交期间任务可能被人工删除；此时丢弃迟到结果。
        self._ensure_task_active(job_id)
        self.execution_budget.mark_result(job_id, "attributes", result)
        self.artifact_repository.write_json(
            job_id,
            SUBMISSION_PATH,
            result.model_dump(mode="json"),
        )
        self.artifact_repository.write_json(
            job_id,
            STATUS_PATH,
            result.model_dump(mode="json"),
        )
        self.artifact_repository.write_json(
            job_id,
            INTENT_PATH,
            {"status": "SUBMITTED", "remote_id": result.remote_id},
        )
        return result

    def load_input_snapshot(self, job_id: str) -> object:
        """读取属性分支已锁定的 V2 输入快照，供目录适配层恢复。"""
        self._ensure_task_active(job_id)
        return self.artifact_repository.read_json(job_id, INPUT_PATH)

    def _submit(
        self,
        job_id: str,
        value: AttributeWorkflowTaskInputV2,
        *,
        biz_params: dict[str, object],
        manifest: DirectoryInputManifest | None,
    ) -> RemoteRunResult:
        """共享直接提交与目录提交的幂等事务边界。"""
        self._ensure_task_active(job_id)
        if value.job_id != job_id:
            raise WorkflowInputError("属性工作流输入 job_id 与路径任务标识不一致")
        self._save_or_verify_input(job_id, value)
        if manifest is not None:
            self._save_or_verify_manifest(job_id, manifest)
        existing = self._load_optional_run(job_id, SUBMISSION_PATH)
        if existing is not None:
            return existing
        if self.artifact_repository.exists(job_id, INTENT_PATH):
            raise ExternalWorkflowError("属性工作流已有提交意图但结果不确定，禁止自动重复提交")
        self.artifact_repository.write_json(
            job_id,
            INTENT_PATH,
            {"status": "SUBMISSION_STARTED"},
        )
        self.execution_budget.reserve(job_id, "attributes")
        result = self.gateway.submit(
            self.prompt,
            biz_params,
        )
        # 远程提交期间任务可能被人工删除；此时丢弃迟到结果。
        self._ensure_task_active(job_id)
        self.execution_budget.mark_result(job_id, "attributes", result)
        self.artifact_repository.write_json(
            job_id,
            SUBMISSION_PATH,
            result.model_dump(mode="json"),
        )
        self.artifact_repository.write_json(
            job_id,
            STATUS_PATH,
            result.model_dump(mode="json"),
        )
        self.artifact_repository.write_json(
            job_id,
            INTENT_PATH,
            {
                "status": "SUBMITTED",
                "remote_id": result.remote_id,
            },
        )
        return result

    def refresh(self, job_id: str) -> RemoteRunResult:
        """查询一次远程状态，完成时保存并严格规范化结果。"""
        self._ensure_task_active(job_id)
        completed = self._load_completed_result(job_id)
        if completed is not None:
            print(f"[属性工作流] job_id={job_id} 已完成，跳过轮询")
            return completed
        submission = self._load_optional_run(job_id, SUBMISSION_PATH)
        if submission is None:
            raise WorkflowNotSubmittedError("属性工作流任务尚未提交")
        self._track_existing_submission(job_id, submission)

        print(f"[属性工作流] 轮询状态: job_id={job_id}, remote_id={submission.remote_id}")

        result = self.gateway.retrieve(submission.remote_id)

        # 远程查询期间任务可能被人工删除；迟到状态不得重建本地产物。
        self._ensure_task_active(job_id)

        print(f"[属性工作流] 当前状态: {result.status.value}, job_id={job_id}")

        if result.remote_id != submission.remote_id:
            raise WorkflowOutputError("属性工作流查询结果的远程任务 ID 不一致")
        self.artifact_repository.write_json(
            job_id,
            RAW_RESPONSE_PATH,
            result.raw_response,
        )

        if result.status is RemoteRunStatus.COMPLETED:
            try:
                print(f"[属性工作流] 解析输出结果: job_id={job_id}")
                outcome = parse_attribute_outcome(result.raw_response)
            except WorkflowOutputError as exc:
                print(f"[属性工作流] 解析失败: {exc}")
                failed = result.model_copy(
                    update={
                        "status": RemoteRunStatus.FAILED,
                        "error_message": str(exc),
                        "retryable": False,
                    }
                )
                self._persist_failure(job_id, failed)
                return failed
            if isinstance(outcome, AttributeWorkflowBusinessFailure):
                failed = result.model_copy(
                    update={
                        "status": RemoteRunStatus.FAILED,
                        "error_message": f"{outcome.error_code}: {outcome.message}",
                        "retryable": outcome.retryable,
                    }
                )
                self._persist_failure(job_id, failed)
                return failed
            self.execution_budget.mark_status(job_id, "attributes", result)
            self.artifact_repository.write_json(
                job_id,
                STATUS_PATH,
                result.model_dump(mode="json"),
            )
            self.artifact_repository.write_json(
                job_id,
                NORMALIZED_PATH,
                outcome.model_dump(mode="json", by_alias=True),
            )
            print(
                f"[属性工作流] 完成，生成 "
                f"{len(outcome.cat_prop) + len(outcome.sale_prop)} 个属性"
            )
            return result

        self.execution_budget.mark_status(job_id, "attributes", result)
        self.artifact_repository.write_json(
            job_id,
            STATUS_PATH,
            result.model_dump(mode="json"),
        )
        return result

    def resume_human(self, job_id: str, peer_task_id: str) -> RemoteRunResult:
        """在明确的人工操作后继续本地属性图的原外部任务。"""
        self._ensure_task_active(job_id)
        submission = self._load_optional_run(job_id, SUBMISSION_PATH)
        if submission is None:
            raise WorkflowNotSubmittedError("属性工作流任务尚未提交")
        status = self._load_optional_run(job_id, STATUS_PATH)
        if status is None or status.status is not RemoteRunStatus.WAITING_USER:
            raise WorkflowInputError("属性工作流尚未进入人工等待")
        if not peer_task_id or peer_task_id != status.raw_response.get("peer_task_id"):
            raise WorkflowInputError("同行任务 ID 与待恢复任务不一致")
        resume = getattr(self.gateway, "resume_human", None)
        if resume is None:
            raise WorkflowInputError("属性工作流不支持人工恢复")
        result = resume(submission.remote_id)
        self.artifact_repository.write_json(job_id, STATUS_PATH, result.model_dump(mode="json"))
        return result

    def pending_human_interaction(self, job_id: str) -> dict[str, str] | None:
        """从持久化属性状态读取当前待处理的浏览器任务。"""
        self._ensure_task_active(job_id)
        snapshot = self._load_optional_run(job_id, STATUS_PATH)
        if snapshot is None or snapshot.status is not RemoteRunStatus.WAITING_USER:
            return None
        peer_task_id = snapshot.raw_response.get("peer_task_id")
        if not isinstance(peer_task_id, str) or not peer_task_id:
            raise WorkflowOutputError("属性人工等待缺少同行任务 ID")
        return {"peer_task_id": peer_task_id,
                "message": str(snapshot.raw_response.get("message") or "同行任务等待人工操作")}

    def _persist_failure(self, job_id: str, result: RemoteRunResult) -> None:
        """把属性业务或契约失败保存为真实失败终态。"""
        self.execution_budget.mark_status(job_id, "attributes", result)
        self.artifact_repository.write_json(
            job_id,
            STATUS_PATH,
            result.model_dump(mode="json"),
        )
        self.artifact_repository.write_json(
            job_id,
            PARSE_ERROR_PATH,
            {"error": result.error_message or "属性工作流输出失败"},
        )

    def _ensure_task_active(self, job_id: str) -> None:
        """确认任务未被用户停止，避免迟到结果改写产物。"""
        task = self.task_repository.load(job_id)
        if task.state is TaskState.WORKFLOW_STOPPED:
            raise TaskExecutionStoppedError(f"任务 {job_id} 已被用户停止")

    def has_result(self, job_id: str) -> bool:
        """返回属性结果是否已经完成规范化。"""
        self.task_repository.load(job_id)
        return self.artifact_repository.exists(job_id, NORMALIZED_PATH)

    def load_result(self, job_id: str) -> AttributeWorkflowOutputV2:
        """读取并重新验证已保存的 V2 属性结果。"""
        self.task_repository.load(job_id)
        if not self.artifact_repository.exists(job_id, NORMALIZED_PATH):
            if self.artifact_repository.exists(job_id, PARSE_ERROR_PATH):
                error_data = self.artifact_repository.read_json(job_id, PARSE_ERROR_PATH)
                error_message = (
                    error_data.get("error", "未知错误")
                    if isinstance(error_data, dict)
                    else "未知错误"
                )
                raise WorkflowOutputError(f"属性工作流输出解析失败：{error_message}")
            raise WorkflowOutputError("属性工作流结果尚未完成")
        return AttributeWorkflowOutputV2.model_validate(
            self.artifact_repository.read_json(job_id, NORMALIZED_PATH)
        )

    def _save_or_verify_input(
        self,
        job_id: str,
        value: AttributeWorkflowTaskInputV2,
    ) -> None:
        """首次保存输入，恢复时拒绝替换任务事实。"""
        serialized = value.model_dump(mode="json")
        if not self.artifact_repository.exists(job_id, INPUT_PATH):
            self.artifact_repository.write_json(job_id, INPUT_PATH, serialized)
            return
        existing = AttributeWorkflowTaskInputV2.model_validate(
            self.artifact_repository.read_json(job_id, INPUT_PATH)
        )
        if existing != value:
            raise WorkflowInputError("属性工作流输入与任务已锁定快照不一致")

    def _track_existing_submission(
        self,
        job_id: str,
        submission: RemoteRunResult,
    ) -> None:
        """为升级前已经保存的属性提交补建第一次执行记录。"""
        ledger = self.execution_budget.load(job_id, "attributes")
        if ledger.attempts:
            return
        self.execution_budget.reserve(job_id, "attributes")
        self.execution_budget.mark_result(job_id, "attributes", submission)

    def _save_or_verify_manifest(
        self,
        job_id: str,
        manifest: DirectoryInputManifest,
    ) -> None:
        """锁定属性分支实际读取的共同主图内容证据。"""
        if not self.artifact_repository.exists(job_id, INPUT_MANIFEST_PATH):
            self.artifact_repository.write_json(
                job_id,
                INPUT_MANIFEST_PATH,
                manifest.model_dump(mode="json"),
            )
            return
        existing = DirectoryInputManifest.model_validate(
            self.artifact_repository.read_json(job_id, INPUT_MANIFEST_PATH)
        )
        if existing != manifest:
            raise WorkflowInputError("属性工作流输入图片清单与任务已锁定快照不一致")

    @staticmethod
    def _validate_prepared_biz_params(biz_params: dict[str, object]) -> None:
        """拒绝把本地 V2 审计快照误当成百炼开始节点参数。"""
        if set(biz_params) != {"image", "lieu", "product_name"}:
            raise WorkflowInputError(
                "属性工作流远程参数必须且只能包含 image、lieu、product_name"
            )
        if not isinstance(biz_params["image"], list) or not biz_params["image"]:
            raise WorkflowInputError("属性工作流远程参数 image 必须包含至少一张主图")
        for key in ("lieu", "product_name"):
            value = biz_params[key]
            if not isinstance(value, str) or not value.strip():
                raise WorkflowInputError(f"属性工作流远程参数 {key} 不能为空")

    def _load_optional_run(
        self,
        job_id: str,
        path: str,
    ) -> RemoteRunResult | None:
        """读取可选远程任务状态。"""
        if not self.artifact_repository.exists(job_id, path):
            return None
        return RemoteRunResult.model_validate(self.artifact_repository.read_json(job_id, path))

    def _load_completed_result(self, job_id: str) -> RemoteRunResult | None:
        """规范化结果已存在时复用完成状态，不重复查询百炼。"""
        has_normalized = self.artifact_repository.exists(job_id, NORMALIZED_PATH)
        if not has_normalized:
            return None
        status = self._load_optional_run(job_id, STATUS_PATH)
        if status is None:
            raise WorkflowOutputError("属性规范化结果缺少对应状态快照")
        if status.status is not RemoteRunStatus.COMPLETED:
            raise WorkflowOutputError("属性规范化结果与远程状态不一致")
        return status
