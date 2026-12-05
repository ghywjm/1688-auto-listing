"""编排百炼标题与 Coze 图片任务的幂等提交、查询和断点恢复。"""

from __future__ import annotations

from collections.abc import Callable
from typing import cast

import httpx
from pydantic import BaseModel

from auto_listing.application.ports import (
    ArtifactRepository,
    BailianGateway,
    CozeGateway,
    TaskRepository,
)
from auto_listing.domain.ai_workflows import (
    ImageGroups,
    ImageWorkflowInput,
    RemoteRunResult,
    RemoteRunStatus,
    TitleResult,
    TitleWorkflowInput,
    is_retryable_remote_failure,
)
from auto_listing.domain.errors import (
    ExternalConfigurationError,
    ExternalWorkflowError,
    TaskExecutionStoppedError,
    WorkflowInputError,
    WorkflowNotSubmittedError,
    WorkflowOutputError,
)
from auto_listing.domain.task import TaskState
from auto_listing.domain.workflow_attempts import WorkflowBranch
from auto_listing.services.artifact_sanitization_service import (
    sanitize_artifact_value,
)
from auto_listing.domain.draft import DraftImages
from auto_listing.services.image_processing_service import download_and_fit_image
from auto_listing.services.image_service import build_coze_parameters, parse_image_groups
from auto_listing.services.title_service import (
    build_bailian_biz_params,
    extract_bailian_output_text,
    parse_title_candidates,
)
from auto_listing.services.workflow_execution_budget import WorkflowExecutionBudget
from auto_listing.services.retry_service import (
    RetryConfig,
    RetryExhaustedError,
    RetryState,
    retry_with_backoff,
)


class AiWorkflow:
    """以任务产物保存两个外部平台的提交意图、远程 ID 和标准结果。"""

    def __init__(
        self,
        task_repository: TaskRepository,
        artifact_store: ArtifactRepository,
        *,
        bailian_client: BailianGateway | None = None,
        coze_client: CozeGateway | None = None,
        bailian_prompt: str = "根据我输入参数生成标题",
        coze_workflow_id: str = "",
        http_client: httpx.Client | None = None,
        retry_config: RetryConfig | None = None,
    ) -> None:
        """保存任务、产物、平台客户端和正式工作流配置。"""
        self.task_repository = task_repository
        self.artifact_store = artifact_store
        self.bailian_client = bailian_client
        self.coze_client = coze_client
        self.bailian_prompt = bailian_prompt
        self.coze_workflow_id = coze_workflow_id.strip()
        self.http_client = http_client
        self.retry_config = retry_config or RetryConfig(
            max_attempts=3,
            initial_delay=2.0,
            max_delay=60.0,
        )
        self.execution_budget = WorkflowExecutionBudget(artifact_store)

    @property
    def title_enabled(self) -> bool:
        """百炼客户端可用时要求标题结果进入草稿。"""
        return self.bailian_client is not None

    @property
    def images_enabled(self) -> bool:
        """Coze 客户端和工作流 ID 可用时要求图片结果进入草稿。"""
        return self.coze_client is not None and bool(self.coze_workflow_id)

    def has_title_result(self, job_id: str) -> bool:
        """判断标题规范化结果是否存在。"""
        self._ensure_task_active(job_id)
        return self.artifact_store.exists(job_id, "title/normalized.json")

    def has_image_groups(self, job_id: str) -> bool:
        """判断图片规范化分组是否存在。"""
        self._ensure_task_active(job_id)
        return self.artifact_store.exists(job_id, "images/groups.json")

    def has_image_submission(self, job_id: str) -> bool:
        """判断图片分支是否已经取得可安全轮询的远程执行 ID。"""
        self._ensure_task(job_id)
        return self.artifact_store.exists(job_id, "images/submission.json")

    def submit_title(
        self,
        job_id: str,
        value: TitleWorkflowInput,
        *,
        input_snapshot: BaseModel | None = None,
    ) -> RemoteRunResult:
        """幂等提交标题任务，并对未知提交结果采取禁止重发策略。"""
        snapshot = input_snapshot if input_snapshot is not None else value
        return self._submit_title(job_id, snapshot, lambda: (value, None))

    def submit_title_deferred(
        self,
        job_id: str,
        input_snapshot: BaseModel,
        prepare: Callable[[], tuple[TitleWorkflowInput, BaseModel]],
    ) -> RemoteRunResult:
        """先完成幂等预检，仅在确需远程提交时读取目录输入。"""
        return self._submit_title(job_id, input_snapshot, prepare)

    def retry_title_deferred(
        self,
        job_id: str,
        failed: RemoteRunResult,
        input_snapshot: BaseModel,
        prepare: Callable[[], tuple[TitleWorkflowInput, BaseModel]],
    ) -> RemoteRunResult:
        """在目录输入完整重建后，为指定失败执行安全创建一次远程重提。"""
        self._ensure_task_active(job_id)
        if not is_retryable_remote_failure(failed):
            raise WorkflowOutputError("百炼标题执行不是可自动重试的失败状态")
        submission = self._require_submission(
            job_id,
            "title/submission.json",
            "百炼标题",
        )
        if submission.remote_id != failed.remote_id:
            raise WorkflowOutputError("百炼标题活动远程 ID 与待重试执行不一致")
        if not self._verify_input_if_present(
            job_id,
            "title/input.json",
            input_snapshot,
        ):
            raise WorkflowOutputError("百炼标题重试缺少已锁定输入快照")
        bailian_client = self.bailian_client
        if bailian_client is None:
            raise ExternalConfigurationError("百炼标题工作流尚未配置")

        # 所有本地读取和校验必须发生在预留远程执行预算以前。
        value, manifest = prepare()
        self._save_or_verify_input(
            job_id,
            "title/input_manifest.json",
            manifest,
        )

        ledger = self.execution_budget.load(job_id, "title")
        if not ledger.attempts:
            raise WorkflowOutputError("title 工作流缺少待重试执行")
        previous = ledger.attempts[-1]
        self._write_artifact(
            job_id,
            f"title/history/attempt-{previous.number:02d}.json",
            failed.model_dump(mode="json"),
        )
        self._write_artifact(
            job_id,
            "title/submission_intent.json",
            {
                "status": "RETRY_PREPARED",
                "retry_of_remote_id": failed.remote_id,
                "next_attempt": previous.number + 1,
            },
        )
        attempt = self.execution_budget.reserve_retry(
            job_id,
            "title",
            failed.remote_id,
        )
        self._write_artifact(
            job_id,
            "title/submission_intent.json",
            {
                "status": "SUBMISSION_STARTED",
                "retry_of_remote_id": failed.remote_id,
                "attempt": attempt.number,
            },
        )
        result = bailian_client.submit(
            self.bailian_prompt,
            build_bailian_biz_params(value),
        )
        self._persist_submission(
            job_id,
            "title/submission.json",
            "title/submission_intent.json",
            result,
        )
        return result

    def load_title_input_snapshot(self, job_id: str) -> object:
        """读取标题分支已锁定的脱敏输入快照，供目录适配层恢复。"""
        self._ensure_task(job_id)
        return self.artifact_store.read_json(job_id, "title/input.json")

    def _submit_title(
        self,
        job_id: str,
        input_snapshot: BaseModel,
        prepare: Callable[[], tuple[TitleWorkflowInput, BaseModel | None]],
    ) -> RemoteRunResult:
        """共享直接输入与延迟目录输入的标题提交事务边界。"""
        self._ensure_task_active(job_id)
        input_is_locked = self._verify_input_if_present(
            job_id,
            "title/input.json",
            input_snapshot,
        )
        existing = self._load_optional_result(job_id, "title/submission.json")
        if existing is not None:
            if not input_is_locked:
                raise WorkflowOutputError("百炼标题提交缺少对应输入快照")
            return existing
        self._reject_unknown_submission(job_id, "title/submission_intent.json", "百炼标题")
        bailian_client = self.bailian_client
        if bailian_client is None:
            raise ExternalConfigurationError("百炼标题工作流尚未配置")
        value, manifest = prepare()
        if not input_is_locked:
            self._save_or_verify_input(
                job_id,
                "title/input.json",
                input_snapshot,
            )
        if manifest is not None:
            self._save_or_verify_input(
                job_id,
                "title/input_manifest.json",
                manifest,
            )
        self._write_submission_intent(job_id, "title/submission_intent.json")
        self.execution_budget.reserve(job_id, "title")
        result = bailian_client.submit(
            self.bailian_prompt,
            build_bailian_biz_params(value),
        )
        self._persist_submission(
            job_id,
            "title/submission.json",
            "title/submission_intent.json",
            result,
        )
        return result

    def refresh_title(self, job_id: str) -> RemoteRunResult:
        """查询一次百炼任务，完成时保存标题候选。支持网络重试。"""
        self._ensure_task_active(job_id)
        completed = self._load_completed_result(
            job_id,
            "title/normalized.json",
            "title/status.json",
        )
        if completed is not None:
            print(f"[标题工作流] job_id={job_id} 已完成，跳过轮询")
            return completed
        submission = self._require_submission(job_id, "title/submission.json", "百炼标题")
        self._track_existing_submission(job_id, "title", submission)
        bailian_client = self.bailian_client
        if bailian_client is None:
            raise ExternalConfigurationError("百炼标题工作流尚未配置")

        print(f"[标题工作流] 轮询状态: job_id={job_id}, remote_id={submission.remote_id}")

        # 加载重试状态
        retry_state = self._load_retry_state(job_id, "title/retry_state.json")

        try:
            # 使用重试机制查询远程状态
            result, final_state = retry_with_backoff(
                func=lambda: bailian_client.retrieve(submission.remote_id),
                config=self.retry_config,
                retry_state=retry_state,
                before_attempt=lambda: self._ensure_task_active(job_id),
            )

            # 远程调用期间任务可能被人工删除；迟到结果不得重建本地产物。
            self._ensure_task_active(job_id)

            print(f"[标题工作流] 当前状态: {result.status.value}, job_id={job_id}")

            # 验证远程ID一致性
            self._verify_remote_id(submission, result, "百炼")
            self._persist_refresh(job_id, "title", result)

            # 成功后清除重试状态
            self._clear_retry_state(job_id, "title/retry_state.json")

            if result.status is RemoteRunStatus.COMPLETED:
                print(f"[标题工作流] 解析输出结果: job_id={job_id}")
                raw_text = ""
                try:
                    raw_text = extract_bailian_output_text(result.raw_response)
                    normalized = parse_title_candidates(raw_text)
                except WorkflowOutputError as exc:
                    # 远程任务已完成但没有可用标题时，保留空结果进入结果汇合，
                    # 由运营在部分草稿中人工补全，而不是让页面丢失其它分支结果。
                    normalized = TitleResult(raw_text=raw_text, candidates=[])
                    self._write_artifact(
                        job_id,
                        "title/validation.json",
                        {"code": "TITLE_REQUIRED", "field": "title", "message": str(exc)},
                    )
                self._write_artifact(
                    job_id,
                    "title/normalized.json",
                    normalized.model_dump(mode="json"),
                )
                print(f"[标题工作流] 完成，生成 {len(normalized.candidates)} 个候选标题")
            return result

        except RetryExhaustedError as exc:
            # 重试耗尽，保存状态
            self._save_retry_state(job_id, "title/retry_state.json", exc.state)
            # 抛出原始异常
            raise exc.original_error from exc

    def submit_images(
        self,
        job_id: str,
        value: ImageWorkflowInput,
        *,
        input_snapshot: BaseModel | None = None,
    ) -> RemoteRunResult:
        """上传本地图片并幂等提交 Coze 图片工作流。"""
        snapshot = input_snapshot if input_snapshot is not None else value
        return self._submit_images(job_id, snapshot, lambda: (value, None))

    def submit_images_deferred(
        self,
        job_id: str,
        input_snapshot: BaseModel,
        prepare: Callable[[], tuple[ImageWorkflowInput, BaseModel]],
    ) -> RemoteRunResult:
        """先完成幂等预检，仅在确需上传时读取目录图片。"""
        return self._submit_images(job_id, input_snapshot, prepare)

    def _submit_images(
        self,
        job_id: str,
        input_snapshot: BaseModel,
        prepare: Callable[[], tuple[ImageWorkflowInput, BaseModel | None]],
    ) -> RemoteRunResult:
        """共享直接输入与延迟目录输入的 Coze 提交事务边界。"""
        self._ensure_task_active(job_id)
        input_is_locked = self._verify_input_if_present(
            job_id,
            "images/input.json",
            input_snapshot,
        )
        existing = self._load_optional_result(job_id, "images/submission.json")
        if existing is not None:
            if not input_is_locked:
                raise WorkflowOutputError("Coze 图片提交缺少对应输入快照")
            return existing
        coze_client = self.coze_client
        if coze_client is None or not self.coze_workflow_id:
            raise ExternalConfigurationError("Coze 图片工作流尚未配置")
        self._reject_unknown_submission(
            job_id,
            "images/submission_intent.json",
            "Coze 图片",
        )
        uploaded_path = "images/uploaded_parameters.json"
        if self.artifact_store.exists(job_id, uploaded_path):
            if not input_is_locked:
                raise WorkflowOutputError("Coze 已上传参数缺少对应输入快照")
            uploaded = self.artifact_store.read_json(job_id, uploaded_path)
            if not isinstance(uploaded, dict):
                raise WorkflowOutputError("Coze 已上传参数快照必须是 JSON 对象")
        else:
            value, manifest = prepare()
            if not input_is_locked:
                self._save_or_verify_input(
                    job_id,
                    "images/input.json",
                    input_snapshot,
                )
            if manifest is not None:
                self._save_or_verify_input(
                    job_id,
                    "images/input_manifest.json",
                    manifest,
                )
            uploaded = coze_client.upload_parameters(build_coze_parameters(value))
            self._write_artifact(job_id, uploaded_path, uploaded)
        self._write_submission_intent(job_id, "images/submission_intent.json")
        self.execution_budget.reserve(job_id, "images")
        result = coze_client.submit(self.coze_workflow_id, uploaded)
        self._persist_submission(
            job_id,
            "images/submission.json",
            "images/submission_intent.json",
            result,
        )
        return result

    def refresh_images(self, job_id: str) -> RemoteRunResult:
        """查询一次 Coze 任务，完成时保存主图、详情图和 SKU 图。支持网络重试。"""
        self._ensure_task_active(job_id)
        completed = self._load_completed_result(
            job_id,
            "images/groups.json",
            "images/status.json",
        )
        if completed is not None:
            print(f"[图片工作流] job_id={job_id} 已完成，跳过轮询")
            return completed
        submission = self._require_submission(job_id, "images/submission.json", "Coze 图片")
        self._track_existing_submission(job_id, "images", submission)
        coze_client = self.coze_client
        if coze_client is None or not self.coze_workflow_id:
            raise ExternalConfigurationError("Coze 图片工作流尚未配置")

        print(f"[图片工作流] 轮询状态: job_id={job_id}, remote_id={submission.remote_id}")

        # 加载重试状态
        retry_state = self._load_retry_state(job_id, "images/retry_state.json")

        try:
            # 使用重试机制查询远程状态
            result, final_state = retry_with_backoff(
                func=lambda: coze_client.retrieve(
                    self.coze_workflow_id,
                    submission.remote_id,
                ),
                config=self.retry_config,
                retry_state=retry_state,
                before_attempt=lambda: self._ensure_task_active(job_id),
            )

            # 远程调用期间任务可能被人工删除；迟到结果不得重建本地产物。
            self._ensure_task_active(job_id)

            print(f"[图片工作流] 当前状态: {result.status.value}, job_id={job_id}")

            # 验证远程ID一致性
            self._verify_remote_id(submission, result, "Coze")
            self._persist_refresh(job_id, "images", result)

            # 成功后清除重试状态
            self._clear_retry_state(job_id, "images/retry_state.json")

            if is_retryable_remote_failure(result):
                self.execution_budget.reserve_retry(
                    job_id,
                    "images",
                    result.remote_id,
                )
                # Coze 平台侧失败（如沙箱网络不可达），清除旧提交并重新提交
                print(f"[图片工作流] 检测到 {result.status.value} 状态，准备自动重试")
                print(f"[图片工作流] 删除旧提交记录: job_id={job_id}")
                for path in (
                    "images/submission.json",
                    "images/submission_intent.json",
                    "images/status.json",
                ):
                    if self.artifact_store.exists(job_id, path):
                        self.artifact_store.delete(job_id, path)
                uploaded = self.artifact_store.read_json(job_id, "images/uploaded_parameters.json")
                if not isinstance(uploaded, dict):
                    raise WorkflowOutputError("Coze 已上传参数快照必须是 JSON 对象")
                print(f"[图片工作流] 重新提交工作流: job_id={job_id}")
                self._write_submission_intent(job_id, "images/submission_intent.json")
                new_result = coze_client.submit(self.coze_workflow_id, uploaded)
                self._persist_submission(
                    job_id, "images/submission.json", "images/submission_intent.json", new_result
                )
                print(f"[图片工作流] 重新提交成功，新执行ID: {new_result.remote_id}")
                return new_result

            if result.status is RemoteRunStatus.COMPLETED:
                print(f"[图片工作流] 解析输出结果: job_id={job_id}")
                output = result.raw_response.get("output", result.raw_response)
                try:
                    groups = parse_image_groups(output)
                except WorkflowOutputError as exc:
                    # 远端生命周期完成不等于业务结果有效。把空输出落为可审计的
                    # 可重试失败，避免账本停留在 COMPLETED 而本地产物不存在。
                    failed = result.model_copy(
                        update={
                            "status": RemoteRunStatus.FAILED,
                            "error_message": str(exc),
                            "retryable": True,
                        }
                    )
                    self.execution_budget.mark_status(job_id, "images", failed)
                    self._write_artifact(
                        job_id,
                        "images/status.json",
                        failed.model_dump(mode="json"),
                    )
                    return failed
                self._write_artifact(
                    job_id,
                    "images/groups.json",
                    groups.model_dump(mode="json"),
                )
                self._localize_image_groups(job_id, groups)
                print(
                    f"[图片工作流] 完成，主图 {len(groups.main_images)} 张，"
                    f"详情图 {len(groups.detail_images)} 张，"
                    f"SKU图 {len(groups.sku_images)} 张"
                )
            return result

        except RetryExhaustedError as exc:
            # 重试耗尽，保存状态
            self._save_retry_state(job_id, "images/retry_state.json", exc.state)
            # 抛出原始异常
            raise exc.original_error from exc

    def retry_images(self, job_id: str, failed: RemoteRunResult | None = None) -> RemoteRunResult:
        """对图片业务失败执行一次显式幂等重试，复用已锁定输入和上传参数。"""
        self._ensure_task_active(job_id)
        submission = self._require_submission(job_id, "images/submission.json", "Coze 图片")
        current = failed or self._load_optional_result(job_id, "images/status.json")
        if current is None:
            raise WorkflowOutputError("Coze 图片缺少可重试的状态")
        if current.remote_id != submission.remote_id:
            raise WorkflowOutputError("Coze 图片待重试远程 ID 与提交记录不一致")
        if (
            current.status is RemoteRunStatus.COMPLETED
            and not self.artifact_store.exists(job_id, "images/groups.json")
        ):
            current = current.model_copy(
                update={
                    "status": RemoteRunStatus.FAILED,
                    "error_message": current.error_message or "图片远端完成但未生成有效分组",
                    "retryable": True,
                }
            )
            self.execution_budget.mark_status(job_id, "images", current)
            self._write_artifact(job_id, "images/status.json", current.model_dump(mode="json"))
        if current.status not in {RemoteRunStatus.FAILED, RemoteRunStatus.CANCELLED}:
            raise WorkflowOutputError("Coze 图片当前状态不可重试")
        ledger = self.execution_budget.load(job_id, "images")
        if not ledger.attempts:
            raise WorkflowOutputError("Coze 图片缺少执行账本")
        previous = ledger.attempts[-1]
        self._write_artifact(
            job_id,
            f"images/history/attempt-{previous.number:02d}.json",
            current.model_dump(mode="json"),
        )
        self.execution_budget.reserve_retry(job_id, "images", current.remote_id)
        uploaded = self.artifact_store.read_json(job_id, "images/uploaded_parameters.json")
        if not isinstance(uploaded, dict):
            raise WorkflowOutputError("Coze 已上传参数快照必须是 JSON 对象")
        self._write_artifact(job_id, "images/submission_intent.json", {"status": "SUBMISSION_STARTED"})
        try:
            result = self.coze_client.submit(self.coze_workflow_id, uploaded) if self.coze_client else None
        except Exception:
            raise
        if result is None:
            raise ExternalConfigurationError("Coze 图片工作流尚未配置")
        self._persist_submission(
            job_id,
            "images/submission.json",
            "images/submission_intent.json",
            result,
        )
        return result

    def load_title_result(self, job_id: str) -> TitleResult:
        """读取已经完成并规范化的标题候选。"""
        self._ensure_task(job_id)
        return TitleResult.model_validate(
            self.artifact_store.read_json(job_id, "title/normalized.json")
        )

    def load_image_groups(self, job_id: str) -> ImageGroups:
        """读取已经完成并规范化的图片分组。"""
        self._ensure_task(job_id)
        return ImageGroups.model_validate(
            self.artifact_store.read_json(job_id, "images/groups.json")
        )

    def _ensure_task(self, job_id: str) -> None:
        """确认任务存在并触发统一任务标识校验。"""
        self.task_repository.load(job_id)

    def _ensure_task_active(self, job_id: str) -> None:
        """确认任务仍允许远程工作流写入。"""
        task = self.task_repository.load(job_id)
        if task.state is TaskState.WORKFLOW_STOPPED:
            raise TaskExecutionStoppedError(f"任务 {job_id} 已被用户停止")

    def _save_or_verify_input(
        self,
        job_id: str,
        path: str,
        value: BaseModel,
    ) -> None:
        """首次保存输入，重复提交时拒绝替换任务事实。"""
        serialized = self._serialize_input(value)
        if not self.artifact_store.exists(job_id, path):
            self._write_artifact(job_id, path, serialized)
            return
        if self.artifact_store.read_json(job_id, path) != serialized:
            raise WorkflowInputError(f"{path} 与任务已锁定输入快照不一致")

    def _verify_input_if_present(
        self,
        job_id: str,
        path: str,
        value: BaseModel,
    ) -> bool:
        """只验证已有快照，不在目录准备成功前写入新任务事实。"""
        if not self.artifact_store.exists(job_id, path):
            return False
        if self.artifact_store.read_json(job_id, path) != self._serialize_input(value):
            raise WorkflowInputError(f"{path} 与任务已锁定输入快照不一致")
        return True

    @staticmethod
    def _serialize_input(value: BaseModel) -> object:
        """把输入模型转换成统一脱敏后的可比较 JSON 值。"""
        return sanitize_artifact_value(value.model_dump(mode="json", by_alias=True))

    def _load_optional_result(
        self,
        job_id: str,
        path: str,
    ) -> RemoteRunResult | None:
        """读取可选远程结果，文件不存在时返回空。"""
        if not self.artifact_store.exists(job_id, path):
            return None
        return RemoteRunResult.model_validate(self.artifact_store.read_json(job_id, path))

    def _require_submission(
        self,
        job_id: str,
        path: str,
        label: str,
    ) -> RemoteRunResult:
        """读取必需提交结果，缺失时返回可定位领域错误。"""
        result = self._load_optional_result(job_id, path)
        if result is None:
            raise WorkflowNotSubmittedError(f"{label}任务尚未提交")
        return result

    def _reject_unknown_submission(
        self,
        job_id: str,
        path: str,
        label: str,
    ) -> None:
        """已有未知提交意图时禁止自动重发远程任务。"""
        if self.artifact_store.exists(job_id, path):
            raise ExternalWorkflowError(f"{label}已有提交意图但结果不确定，禁止自动重复提交")

    def _write_submission_intent(self, job_id: str, path: str) -> None:
        """在远程写入前保存保守提交意图。"""
        self._write_artifact(
            job_id,
            path,
            {"status": "SUBMISSION_STARTED"},
        )

    def _persist_submission(
        self,
        job_id: str,
        submission_path: str,
        intent_path: str,
        result: RemoteRunResult,
    ) -> None:
        """保存远程任务 ID 并把提交意图更新为已确认。"""
        self._ensure_task_active(job_id)
        branch = submission_path.split("/", 1)[0]
        if branch not in {"title", "images"}:
            raise WorkflowOutputError("远端提交产物路径缺少有效工作流分支")
        self.execution_budget.mark_result(
            job_id,
            cast(WorkflowBranch, branch),
            result,
        )
        self._write_artifact(
            job_id,
            submission_path,
            result.model_dump(mode="json"),
        )
        self._write_artifact(
            job_id,
            f"{branch}/status.json",
            result.model_dump(mode="json"),
        )
        self._write_artifact(
            job_id,
            intent_path,
            {
                "status": "SUBMITTED",
                "remote_id": result.remote_id,
            },
        )

    def _persist_refresh(
        self,
        job_id: str,
        directory: str,
        result: RemoteRunResult,
    ) -> None:
        """保存最新远程状态及原始响应证据。"""
        if directory not in {"title", "images"}:
            raise WorkflowOutputError("远端状态产物路径缺少有效工作流分支")
        self.execution_budget.mark_status(
            job_id,
            cast(WorkflowBranch, directory),
            result,
        )
        self._write_artifact(
            job_id,
            f"{directory}/raw_response.json",
            result.raw_response,
        )
        self._write_artifact(
            job_id,
            f"{directory}/status.json",
            result.model_dump(mode="json"),
        )

    def _track_existing_submission(
        self,
        job_id: str,
        branch: WorkflowBranch,
        submission: RemoteRunResult,
    ) -> None:
        """为升级前已存在的远程提交补建一次保守执行记录。"""
        if branch not in {"title", "images"}:
            raise WorkflowOutputError("既有提交缺少有效工作流分支")
        ledger = self.execution_budget.load(job_id, branch)
        if ledger.attempts:
            return
        self.execution_budget.reserve(job_id, branch)
        self.execution_budget.mark_result(job_id, branch, submission)

    def _localize_image_groups(self, job_id: str, groups: ImageGroups) -> None:
        """下载临时图片 URL，保存到产物目录并写入 local_groups.json。"""
        if self.http_client is None:
            return
        local: dict[str, list[str]] = {"main": [], "detail": [], "sku": []}
        from hashlib import sha256
        cache_path = "images/download_cache.json"
        cache = self.artifact_store.read_json(job_id, cache_path) if self.artifact_store.exists(job_id, cache_path) else {}
        for prefix, urls in (
            ("main", groups.main_images),
            ("detail", groups.detail_images),
            ("sku", groups.sku_images),
        ):
            for index, url in enumerate(urls, start=1):
                if url in cache and self.artifact_store.exists(job_id, cache[url]):
                    relative_path = cache[url]
                else:
                    content, suffix, _ = download_and_fit_image(url, self.http_client)
                    relative_path = f"images/downloaded/{sha256(content).hexdigest()}{suffix}"
                    self.artifact_store.write_bytes(job_id, relative_path, content)
                    cache[url] = relative_path
                    self.artifact_store.write_json(job_id, cache_path, cache)
                local[prefix].append(relative_path)
        local_images = DraftImages(
            image_urls_id=groups.image_urls_id,
            main_images=local["main"],
            detail_images=local["detail"],
            sku_images=local["sku"],
        )
        self._write_artifact(
            job_id,
            "images/local_groups.json",
            local_images.model_dump(mode="json"),
        )

    def _write_artifact(
        self,
        job_id: str,
        path: str,
        value: object,
    ) -> None:
        """通过统一安全边界写入 AI 任务 JSON 产物。"""
        self.artifact_store.write_json(
            job_id,
            path,
            sanitize_artifact_value(value),
        )

    def _load_completed_result(
        self,
        job_id: str,
        normalized_path: str,
        status_path: str,
    ) -> RemoteRunResult | None:
        """结果已规范化时读取完成状态，避免重复查询平台。"""
        if not self.artifact_store.exists(job_id, normalized_path):
            return None
        if not self.artifact_store.exists(job_id, status_path):
            raise WorkflowOutputError(f"{normalized_path} 缺少对应状态快照")
        result = RemoteRunResult.model_validate(self.artifact_store.read_json(job_id, status_path))
        if result.status is not RemoteRunStatus.COMPLETED:
            raise WorkflowOutputError(f"{normalized_path} 与远程状态不一致")
        return result

    @staticmethod
    def _verify_remote_id(
        submission: RemoteRunResult,
        refreshed: RemoteRunResult,
        label: str,
    ) -> None:
        """确保查询结果属于最初提交的同一远程任务。"""
        if submission.remote_id != refreshed.remote_id:
            raise WorkflowOutputError(f"{label}查询结果的远程任务 ID 不一致")

    def _load_retry_state(self, job_id: str, path: str) -> RetryState | None:
        """加载工作流的重试状态。"""
        if not self.artifact_store.exists(job_id, path):
            return None
        data = self.artifact_store.read_json(job_id, path)
        if not isinstance(data, dict):
            return None
        return RetryState(
            attempt=data.get("attempt", 0),
            last_error=data.get("last_error"),
            last_attempt_at=data.get("last_attempt_at"),
        )

    def _save_retry_state(self, job_id: str, path: str, state: RetryState) -> None:
        """保存工作流的重试状态。"""
        self._write_artifact(
            job_id,
            path,
            {
                "attempt": state.attempt,
                "last_error": state.last_error,
                "last_attempt_at": state.last_attempt_at,
            },
        )

    def _clear_retry_state(self, job_id: str, path: str) -> None:
        """清除工作流的重试状态。"""
        if self.artifact_store.exists(job_id, path):
            self.artifact_store.delete(job_id, path)
