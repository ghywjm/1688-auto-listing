"""编排新任务从属性工作流输入到内部草稿就绪的状态推进。"""

from __future__ import annotations

from auto_listing.application.contracts import (
    AttributeWorkflowInputV1,
    AttributeWorkflowOutputV1,
    ImageResultV1,
)
from auto_listing.application.ports import (
    AiWorkflowResultReader,
    ArtifactRepository,
    AttributeWorkflowGateway,
    DraftRepository,
    TaskRepository,
)
from auto_listing.domain.draft import ProductDraft
from auto_listing.domain.errors import (
    DraftAlreadyExistsError,
    DraftValidationError,
    InvalidStateTransitionError,
)
from auto_listing.domain.task import ListingTask, TaskState, transition_task_state
from auto_listing.services.attribute_result_assembler import assemble_attribute_result

ATTRIBUTE_INPUT_PATH = "pipeline/attribute_input.v1.json"
ATTRIBUTE_EFFECTIVE_INPUT_PATH = "pipeline/attribute_effective_input.v1.json"
ATTRIBUTE_OUTPUT_PATH = "pipeline/attribute_output.v1.json"


class AttributePipelineService:
    """以可恢复步骤执行属性工作流并组装草稿，不等待人工编辑文件。"""

    def __init__(
        self,
        task_repository: TaskRepository,
        draft_repository: DraftRepository,
        artifact_repository: ArtifactRepository,
        attribute_gateway: AttributeWorkflowGateway,
        *,
        ai_result_reader: AiWorkflowResultReader | None = None,
    ) -> None:
        """保存状态、草稿、审计快照和外部工作流端口。"""
        self.task_repository = task_repository
        self.draft_repository = draft_repository
        self.artifact_repository = artifact_repository
        self.attribute_gateway = attribute_gateway
        self.ai_result_reader = ai_result_reader

    def run(
        self,
        task_id: str,
        workflow_input: AttributeWorkflowInputV1,
    ) -> ProductDraft:
        """运行或恢复属性流水线，已就绪任务保持幂等。"""
        if workflow_input.job_id != task_id:
            raise ValueError("属性工作流输入 job_id 与路径任务标识不一致")
        task = self.task_repository.load(task_id)
        if task.state not in {
            TaskState.CREATED,
            TaskState.CONTEXT_READY,
            TaskState.WORKFLOWS_RUNNING,
            TaskState.RESULTS_READY,
            TaskState.DRAFT_READY,
        }:
            raise InvalidStateTransitionError(f"任务处于 {task.state.value}，不能运行属性工作流")
        self._save_or_verify_input(task_id, workflow_input)
        if task.state is TaskState.DRAFT_READY:
            return self.draft_repository.load(task_id)
        effective_input, title_candidates = self._resolve_ai_results(
            task_id,
            workflow_input,
        )
        self._save_or_verify_effective_input(task_id, effective_input)
        if task.state is TaskState.CREATED:
            task = self._advance(task, TaskState.CONTEXT_READY)
        if task.state is TaskState.CONTEXT_READY:
            task = self._advance(task, TaskState.WORKFLOWS_RUNNING)
        if task.state is TaskState.WORKFLOWS_RUNNING:
            workflow_output = self._run_or_restore_output(task, effective_input)
            task = self._advance(task, TaskState.RESULTS_READY)
        else:
            workflow_output = self._load_output(task_id)
        try:
            draft = assemble_attribute_result(
                effective_input,
                workflow_output,
                title_candidates=title_candidates,
            ).model_copy(update={"confirmed": True})
            draft = self._create_or_verify_draft(draft)
        except DraftValidationError as exc:
            self._save_error(task, str(exc))
            raise
        self._advance(task, TaskState.DRAFT_READY)
        return draft

    def _save_or_verify_input(
        self,
        task_id: str,
        workflow_input: AttributeWorkflowInputV1,
    ) -> None:
        """首次保存输入快照，恢复时拒绝换入另一份上下文。"""
        serialized = workflow_input.model_dump(mode="json", by_alias=True)
        if not self.artifact_repository.exists(task_id, ATTRIBUTE_INPUT_PATH):
            self.artifact_repository.write_json(task_id, ATTRIBUTE_INPUT_PATH, serialized)
            return
        existing = AttributeWorkflowInputV1.model_validate(
            self.artifact_repository.read_json(task_id, ATTRIBUTE_INPUT_PATH)
        )
        if existing != workflow_input:
            raise DraftValidationError(["属性工作流输入与任务已锁定快照不一致"])

    def _save_or_verify_effective_input(
        self,
        task_id: str,
        workflow_input: AttributeWorkflowInputV1,
    ) -> None:
        """锁定合并 AI 结果后的实际属性输入，避免恢复时发生资产漂移。"""
        serialized = workflow_input.model_dump(mode="json", by_alias=True)
        if not self.artifact_repository.exists(task_id, ATTRIBUTE_EFFECTIVE_INPUT_PATH):
            self.artifact_repository.write_json(
                task_id,
                ATTRIBUTE_EFFECTIVE_INPUT_PATH,
                serialized,
            )
            return
        existing = AttributeWorkflowInputV1.model_validate(
            self.artifact_repository.read_json(
                task_id,
                ATTRIBUTE_EFFECTIVE_INPUT_PATH,
            )
        )
        if existing != workflow_input:
            raise DraftValidationError(["AI 工作流结果与任务已锁定快照不一致"])

    def _resolve_ai_results(
        self,
        task_id: str,
        workflow_input: AttributeWorkflowInputV1,
    ) -> tuple[AttributeWorkflowInputV1, list[str]]:
        """把已完成标题和图片结果注入属性工作流及最终草稿。"""
        reader = self.ai_result_reader
        if reader is None:
            return workflow_input, []
        if reader.title_enabled and not reader.has_title_result(task_id):
            raise DraftValidationError(["百炼标题工作流尚未完成"])
        if reader.images_enabled and not reader.has_image_groups(task_id):
            raise DraftValidationError(["Coze 图片工作流尚未完成"])

        title_candidates = (
            reader.load_title_result(task_id).candidates
            if reader.has_title_result(task_id)
            else []
        )
        if not reader.has_image_groups(task_id):
            return workflow_input, title_candidates

        groups = reader.load_image_groups(task_id)
        image_urls: list[str] = []
        image_labels: list[str] = []
        for prefix, urls in (
            ("主图", groups.main_images),
            ("详情图", groups.detail_images),
            ("SKU图", groups.sku_images),
        ):
            for index, url in enumerate(urls, start=1):
                image_urls.append(url)
                image_labels.append(f"{prefix}{index}")
        effective_input = workflow_input.model_copy(
            update={
                "image_result": ImageResultV1(
                    image_urls=image_urls,
                    image_labels=image_labels,
                )
            }
        )
        return effective_input, title_candidates

    def _run_or_restore_output(
        self,
        task: ListingTask,
        workflow_input: AttributeWorkflowInputV1,
    ) -> AttributeWorkflowOutputV1:
        """复用已落盘结果；否则调用外部工作流并保存严格结果。"""
        if self.artifact_repository.exists(task.task_id, ATTRIBUTE_OUTPUT_PATH):
            return self._load_output(task.task_id)
        try:
            result = self.attribute_gateway.execute(workflow_input)
        except Exception as exc:
            self._save_error(task, str(exc))
            raise
        self.artifact_repository.write_json(
            task.task_id,
            ATTRIBUTE_OUTPUT_PATH,
            result.model_dump(mode="json"),
        )
        return result

    def _load_output(self, task_id: str) -> AttributeWorkflowOutputV1:
        """读取并重新验证已保存的属性工作流结果。"""
        return AttributeWorkflowOutputV1.model_validate(
            self.artifact_repository.read_json(task_id, ATTRIBUTE_OUTPUT_PATH)
        )

    def _create_or_verify_draft(self, draft: ProductDraft) -> ProductDraft:
        """创建草稿；崩溃恢复时只接受内容完全相同的既有草稿。"""
        try:
            return self.draft_repository.create(draft)
        except DraftAlreadyExistsError:
            existing = self.draft_repository.load(draft.job_id)
            excluded = {"revision", "created_at", "updated_at"}
            if existing.model_dump(exclude=excluded) != draft.model_dump(exclude=excluded):
                raise DraftValidationError(["既有草稿与属性工作流结果不一致"])
            return existing

    def _advance(self, task: ListingTask, target: TaskState) -> ListingTask:
        """以 CAS 保存一次合法状态迁移并清除上次可重试错误。"""
        updated = task.model_copy(
            update={
                "state": transition_task_state(task.state, target),
                "last_error": None,
            }
        )
        return self.task_repository.save(updated, expected_revision=task.revision)

    def _save_error(self, task: ListingTask, message: str) -> ListingTask:
        """在当前可恢复状态记录错误，不伪造状态进展。"""
        return self.task_repository.save(
            task.model_copy(update={"last_error": message}),
            expected_revision=task.revision,
        )
