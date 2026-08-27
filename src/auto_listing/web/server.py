"""创建暴露 v2、核心兼容路径和外部工作流接口的 FastAPI 应用。"""

from contextlib import asynccontextmanager

from fastapi import FastAPI

from auto_listing.application.ports import TaskRepository
from auto_listing.config import DEFAULT_MAX_REQUEST_BODY_BYTES
from auto_listing.orchestration.attribute_pipeline_service import AttributePipelineService
from auto_listing.services.task_cleanup_service import TaskCleanupService
from auto_listing.services.task_stop_service import TaskStopService
from auto_listing.services.workflow_progress_service import WorkflowProgressService
from auto_listing.services.workflow_progress_coordinator import WorkflowProgressCoordinator
from auto_listing.web.ai_routes import AiWorkflowProtocol, create_ai_router
from auto_listing.web.attribute_workflow_routes import (
    AttributeAiWorkflowProtocol,
    create_attribute_workflow_router,
)
from auto_listing.web.directory_ai_routes import (
    DirectoryAiWorkflowProtocol,
    create_directory_ai_router,
)
from auto_listing.web.routes import create_api_router
from auto_listing.web.security import ApiKeyMiddleware, SecurityHeadersMiddleware
from auto_listing.web.task_v2_routes import (
    DraftAssemblyProtocol,
    DraftVideoWorkflowProtocol,
    ImageOptimizationProtocol,
    IntelligentDetailProtocol,
    PayloadPreparationProtocol,
    PublishWorkflowProtocol,
    create_task_compatibility_router,
    create_task_v2_router,
)
from auto_listing.web.workflow_routes import (
    WorkflowCategoryServiceProtocol,
    create_workflow_router,
)
from auto_listing.web.jushuitan_routes import (
    WorkflowJushuitanSkuServiceProtocol,
    create_jushuitan_workflow_router,
)
from auto_listing.web.logistics_routes import (
    WorkflowLogisticsServiceProtocol,
    create_logistics_workflow_router,
)
from auto_listing.web.operations_config_routes import create_operations_config_router
from auto_listing.web.full_pipeline_routes import create_full_pipeline_router
from auto_listing.web.input_upload_routes import create_input_upload_router
from auto_listing.web.shop_routes import create_shop_router
from auto_listing.web.oauth_routes import create_oauth_router
from auto_listing.web.customization_routes import create_customization_router


def create_app(
    *,
    task_repository: TaskRepository,
    ai_workflow: AiWorkflowProtocol | None = None,
    attribute_ai_workflow: AttributeAiWorkflowProtocol | None = None,
    directory_ai_workflow: DirectoryAiWorkflowProtocol | None = None,
    payload_workflow: PayloadPreparationProtocol | None = None,
    publish_workflow: PublishWorkflowProtocol | None = None,
    workflow_category_service: WorkflowCategoryServiceProtocol | None = None,
    workflow_jushuitan_sku_service: WorkflowJushuitanSkuServiceProtocol | None = None,
    workflow_logistics_service: WorkflowLogisticsServiceProtocol | None = None,
    workflow_customization_service: object | None = None,
    task_cleanup_service: TaskCleanupService | None = None,
    attribute_pipeline_service: AttributePipelineService | None = None,
    draft_assembly_workflow: DraftAssemblyProtocol | None = None,
    draft_video_workflow: DraftVideoWorkflowProtocol | None = None,
    intelligent_detail_workflow: IntelligentDetailProtocol | None = None,
    image_optimization_workflow: ImageOptimizationProtocol | None = None,
    shop_credential_manager: object | None = None,
    settings: object | None = None,
    api_key: str | None = None,
    max_request_body_bytes: int = DEFAULT_MAX_REQUEST_BODY_BYTES,
) -> FastAPI:
    """创建注入 v2 任务仓储、兼容路由和工作流依赖的 API 服务。"""

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        """随 Web 应用生命周期启停后端工作流协调器。"""
        coordinator = application.state.workflow_progress_coordinator
        if coordinator is not None:
            coordinator.start()
        try:
            yield
        finally:
            if coordinator is not None:
                coordinator.stop()

    app = FastAPI(
        title="1688 商品自动上架准备工具",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    app.state.payload_workflow = payload_workflow
    app.state.ai_workflow = ai_workflow
    app.state.attribute_ai_workflow = attribute_ai_workflow
    app.state.workflow_progress_service = (
        WorkflowProgressService(
            task_repository,
            ai_workflow,
            attribute_ai_workflow,
            title_retry=directory_ai_workflow,
            attribute_retry=directory_ai_workflow,
        )
        if ai_workflow is not None and attribute_ai_workflow is not None
        else None
    )
    poll_interval = float(getattr(settings, "workflow_poll_interval_seconds", 10.0))
    app.state.workflow_progress_coordinator = (
        WorkflowProgressCoordinator(
            task_repository,
            app.state.workflow_progress_service,
            directory_workflow=directory_ai_workflow,
            draft_assembly=draft_assembly_workflow,
            payload_workflow=payload_workflow,
            publish_workflow=publish_workflow,
            interval_seconds=poll_interval,
        )
        if app.state.workflow_progress_service is not None
        else None
    )
    app.state.directory_ai_workflow = directory_ai_workflow
    app.state.publish_workflow = publish_workflow
    app.state.workflow_category_service = workflow_category_service
    app.state.workflow_jushuitan_sku_service = workflow_jushuitan_sku_service
    app.state.workflow_logistics_service = workflow_logistics_service
    app.state.workflow_customization_service = workflow_customization_service
    app.state.task_repository = task_repository
    app.state.task_cleanup_service = task_cleanup_service
    app.state.task_stop_service = TaskStopService(task_repository)
    app.state.attribute_pipeline_service = attribute_pipeline_service
    app.state.draft_assembly_workflow = draft_assembly_workflow
    app.state.draft_video_workflow = draft_video_workflow
    app.state.intelligent_detail_workflow = intelligent_detail_workflow
    app.state.image_optimization_workflow = image_optimization_workflow
    app.state.shop_credential_manager = shop_credential_manager
    app.state.settings = settings
    app.include_router(create_api_router())
    app.include_router(create_ai_router())
    app.include_router(create_attribute_workflow_router())
    app.include_router(create_directory_ai_router())
    app.include_router(create_workflow_router())
    app.include_router(create_jushuitan_workflow_router())
    app.include_router(create_logistics_workflow_router())
    app.include_router(create_customization_router())
    app.include_router(create_task_compatibility_router())
    app.include_router(create_task_v2_router())
    app.include_router(create_operations_config_router())
    app.include_router(create_full_pipeline_router())
    app.include_router(create_input_upload_router())
    app.include_router(create_shop_router())
    app.include_router(create_oauth_router())

    app.add_middleware(SecurityHeadersMiddleware)
    if api_key:
        app.add_middleware(
            ApiKeyMiddleware,
            api_key=api_key,
            max_request_body_bytes=max_request_body_bytes,
        )
    return app
