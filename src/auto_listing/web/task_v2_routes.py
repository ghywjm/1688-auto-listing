"""提供 v2 任务生命周期和发布接口。"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol, Self

from fastapi import APIRouter, HTTPException, Query, Request, UploadFile, status
from pydantic import BaseModel, Field, ValidationError, model_validator

from auto_listing.application.ports import TaskRepository
from auto_listing.domain.errors import (
    AlibabaApiError,
    AlibabaResponseError,
    AssetValidationError,
    DraftNotFoundError,
    DraftValidationError,
    ExternalWorkflowError,
    InvalidJobIdError,
    InvalidStateTransitionError,
    RevisionConflictError,
    TaskAlreadyExistsError,
    TaskDeletionNotAllowedError,
    TaskNotFoundError,
    PayloadValidationError,
    PublishPreconditionError,
    PublishRejectedError,
    PublishUnknownError,
    SchemaStructureError,
    WorkflowInputError,
)
from auto_listing.domain.draft import DraftValidationIssue, IntelligentDetailPage, ProductDraft
from auto_listing.domain.payload import PayloadValidationIssue, PublishPayload
from auto_listing.domain.task import (
    ListingTask,
    TaskState,
    TaskStateEvent,
    manual_task_delete_block_reason,
)
from auto_listing.domain.workflow_attempts import WorkflowBranch
from auto_listing.orchestration.attribute_pipeline_service import AttributePipelineService
from auto_listing.orchestration.draft_assembly_workflow import DRAFT_ISSUES_PATH
from auto_listing.application.contracts import AttributeWorkflowInputV1
from auto_listing.services.task_cleanup_service import (
    TaskCleanupReport,
    TaskCleanupService,
)
from auto_listing.services.task_stop_service import TaskStopService
from auto_listing.services.workflow_execution_budget import WorkflowExecutionBudget
from auto_listing.services.workflow_progress_service import (
    WorkflowProgressReport,
    WorkflowProgressService,
)
from auto_listing.services.partial_draft_service import apply_partial_draft_edits
from auto_listing.storage.artifact_store import ArtifactStore
from auto_listing.storage.draft_store import DraftStore

DELETE_CONFIRMATION = "DELETE_EXPIRED_TASKS"


class SetTaskVideosRequest(BaseModel):
    """声明设置主图视频和介绍视频来源所需的输入。"""

    main_video_url: str | None = Field(default=None, min_length=1)
    main_video_local_path: str | None = Field(default=None, min_length=1)
    intro_video_url: str | None = Field(default=None, min_length=1)
    intro_video_local_path: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def require_single_source(self) -> Self:
        """拒绝每种视频同时提供两种来源。"""
        if self.main_video_url and self.main_video_local_path:
            raise ValueError("main_video_url 和 main_video_local_path 必须二选一")
        if self.intro_video_url and self.intro_video_local_path:
            raise ValueError("intro_video_url 和 intro_video_local_path 必须二选一")
        if not any(
            [
                self.main_video_url,
                self.main_video_local_path,
                self.intro_video_url,
                self.intro_video_local_path,
            ]
        ):
            raise ValueError("至少需要提供一个视频来源")
        return self


class SubmitIntelligentDetailRequest(BaseModel):
    """声明接收智能详情页编辑器PostMessage所需的输入。"""

    page_id: str = Field(min_length=1)
    recognise_id: str = Field(min_length=1)
    page_content: str = Field(min_length=1)


class DowngradeIntelligentDetailRequest(BaseModel):
    """声明智能详情页降级的可审计原因。"""

    reason: str = Field(min_length=1, max_length=1000)


class ImageOptimizationTargetRequest(BaseModel):
    """声明一个需要优化的图片槽位及其原因。"""

    slot: str = Field(min_length=1)
    reason_tags: list[str] = Field(default_factory=list)
    reason_text: str = ""
    reference_images: list[str] = Field(default_factory=list)


class SubmitImageOptimizationRequest(BaseModel):
    """声明提交图片优化请求所需的输入。"""

    targets: list[ImageOptimizationTargetRequest] = Field(min_length=1)


class DraftVideoWorkflowProtocol(Protocol):
    """声明 v2 路由需要的草稿视频来源写入能力。"""

    def set_videos(
        self,
        job_id: str,
        *,
        main_video_url: str | None,
        main_video_local_path: str | None,
        intro_video_url: str | None,
        intro_video_local_path: str | None,
    ) -> ProductDraft:
        """覆盖草稿视频来源并以乐观锁保存。"""
        ...


class IntelligentDetailProtocol(Protocol):
    """声明 v2 路由需要的智能详情页能力。"""

    def initialize_for_new_product(self, job_id: str) -> IntelligentDetailPage:
        """为新商品初始化智能详情页（生成recogniseId和获取编辑器URL）。"""
        ...

    def submit_content(
        self,
        job_id: str,
        page_id: str,
        recognise_id: str,
        page_content: str,
    ) -> ProductDraft:
        """接收编辑器PostMessage并更新草稿中的智能详情页内容。"""
        ...

    def downgrade(self, job_id: str, reason: str) -> ProductDraft:
        """记录降级原因并切换为传统图文详情。"""
        ...


class ImageOptimizationProtocol(Protocol):
    """声明 v2 路由需要的图片审核优化能力。"""

    def submit_optimization(
        self,
        job_id: str,
        targets: list,
    ) -> ProductDraft:
        """提交图片优化请求并标记目标槽位。"""
        ...

    def approve_images(self, job_id: str) -> ProductDraft:
        """审核通过，标记图片已确认。"""
        ...


class PayloadPreparationProtocol(Protocol):
    """声明 v2 路由需要的发布参数准备与读取能力。"""

    def prepare(self, task_id: str) -> PublishPayload:
        """生成并保存发布参数。"""
        ...

    def get_payload(self, task_id: str) -> PublishPayload:
        """读取已经生成的发布参数。"""
        ...

    def get_validation(self, task_id: str) -> list[PayloadValidationIssue]:
        """读取最近一次发布参数校验结果。"""
        ...


class PublishWorkflowProtocol(Protocol):
    """声明 v2 路由需要的正式发布能力。"""

    def publish(self, task_id: str, confirmation: str) -> dict[str, object]:
        """使用任务确认词正式发布。"""
        ...

    def publish_automatically(self, task_id: str) -> dict[str, object]:
        """根据任务策略执行自动发布。"""
        ...

    def reconcile(self, task_id: str) -> dict[str, object] | None:
        """核对发布中任务的持久化回执。"""
        ...


class DraftAssemblyProtocol(Protocol):
    """声明 V2 汇合路由需要的草稿组装动作。"""

    def assemble(
        self,
        job_id: str,
        *,
        operations_profile_id: str | None = None,
    ) -> ProductDraft:
        """汇合三路结果和运营配置。"""
        ...


class CreateTaskRequest(BaseModel):
    """声明创建新流水线任务所需的唯一输入。"""

    task_id: str = Field(pattern=r"^[A-Za-z0-9_-]+$")
    album_name: str | None = None
    auto_publish: bool = True


class TaskWithDraft(BaseModel):
    """任务详情响应模型，包含任务状态和草稿内容。"""

    task_id: str
    state: str
    revision: int
    created_at: str
    updated_at: str
    retention_until: str | None
    active_payload_sha256: str | None
    published_item_id: str | None
    product_url: str | None
    last_error: str | None
    album_name: str | None
    auto_publish: bool
    automation_failure_count: int
    automation_halted: bool
    session_id: str | None = None
    run_id: str | None = None
    workflows: dict[str, "WorkflowExecutionSummary"]
    draft: ProductDraft | None = None
    draft_issues: list[DraftValidationIssue] = Field(default_factory=list)


class WorkflowExecutionSummary(BaseModel):
    """返回一路远端工作流当前状态和严格三次执行预算。"""

    status: str
    remote_id: str | None = None
    attempts_used: int = Field(ge=0, le=3)
    remaining_attempts: int = Field(ge=0, le=3)
    max_attempts: int = Field(default=3, ge=3, le=3)
    last_error: str | None = None


class TaskListItem(BaseModel):
    """返回任务列表一行所需的服务端事实。"""

    task_id: str
    state: str
    revision: int
    created_at: str
    updated_at: str
    retention_until: str | None
    active_payload_sha256: str | None
    published_item_id: str | None
    product_url: str | None
    last_error: str | None
    album_name: str | None
    auto_publish: bool
    automation_failure_count: int
    automation_halted: bool
    session_id: str | None = None
    run_id: str | None = None
    workflows: dict[str, WorkflowExecutionSummary]
    can_delete: bool
    delete_block_reason: str | None


class TaskListResponse(BaseModel):
    """返回服务端筛选后的稳定分页任务列表。"""

    items: list[TaskListItem]
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
    total: int = Field(ge=0)
    total_pages: int = Field(ge=0)


class CleanupRequest(BaseModel):
    """声明默认预演且实际删除需要固定确认短语。"""

    dry_run: bool = True
    confirmation: str | None = None
    limit: int = Field(default=100, ge=1, le=1000)

    @model_validator(mode="after")
    def require_delete_confirmation(self) -> Self:
        """阻止误把预演请求变为不可逆删除。"""
        if not self.dry_run and self.confirmation != DELETE_CONFIRMATION:
            raise ValueError(f"实际清理必须提供 confirmation={DELETE_CONFIRMATION}")
        return self


class DeleteTaskRequest(BaseModel):
    """声明手动删除所需的精确任务确认值和列表 revision。"""

    confirmation: str = Field(min_length=1, max_length=200)
    expected_revision: int = Field(ge=0)


class StopTaskRequest(BaseModel):
    """声明停止任务所需的服务端 revision。"""

    expected_revision: int = Field(ge=0)


class DeleteTaskResponse(BaseModel):
    """返回已经完成本地删除的任务 ID。"""

    deleted_task_id: str


class PublishTaskRequest(BaseModel):
    """声明正式发布所需的任务绑定确认词。"""

    confirmation: str = Field(min_length=1, max_length=200)


class AssembleDraftRequest(BaseModel):
    """允许多款式任务显式选择运营 profile。"""

    operations_profile_id: str | None = Field(default=None, min_length=1)


class UpdatePartialDraftRequest(BaseModel):
    """声明结果汇合阶段人工修改部分草稿所需的内容。"""

    expected_revision: int = Field(ge=0)
    selected_title: str = ""
    attributes: dict[str, str] = Field(default_factory=dict)


def _task_repository(request: Request) -> TaskRepository:
    """取得 v2 任务仓储，未装配时明确返回服务不可用。"""
    repository = request.app.state.task_repository
    if repository is None:
        raise HTTPException(status_code=503, detail="v2 任务仓储尚未配置")
    return repository


def _cleanup_service(request: Request) -> TaskCleanupService:
    """取得任务清理服务，未装配时明确返回服务不可用。"""
    service = request.app.state.task_cleanup_service
    if service is None:
        raise HTTPException(status_code=503, detail="任务清理服务尚未配置")
    return service


def _task_stop_service(request: Request) -> TaskStopService:
    """取得任务停止服务。"""
    service = request.app.state.task_stop_service
    if service is None:
        raise HTTPException(status_code=503, detail="任务停止服务尚未配置")
    return service


def _attribute_pipeline(request: Request) -> AttributePipelineService:
    """取得属性流水线，未配置外部工作流时明确返回服务不可用。"""
    service = request.app.state.attribute_pipeline_service
    if service is None:
        raise HTTPException(status_code=503, detail="属性工作流尚未配置")
    return service


def _draft_assembly(request: Request) -> DraftAssemblyProtocol:
    """取得 V2 草稿汇合服务，未完整装配三路依赖时返回 503。"""
    service = request.app.state.draft_assembly_workflow
    if service is None:
        raise HTTPException(status_code=503, detail="V2 草稿汇合工作流尚未配置")
    return service


def _payload_workflow(request: Request) -> PayloadPreparationProtocol:
    """取得发布参数准备服务，未配置 1688 凭证时返回服务不可用。"""
    service = request.app.state.payload_workflow
    if service is None:
        raise HTTPException(status_code=503, detail="发布参数准备服务尚未配置")
    return service


def _draft_video_workflow(request: Request) -> DraftVideoWorkflowProtocol:
    """取得草稿视频来源写入服务，未配置 1688 凭证时返回服务不可用。"""
    service = request.app.state.draft_video_workflow
    if service is None:
        raise HTTPException(status_code=503, detail="草稿视频工作流尚未配置")
    return service


def _intelligent_detail_workflow(request: Request) -> IntelligentDetailProtocol:
    """取得智能详情页服务，未配置 1688 凭证时返回服务不可用。"""
    service = request.app.state.intelligent_detail_workflow
    if service is None:
        raise HTTPException(status_code=503, detail="智能详情页服务尚未配置")
    return service


def _image_optimization_workflow(request: Request) -> ImageOptimizationProtocol:
    """取得图片优化服务，未配置时返回服务不可用。"""
    service = request.app.state.image_optimization_workflow
    if service is None:
        raise HTTPException(status_code=503, detail="图片优化服务尚未配置")
    return service


def _publish_workflow(request: Request) -> PublishWorkflowProtocol:
    """取得正式发布服务，未配置 1688 凭证时返回服务不可用。"""
    service = request.app.state.publish_workflow
    if service is None:
        raise HTTPException(status_code=503, detail="正式发布服务尚未配置")
    return service


def _load_task(task_id: str, request: Request) -> ListingTask:
    """读取任务并转换为稳定 HTTP 错误。"""
    try:
        return _task_repository(request).load(task_id)
    except InvalidJobIdError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except TaskNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


def _execution_budget(request: Request) -> WorkflowExecutionBudget | None:
    """从正式输出目录创建只读聚合所需的执行预算服务。"""
    settings = request.app.state.settings
    output_dir = getattr(settings, "resolved_output_dir", None)
    if output_dir is None:
        return None
    return WorkflowExecutionBudget(ArtifactStore(Path(output_dir)))


def _workflow_progress_service(request: Request) -> WorkflowProgressService:
    """返回三路远程状态汇总服务。"""
    service = request.app.state.workflow_progress_service
    if service is None:
        raise HTTPException(status_code=503, detail="三路工作流刷新服务未配置")
    return service


def _refresh_workflow_progress(task_id: str, request: Request) -> WorkflowProgressReport:
    """通过后端协调器刷新，避免与后台轮询重复执行。"""
    coordinator = request.app.state.workflow_progress_coordinator
    if coordinator is not None:
        return coordinator.refresh_task(task_id)
    return _workflow_progress_service(request).refresh(task_id)


def _workflow_summaries(
    task_id: str,
    budget: WorkflowExecutionBudget | None,
) -> dict[str, WorkflowExecutionSummary]:
    """把三路持久化执行账本转换为前端可直接展示的摘要。"""
    summaries: dict[str, WorkflowExecutionSummary] = {}
    for branch in ("title", "images", "attributes"):
        typed_branch: WorkflowBranch = branch
        if budget is None:
            summaries[branch] = WorkflowExecutionSummary(
                status="NOT_STARTED",
                attempts_used=0,
                remaining_attempts=3,
            )
            continue
        try:
            ledger = budget.load(task_id, typed_branch)
        except (OSError, ValueError, ValidationError) as exc:
            summaries[branch] = WorkflowExecutionSummary(
                status="INVALID",
                attempts_used=0,
                remaining_attempts=0,
                last_error=f"执行账本无法读取：{exc}",
            )
            continue
        if not ledger.attempts:
            summaries[branch] = WorkflowExecutionSummary(
                status="NOT_STARTED",
                attempts_used=0,
                remaining_attempts=3,
            )
            continue
        latest = ledger.attempts[-1]
        summaries[branch] = WorkflowExecutionSummary(
            status=latest.status,
            remote_id=latest.remote_id,
            attempts_used=ledger.attempts_used,
            remaining_attempts=ledger.remaining_attempts,
            last_error=latest.error_message,
        )
    return summaries


def _merge_agent_workflow_summaries(
    request: Request,
    task_id: str,
    summaries: dict[str, WorkflowExecutionSummary],
) -> dict[str, WorkflowExecutionSummary]:
    """把代码化 Agent Run 的三路结果同步到任务详情和列表状态。"""
    session_repository = getattr(request.app.state, "agent_session_repository", None)
    if session_repository is None:
        return summaries
    try:
        session = session_repository.find_session_by_task_id(task_id)
    except (AttributeError, OSError, ValueError):
        return summaries
    if session is None:
        return summaries
    scheduler = getattr(request.app.state, "agent_run_scheduler", None)
    run_repository = getattr(scheduler, "session_repo", session_repository)
    try:
        run = run_repository.latest_agent_run(session.session_id)
    except (AttributeError, OSError, ValueError):
        return summaries
    if run is None:
        return summaries
    result_map = run.result if isinstance(run.result, dict) else {}
    result_keys = {"title": "title_result", "attributes": "attribute_result", "images": "image_result"}
    for branch, result_key in result_keys.items():
        result = result_map.get(result_key)
        current = summaries[branch]
        if isinstance(result, dict):
            execution = str(result.get("execution_status") or "")
            if execution:
                current = current.model_copy(update={"status": execution})
            if result.get("publishable") is True:
                current = current.model_copy(update={"status": "COMPLETED", "last_error": None})
            elif result.get("failure_reason"):
                current = current.model_copy(update={"last_error": result["failure_reason"]})
            summaries[branch] = current
    if run.status.value in {"PENDING", "RUNNING", "WAITING_EXTERNAL", "WAITING_USER"}:
        status = "WAITING_EXTERNAL" if run.status.value == "WAITING_EXTERNAL" else (
            "WAITING_USER" if run.status.value == "WAITING_USER" else "RUNNING"
        )
        for branch, result_key in result_keys.items():
            if result_map.get(result_key) is None and summaries[branch].status == "NOT_STARTED":
                summaries[branch] = summaries[branch].model_copy(update={"status": status})
    return summaries


def _agent_context(request: Request, task_id: str) -> tuple[str | None, str | None]:
    """返回任务关联的 Agent Session 与最近一次 Run，供历史工作台恢复上下文。"""
    session_repository = getattr(request.app.state, "agent_session_repository", None)
    if session_repository is None:
        return None, None
    try:
        session = session_repository.find_session_by_task_id(task_id)
    except (AttributeError, OSError, ValueError):
        return None, None
    if session is None:
        return None, None
    scheduler = getattr(request.app.state, "agent_run_scheduler", None)
    run_repository = getattr(scheduler, "session_repo", session_repository)
    try:
        run = run_repository.latest_agent_run(session.session_id)
    except (AttributeError, OSError, ValueError):
        run = None
    return session.session_id, run.run_id if run is not None else None


def _task_list_item(
    task: ListingTask,
    budget: WorkflowExecutionBudget | None,
    request: Request,
) -> TaskListItem:
    """把任务聚合转换成列表与详情共享的序列化字段。"""
    block_reason = manual_task_delete_block_reason(task.state)
    session_id, run_id = _agent_context(request, task.task_id)
    return TaskListItem(
        task_id=task.task_id,
        state=task.state.value,
        revision=task.revision,
        created_at=task.created_at.isoformat(),
        updated_at=task.updated_at.isoformat(),
        retention_until=task.retention_until.isoformat() if task.retention_until else None,
        active_payload_sha256=task.active_payload_sha256,
        published_item_id=task.published_item_id,
        product_url=_product_url(task.published_item_id),
        last_error=task.last_error,
        album_name=task.album_name,
        auto_publish=task.auto_publish,
        automation_failure_count=task.automation_failure_count,
        automation_halted=task.automation_halted,
        session_id=session_id,
        run_id=run_id,
        workflows=_merge_agent_workflow_summaries(
            request,
            task.task_id,
            _workflow_summaries(task.task_id, budget),
        ),
        can_delete=block_reason is None,
        delete_block_reason=block_reason,
    )


def _product_url(item_id: str | None) -> str | None:
    """根据已发布商品 ID 生成稳定的 1688 跳转地址。"""
    if not item_id:
        return None
    return f"https://detail.1688.com/offer/{item_id}.html"


def _read_payload(task_id: str, request: Request) -> PublishPayload:
    """读取任务已生成的最终发布参数。"""
    _load_task(task_id, request)
    try:
        return _payload_workflow(request).get_payload(task_id)
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=409,
            detail="发布参数尚未生成，请先调用 prepare-payload",
        ) from exc


def _read_validation(
    task_id: str,
    request: Request,
) -> list[PayloadValidationIssue]:
    """读取任务最近一次结构化发布参数校验结果。"""
    _load_task(task_id, request)
    return _payload_workflow(request).get_validation(task_id)


def _prepare_payload(task_id: str, request: Request) -> PublishPayload:
    """校验任务后生成发布参数，并返回结构化校验错误。"""
    _load_task(task_id, request)
    try:
        return _payload_workflow(request).prepare(task_id)
    except DraftNotFoundError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except AssetValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except PayloadValidationError as exc:
        detail = [
            issue.model_dump(mode="json") if isinstance(issue, BaseModel) else str(issue)
            for issue in exc.issues
        ]
        raise HTTPException(status_code=422, detail=detail) from exc


def create_task_v2_router() -> APIRouter:
    """创建新流水线任务、事件和生命周期维护接口。"""
    router = APIRouter(prefix="/api/v2")

    @router.post("/tasks", response_model=ListingTask, status_code=status.HTTP_201_CREATED)
    def create_task(value: CreateTaskRequest, request: Request) -> ListingTask:
        """创建带保留期限的新流水线任务。"""
        try:
            task = _task_repository(request).create(
                value.task_id,
                auto_publish=value.auto_publish,
            )
            # 如果提供了 album_name，立即更新任务
            if value.album_name:
                task.album_name = value.album_name
                task = _task_repository(request).save(task, expected_revision=0)
            return task
        except InvalidJobIdError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except TaskAlreadyExistsError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.get("/tasks", response_model=TaskListResponse)
    def list_tasks(
        request: Request,
        task_id: str | None = Query(default=None, max_length=200),
        state: TaskState | None = Query(default=None),
        page: int = Query(default=1, ge=1),
        page_size: int = Query(default=20, ge=1, le=100),
    ) -> TaskListResponse:
        """按任务 ID 和状态筛选服务端任务，并返回稳定分页结果。"""
        try:
            tasks, total = _task_repository(request).list_tasks(
                task_id_query=task_id,
                state=state,
                limit=page_size,
                offset=(page - 1) * page_size,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        budget = _execution_budget(request)
        return TaskListResponse(
            items=[_task_list_item(task, budget, request) for task in tasks],
            page=page,
            page_size=page_size,
            total=total,
            total_pages=(total + page_size - 1) // page_size,
        )

    @router.get("/tasks/{task_id}", response_model=TaskWithDraft)
    def get_task(task_id: str, request: Request) -> TaskWithDraft:
        """读取结构化任务当前状态，包含草稿内容（如果存在）。"""
        task = _load_task(task_id, request)

        # 尝试加载 draft 数据
        draft = None
        draft_issues: list[DraftValidationIssue] = []
        try:
            from auto_listing.storage.draft_store import DraftStore

            # 从 settings 获取 output 目录
            settings = request.app.state.settings
            if settings:
                output_dir = Path(settings.resolved_output_dir)
                draft_store = DraftStore(output_dir)
                draft = draft_store.load(task_id)
                issues_store = ArtifactStore(output_dir)
                if issues_store.exists(task_id, DRAFT_ISSUES_PATH):
                    raw_issues = issues_store.read_json(task_id, DRAFT_ISSUES_PATH)
                    if isinstance(raw_issues, list):
                        draft_issues = [DraftValidationIssue.model_validate(item) for item in raw_issues]
        except (DraftNotFoundError, FileNotFoundError, AttributeError):
            # draft 不存在是正常的（任务可能还在早期阶段）
            pass

        session_id, run_id = _agent_context(request, task.task_id)
        return TaskWithDraft(
            task_id=task.task_id,
            state=task.state.value,
            revision=task.revision,
            created_at=task.created_at.isoformat(),
            updated_at=task.updated_at.isoformat(),
            retention_until=task.retention_until.isoformat() if task.retention_until else None,
            active_payload_sha256=task.active_payload_sha256,
            published_item_id=task.published_item_id,
            product_url=_product_url(task.published_item_id),
            last_error=task.last_error,
            album_name=task.album_name,
            auto_publish=task.auto_publish,
            automation_failure_count=task.automation_failure_count,
            automation_halted=task.automation_halted,
            session_id=session_id,
            run_id=run_id,
            workflows=_merge_agent_workflow_summaries(
                request,
                task.task_id,
                _workflow_summaries(task.task_id, _execution_budget(request)),
            ),
            draft=draft,
            draft_issues=draft_issues,
        )

    @router.post(
        "/tasks/{task_id}/workflows/refresh-all",
        response_model=WorkflowProgressReport,
    )
    def refresh_all_workflows(task_id: str, request: Request) -> WorkflowProgressReport:
        """同步三路远程执行真实状态并推进顶层任务。"""
        try:
            return _refresh_workflow_progress(task_id, request)
        except TaskNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except RevisionConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.patch("/tasks/{task_id}/draft", response_model=ProductDraft)
    def update_partial_draft(
        task_id: str,
        value: UpdatePartialDraftRequest,
        request: Request,
    ) -> ProductDraft:
        """保存结果汇合阶段标题和普通属性的人工修改。"""
        task = _load_task(task_id, request)
        if task.state is not TaskState.RESULTS_READY:
            raise HTTPException(status_code=409, detail="只有结果汇合阶段可以编辑部分草稿")
        settings = getattr(request.app.state, "settings", None)
        output_dir = getattr(settings, "resolved_output_dir", None)
        if output_dir is None:
            raise HTTPException(status_code=503, detail="输出目录尚未配置")
        try:
            store = DraftStore(Path(output_dir))
            draft = store.load(task_id)
            if draft.confirmed:
                raise HTTPException(status_code=409, detail="草稿已经确认，不能编辑")
            if draft.revision != value.expected_revision:
                raise RevisionConflictError(
                    f"草稿 revision 已变化：期望 {value.expected_revision}，实际 {draft.revision}"
                )
            updated = apply_partial_draft_edits(
                draft,
                selected_title=value.selected_title,
                attributes=value.attributes,
            )
            saved = store.save(updated, expected_revision=value.expected_revision)
            ArtifactStore(Path(output_dir)).delete(task_id, DRAFT_ISSUES_PATH)
            return saved
        except HTTPException:
            raise
        except DraftNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except RevisionConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/tasks/{task_id}/stop", response_model=ListingTask)
    def stop_task(
        task_id: str,
        value: StopTaskRequest,
        request: Request,
    ) -> ListingTask:
        """持久停止三路工作流，阻止调度器和迟到请求再写入。"""
        try:
            return _task_stop_service(request).stop(
                task_id,
                expected_revision=value.expected_revision,
            )
        except InvalidJobIdError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except TaskNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except (InvalidStateTransitionError, RevisionConflictError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.delete("/tasks/{task_id}", response_model=DeleteTaskResponse)
    def delete_task(
        task_id: str,
        value: DeleteTaskRequest,
        request: Request,
    ) -> DeleteTaskResponse:
        """二次确认后删除静止未发布任务及其本地产物。"""
        if value.confirmation != task_id:
            raise HTTPException(status_code=422, detail="请输入完整任务 ID 以确认删除")
        try:
            _cleanup_service(request).delete_manual(
                task_id,
                expected_revision=value.expected_revision,
            )
        except InvalidJobIdError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except TaskNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except (RevisionConflictError, TaskDeletionNotAllowedError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return DeleteTaskResponse(deleted_task_id=task_id)

    @router.get("/tasks/{task_id}/events", response_model=list[TaskStateEvent])
    def list_task_events(task_id: str, request: Request) -> list[TaskStateEvent]:
        """按提交顺序读取任务状态审计事件。"""
        try:
            return _task_repository(request).list_state_events(task_id)
        except InvalidJobIdError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except TaskNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.post(
        "/tasks/{task_id}/attribute-workflow/run",
        response_model=ProductDraft,
    )
    def run_attribute_workflow(
        task_id: str,
        value: AttributeWorkflowInputV1,
        request: Request,
    ) -> ProductDraft:
        """运行或恢复属性工作流，并在严格校验后生成内部草稿。"""
        try:
            return _attribute_pipeline(request).run(task_id, value)
        except TaskNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except InvalidStateTransitionError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except DraftValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except ExternalWorkflowError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @router.post(
        "/tasks/{task_id}/assemble-draft",
        response_model=ProductDraft,
    )
    def assemble_draft(
        task_id: str,
        value: AssembleDraftRequest,
        request: Request,
    ) -> ProductDraft:
        """汇合标题、图片、属性和运营配置并执行上传前 Schema 预检。"""
        try:
            return _draft_assembly(request).assemble(
                task_id,
                operations_profile_id=value.operations_profile_id,
            )
        except TaskNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except InvalidStateTransitionError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except (DraftValidationError, WorkflowInputError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except (
            AlibabaApiError,
            AlibabaResponseError,
            ExternalWorkflowError,
            SchemaStructureError,
        ) as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @router.post(
        "/tasks/{task_id}/videos",
        response_model=ProductDraft,
    )
    def set_task_videos(
        task_id: str,
        value: SetTaskVideosRequest,
        request: Request,
    ) -> ProductDraft:
        """在草稿仍可编辑时设置主图视频和介绍视频来源（URL 或 inputs/ 相对路径二选一）。"""
        try:
            return _draft_video_workflow(request).set_videos(
                task_id,
                main_video_url=value.main_video_url,
                main_video_local_path=value.main_video_local_path,
                intro_video_url=value.intro_video_url,
                intro_video_local_path=value.intro_video_local_path,
            )
        except TaskNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except DraftNotFoundError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except InvalidStateTransitionError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.post(
        "/tasks/{task_id}/intelligent-detail/init",
        response_model=IntelligentDetailPage,
    )
    def init_intelligent_detail(
        task_id: str,
        request: Request,
    ) -> IntelligentDetailPage:
        """为新商品初始化智能详情页（生成recogniseId并获取编辑器URL）。"""
        try:
            return _intelligent_detail_workflow(request).initialize_for_new_product(task_id)
        except TaskNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except DraftNotFoundError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except (AlibabaApiError, AlibabaResponseError) as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @router.post(
        "/tasks/{task_id}/intelligent-detail/submit",
        response_model=ProductDraft,
    )
    def submit_intelligent_detail(
        task_id: str,
        value: SubmitIntelligentDetailRequest,
        request: Request,
    ) -> ProductDraft:
        """接收智能详情页编辑器PostMessage并更新草稿内容。"""
        try:
            return _intelligent_detail_workflow(request).submit_content(
                task_id,
                value.page_id,
                value.recognise_id,
                value.page_content,
            )
        except TaskNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except DraftNotFoundError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except InvalidStateTransitionError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.post(
        "/tasks/{task_id}/intelligent-detail/downgrade",
        response_model=ProductDraft,
    )
    def downgrade_intelligent_detail(
        task_id: str,
        value: DowngradeIntelligentDetailRequest,
        request: Request,
    ) -> ProductDraft:
        """将智能详情显式降级为传统图文详情，不阻断后续发布。"""
        try:
            return _intelligent_detail_workflow(request).downgrade(task_id, value.reason)
        except TaskNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except DraftNotFoundError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except InvalidStateTransitionError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.post(
        "/tasks/{task_id}/images/optimize",
        response_model=ProductDraft,
    )
    def submit_image_optimization(
        task_id: str,
        value: SubmitImageOptimizationRequest,
        request: Request,
    ) -> ProductDraft:
        """提交图片优化请求，标记需要重新生成的槽位。"""
        try:
            from auto_listing.domain.draft import ImageOptimizationTarget

            targets = [
                ImageOptimizationTarget(
                    slot=t.slot,
                    reason_tags=t.reason_tags,
                    reason_text=t.reason_text,
                    reference_images=t.reference_images,
                )
                for t in value.targets
            ]
            return _image_optimization_workflow(request).submit_optimization(
                task_id,
                targets,
            )
        except TaskNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except DraftNotFoundError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post(
        "/tasks/{task_id}/images/approve",
        response_model=ProductDraft,
    )
    def approve_images(
        task_id: str,
        request: Request,
    ) -> ProductDraft:
        """审核通过，标记图片已确认可进入下一阶段。"""
        try:
            return _image_optimization_workflow(request).approve_images(task_id)
        except TaskNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except DraftNotFoundError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.post(
        "/tasks/{task_id}/images/upload-reference",
        response_model=dict[str, str],
    )
    async def upload_reference_image(
        task_id: str,
        file: UploadFile,
        request: Request,
    ) -> dict[str, str]:
        """上传图片优化的参考图到临时目录。"""
        from pathlib import Path
        import uuid

        try:
            # 验证任务存在
            _task_repository(request).load(task_id)

            # 创建临时目录
            settings = request.app.state.settings
            if settings is None:
                raise HTTPException(status_code=503, detail="服务配置未初始化")

            temp_dir = Path(settings.resolved_output_dir) / task_id / "temp_references"
            temp_dir.mkdir(parents=True, exist_ok=True)

            # 生成唯一文件名
            file_ext = Path(file.filename or "image.jpg").suffix
            unique_filename = f"{uuid.uuid4().hex}{file_ext}"
            file_path = temp_dir / unique_filename

            # 保存文件
            content = await file.read()
            with file_path.open("wb") as f:
                f.write(content)

            # 返回相对路径（可以被后续流程访问）
            relative_path = f"{task_id}/temp_references/{unique_filename}"
            return {"url": relative_path, "filename": unique_filename}
        except TaskNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"文件上传失败: {str(exc)}") from exc

    @router.post(
        "/tasks/{task_id}/prepare-payload",
        response_model=PublishPayload,
    )
    def prepare_payload(task_id: str, request: Request) -> PublishPayload:
        """使用临时图片工作区生成并保存最终发布参数。"""
        return _prepare_payload(task_id, request)

    @router.get(
        "/tasks/{task_id}/payload",
        response_model=PublishPayload,
    )
    def get_payload(task_id: str, request: Request) -> PublishPayload:
        """读取已经生成且持久化的最终发布参数。"""
        return _read_payload(task_id, request)

    @router.get(
        "/tasks/{task_id}/validation",
        response_model=list[PayloadValidationIssue],
    )
    def get_validation(
        task_id: str,
        request: Request,
    ) -> list[PayloadValidationIssue]:
        """读取最近一次最终发布参数校验的结构化结果。"""
        return _read_validation(task_id, request)

    @router.post("/tasks/{task_id}/publish", response_model=dict[str, object])
    def publish_task(
        task_id: str,
        value: PublishTaskRequest,
        request: Request,
    ) -> dict[str, object]:
        """在确认词匹配后执行一次具备未知结果保护的正式发布。"""
        try:
            return _publish_workflow(request).publish(task_id, value.confirmation)
        except TaskNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except PublishPreconditionError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except PublishRejectedError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except PublishUnknownError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.post("/maintenance/cleanup", response_model=TaskCleanupReport)
    def cleanup_tasks(value: CleanupRequest, request: Request) -> TaskCleanupReport:
        """预演或显式确认后清理过期任务。"""
        return _cleanup_service(request).run(dry_run=value.dry_run, limit=value.limit)

    return router


def create_task_compatibility_router() -> APIRouter:
    """创建仅委托给 v2 服务的旧任务与 Payload 路径别名。"""
    router = APIRouter()

    @router.get(
        "/api/jobs/{job_id}",
        response_model=ListingTask,
        deprecated=True,
    )
    def get_legacy_task(job_id: str, request: Request) -> ListingTask:
        """通过旧路径读取当前 v2 任务结构。"""
        return _load_task(job_id, request)

    @router.post(
        "/api/jobs/{job_id}/prepare-payload",
        response_model=PublishPayload,
        deprecated=True,
    )
    def prepare_legacy_payload(
        job_id: str,
        request: Request,
    ) -> PublishPayload:
        """通过旧路径调用当前 v2 发布参数准备流程。"""
        return _prepare_payload(job_id, request)

    @router.get(
        "/api/jobs/{job_id}/payload",
        response_model=PublishPayload,
        deprecated=True,
    )
    def get_legacy_payload(job_id: str, request: Request) -> PublishPayload:
        """通过旧路径读取当前 v2 发布参数。"""
        return _read_payload(job_id, request)

    @router.get(
        "/api/jobs/{job_id}/validation",
        response_model=list[PayloadValidationIssue],
        deprecated=True,
    )
    def get_legacy_validation(
        job_id: str,
        request: Request,
    ) -> list[PayloadValidationIssue]:
        """通过旧路径读取当前 v2 校验结果。"""
        return _read_validation(job_id, request)

    return router
