"""提供 v2 任务生命周期和发布接口。"""

from __future__ import annotations

from typing import Protocol, Self

from fastapi import APIRouter, HTTPException, Request, UploadFile, status
from pydantic import BaseModel, Field, model_validator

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
    TaskAlreadyExistsError,
    TaskNotFoundError,
    PayloadValidationError,
    PublishPreconditionError,
    PublishRejectedError,
    PublishUnknownError,
    SchemaStructureError,
    WorkflowInputError,
)
from auto_listing.domain.draft import IntelligentDetailPage, ProductDraft
from auto_listing.domain.payload import PayloadValidationIssue, PublishPayload
from auto_listing.domain.task import ListingTask, TaskStateEvent
from auto_listing.orchestration.attribute_pipeline_service import AttributePipelineService
from auto_listing.application.contracts import AttributeWorkflowInputV1
from auto_listing.services.task_cleanup_service import (
    TaskCleanupReport,
    TaskCleanupService,
)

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
        if not any([self.main_video_url, self.main_video_local_path,
                    self.intro_video_url, self.intro_video_local_path]):
            raise ValueError("至少需要提供一个视频来源")
        return self


class SubmitIntelligentDetailRequest(BaseModel):
    """声明接收智能详情页编辑器PostMessage所需的输入。"""

    page_id: str = Field(min_length=1)
    recognise_id: str = Field(min_length=1)
    page_content: str = Field(min_length=1)


class ImageOptimizationTargetRequest(BaseModel):
    """声明一个需要优化的图片槽位及其原因。"""

    slot: str = Field(min_length=1)
    reason_tags: list[str] = Field(default_factory=list)
    reason_text: str = ""
    reference_images: list[str] = Field(default_factory=list)


class SubmitImageOptimizationRequest(BaseModel):
    """声明提交图片优化请求所需的输入。"""

    targets: list[ImageOptimizationTargetRequest] = Field(min_items=1)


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
    last_error: str | None
    album_name: str | None
    draft: ProductDraft | None = None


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


class PublishTaskRequest(BaseModel):
    """声明正式发布所需的任务绑定确认词。"""

    confirmation: str = Field(min_length=1, max_length=200)


class AssembleDraftRequest(BaseModel):
    """允许多款式任务显式选择运营 profile。"""

    operations_profile_id: str | None = Field(default=None, min_length=1)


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
            task = _task_repository(request).create(value.task_id)
            # 如果提供了 album_name，立即更新任务
            if value.album_name:
                task.album_name = value.album_name
                task = _task_repository(request).save(task, expected_revision=0)
            return task
        except InvalidJobIdError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except TaskAlreadyExistsError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.get("/tasks/{task_id}", response_model=TaskWithDraft)
    def get_task(task_id: str, request: Request) -> TaskWithDraft:
        """读取结构化任务当前状态，包含草稿内容（如果存在）。"""
        task = _load_task(task_id, request)

        # 尝试加载 draft 数据
        draft = None
        try:
            from pathlib import Path
            from auto_listing.storage.draft_store import DraftStore
            # 从 settings 获取 output 目录
            settings = request.app.state.settings
            if settings:
                output_dir = Path(settings.resolved_output_dir)
                draft_store = DraftStore(output_dir)
                draft = draft_store.load(task_id)
        except (DraftNotFoundError, FileNotFoundError, AttributeError):
            # draft 不存在是正常的（任务可能还在早期阶段）
            pass

        return TaskWithDraft(
            task_id=task.task_id,
            state=task.state.value,
            revision=task.revision,
            created_at=task.created_at.isoformat(),
            updated_at=task.updated_at.isoformat(),
            retention_until=task.retention_until.isoformat() if task.retention_until else None,
            active_payload_sha256=task.active_payload_sha256,
            published_item_id=task.published_item_id,
            last_error=task.last_error,
            album_name=task.album_name,
            draft=draft,
        )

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
