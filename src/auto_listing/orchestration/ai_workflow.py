"""编排百炼标题与 Coze 图片任务的幂等提交、查询和断点恢复。"""

from __future__ import annotations

from typing import Protocol

from auto_listing.domain.ai_workflows import (
    ImageWorkflowInput,
    RemoteRunResult,
    RemoteRunStatus,
    TitleWorkflowInput,
)
from auto_listing.domain.errors import ExternalConfigurationError, WorkflowOutputError
from auto_listing.domain.states import BranchState, JobState
from auto_listing.orchestration.state_machine import transition_job_state
from auto_listing.services.image_service import build_coze_parameters, parse_image_groups
from auto_listing.services.title_service import (
    build_bailian_biz_params,
    extract_bailian_output_text,
    parse_title_candidates,
)
from auto_listing.storage.artifact_store import ArtifactStore
from auto_listing.storage.job_store import JobStore


class BailianClientProtocol(Protocol):
    """声明 AI 编排器使用的百炼异步能力。"""

    def submit(
        self,
        prompt: str,
        biz_params: dict[str, object],
    ) -> RemoteRunResult:
        """提交百炼后台任务。"""
        ...

    def retrieve(self, task_id: str) -> RemoteRunResult:
        """查询一次百炼后台任务。"""
        ...


class CozeClientProtocol(Protocol):
    """声明 AI 编排器使用的 Coze 文件和异步能力。"""

    def upload_parameters(
        self,
        parameters: dict[str, object],
    ) -> dict[str, object]:
        """上传输入图片并替换参数。"""
        ...

    def submit(
        self,
        workflow_id: str,
        parameters: dict[str, object],
    ) -> RemoteRunResult:
        """提交 Coze 异步任务。"""
        ...

    def retrieve(self, workflow_id: str, execute_id: str) -> RemoteRunResult:
        """查询一次 Coze 运行历史。"""
        ...


class AiWorkflow:
    """连接外部 AI 平台、任务状态和本地可审计产物。"""

    def __init__(
        self,
        job_store: JobStore,
        artifact_store: ArtifactStore,
        *,
        bailian_client: BailianClientProtocol | None = None,
        coze_client: CozeClientProtocol | None = None,
        bailian_prompt: str = "根据我输入参数生成标题",
        coze_workflow_id: str = "",
    ) -> None:
        """保存持久化依赖、可独立启用的平台客户端和正式工作流标识。"""
        self.job_store = job_store
        self.artifact_store = artifact_store
        self.bailian_client = bailian_client
        self.coze_client = coze_client
        self.bailian_prompt = bailian_prompt
        self.coze_workflow_id = coze_workflow_id

    def submit_title(
        self,
        job_id: str,
        value: TitleWorkflowInput,
    ) -> RemoteRunResult:
        """幂等提交标题任务，已有远程 ID 时直接返回已保存提交结果。"""
        record = self.job_store.load(job_id)
        existing_id = record.remote_ids.get("bailian_task_id")
        if existing_id:
            return self._load_submission(job_id, "title/submission.json", existing_id)
        if self.bailian_client is None:
            raise ExternalConfigurationError("百炼标题工作流尚未配置")

        input_payload = value.model_dump(mode="json")
        self.artifact_store.write_json(job_id, "title/input.json", input_payload)
        result = self.bailian_client.submit(
            self.bailian_prompt,
            build_bailian_biz_params(value),
        )
        self.artifact_store.write_json(
            job_id,
            "title/submission.json",
            result.model_dump(mode="json"),
        )
        self._record_submission(record, "title", "bailian_task_id", result.remote_id)
        return result

    def refresh_title(self, job_id: str) -> RemoteRunResult:
        """依据已保存任务 ID 查询一次百炼状态并在完成时解析标题。"""
        record = self.job_store.load(job_id)
        task_id = record.remote_ids.get("bailian_task_id")
        if not task_id:
            raise WorkflowOutputError("当前任务尚未提交百炼标题工作流")
        if self.bailian_client is None:
            raise ExternalConfigurationError("百炼标题工作流尚未配置")
        result = self.bailian_client.retrieve(task_id)
        self._persist_refresh(job_id, "title", result)
        if result.status is RemoteRunStatus.COMPLETED:
            try:
                raw_text = extract_bailian_output_text(result.raw_response)
                normalized = parse_title_candidates(raw_text)
                self.artifact_store.write_json(
                    job_id,
                    "title/normalized.json",
                    normalized.model_dump(mode="json"),
                )
            except WorkflowOutputError as exc:
                self._record_branch_result(record, "title", BranchState.FAILED, str(exc))
                raise
            self._record_branch_result(record, "title", BranchState.SUCCEEDED)
        elif result.status in {RemoteRunStatus.FAILED, RemoteRunStatus.CANCELLED}:
            self._record_branch_result(
                record,
                "title",
                BranchState.FAILED,
                result.error_message or f"百炼标题任务状态为 {result.status.value}",
            )
        else:
            self._record_branch_result(record, "title", BranchState.RUNNING)
        return result

    def submit_images(
        self,
        job_id: str,
        value: ImageWorkflowInput,
    ) -> RemoteRunResult:
        """上传图片并幂等提交 Coze，已有 execute_id 时不重复消耗资源。"""
        record = self.job_store.load(job_id)
        existing_id = record.remote_ids.get("coze_execute_id")
        if existing_id:
            return self._load_submission(job_id, "images/submission.json", existing_id)
        if self.coze_client is None or not self.coze_workflow_id:
            raise ExternalConfigurationError("Coze 图片工作流尚未配置")

        local_parameters = build_coze_parameters(value)
        self.artifact_store.write_json(job_id, "images/input.json", local_parameters)
        uploaded_parameters = self.coze_client.upload_parameters(local_parameters)
        self.artifact_store.write_json(
            job_id,
            "images/uploaded_parameters.json",
            uploaded_parameters,
        )
        result = self.coze_client.submit(self.coze_workflow_id, uploaded_parameters)
        self.artifact_store.write_json(
            job_id,
            "images/submission.json",
            result.model_dump(mode="json"),
        )
        self._record_submission(record, "images", "coze_execute_id", result.remote_id)
        return result

    def refresh_images(self, job_id: str) -> RemoteRunResult:
        """依据已保存 execute_id 查询一次 Coze，并在完成时切分三类图片。"""
        record = self.job_store.load(job_id)
        execute_id = record.remote_ids.get("coze_execute_id")
        if not execute_id:
            raise WorkflowOutputError("当前任务尚未提交 Coze 图片工作流")
        if self.coze_client is None or not self.coze_workflow_id:
            raise ExternalConfigurationError("Coze 图片工作流尚未配置")
        result = self.coze_client.retrieve(self.coze_workflow_id, execute_id)
        self._persist_refresh(job_id, "images", result)
        if result.status is RemoteRunStatus.COMPLETED:
            try:
                groups = parse_image_groups(result.raw_response.get("output"))
                self.artifact_store.write_json(
                    job_id,
                    "images/groups.json",
                    groups.model_dump(mode="json"),
                )
            except WorkflowOutputError as exc:
                self._record_branch_result(record, "images", BranchState.FAILED, str(exc))
                raise
            self._record_branch_result(record, "images", BranchState.SUCCEEDED)
        elif result.status in {RemoteRunStatus.FAILED, RemoteRunStatus.CANCELLED}:
            self._record_branch_result(
                record,
                "images",
                BranchState.FAILED,
                result.error_message or f"Coze 图片任务状态为 {result.status.value}",
            )
        else:
            self._record_branch_result(record, "images", BranchState.RUNNING)
        return result

    def _record_submission(
        self,
        record: object,
        branch_name: str,
        remote_key: str,
        remote_id: str,
    ) -> None:
        """把远程 ID 和运行中分支以同一任务版本原子保存。"""
        branches = dict(record.branches)
        branches[branch_name] = BranchState.RUNNING
        remote_ids = dict(record.remote_ids)
        remote_ids[remote_key] = remote_id
        updated = record.model_copy(
            update={"branches": branches, "remote_ids": remote_ids, "last_error": None}
        )
        self.job_store.save(updated, expected_revision=record.revision)

    def _record_branch_result(
        self,
        record: object,
        branch_name: str,
        branch_state: BranchState,
        error_message: str | None = None,
    ) -> None:
        """保存分支查询结果，并在不可恢复失败时推进顶层失败状态。"""
        current = self.job_store.load(record.job_id)
        branches = dict(current.branches)
        branches[branch_name] = branch_state
        job_state = current.state
        if branch_state is BranchState.FAILED and current.state is not JobState.FAILED:
            job_state = transition_job_state(current.state, JobState.FAILED)
        elif (
            branch_state is BranchState.SUCCEEDED
            and current.state is JobState.FAILED
            and all(state is not BranchState.FAILED for state in branches.values())
        ):
            # 远程任务已完成而本地解析曾失败时，修复解析器后允许复用同一远程结果恢复。
            job_state = transition_job_state(current.state, JobState.WAITING_ATTRIBUTES)
        updated = current.model_copy(
            update={
                "branches": branches,
                "state": job_state,
                "last_error": error_message if branch_state is BranchState.FAILED else None,
            }
        )
        self.job_store.save(updated, expected_revision=current.revision)

    def _persist_refresh(
        self,
        job_id: str,
        branch_directory: str,
        result: RemoteRunResult,
    ) -> None:
        """保存每次查询的原始证据和标准状态，便于排查与恢复。"""
        self.artifact_store.write_json(
            job_id,
            f"{branch_directory}/raw_response.json",
            result.raw_response,
        )
        self.artifact_store.write_json(
            job_id,
            f"{branch_directory}/status.json",
            result.model_dump(mode="json"),
        )

    def _load_submission(
        self,
        job_id: str,
        path: str,
        expected_remote_id: str,
    ) -> RemoteRunResult:
        """读取已保存提交结果，并校验其 ID 与任务状态记录一致。"""
        value = self.artifact_store.read_json(job_id, path)
        result = RemoteRunResult.model_validate(value)
        if result.remote_id != expected_remote_id:
            raise WorkflowOutputError("远程任务 ID 与提交产物不一致")
        return result
