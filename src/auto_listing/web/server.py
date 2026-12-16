"""创建只暴露 Agent 主链、v2 任务和业务支撑接口的 FastAPI 应用。"""

from contextlib import asynccontextmanager, suppress
import asyncio

from fastapi import Depends, FastAPI

from auto_listing.application.ports import TaskRepository
from auto_listing.config import DEFAULT_MAX_REQUEST_BODY_BYTES
from auto_listing.services.task_cleanup_service import TaskCleanupService
from auto_listing.services.task_commit_service import TaskCommitService
from auto_listing.services.agent_run_scheduler import AgentRunScheduler
from auto_listing.services.task_stop_service import TaskStopService
from auto_listing.services.agent_session_command_service import (
    AgentSessionCommandService,
)
from auto_listing.services.session_assistant_service import SessionAssistantService
from auto_listing.services.capability_state_service import CapabilityStateService
from auto_listing.web.routes import create_api_router
from auto_listing.web.security import ApiKeyMiddleware, SecurityHeadersMiddleware
from auto_listing.web.task_v2_routes import (
    DraftAssemblyProtocol,
    DraftVideoWorkflowProtocol,
    IntelligentDetailProtocol,
    PayloadPreparationProtocol,
    PublishWorkflowProtocol,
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
from auto_listing.web.shop_routes import create_shop_router
from auto_listing.web.listing_shop_routes import create_listing_shop_router
from auto_listing.web.shop_scope import require_image_shop, require_shop
from auto_listing.web.oauth_routes import create_oauth_router
from auto_listing.web.customization_routes import create_customization_router
from auto_listing.web.agent_routes import router as agent_router
from auto_listing.web.listing_review_routes import create_listing_review_router
from auto_listing.web.image_generation_routes import create_image_generation_router
from auto_listing.storage.session_asset_store import SessionAssetStore
from auto_listing.storage.artifact_store import ArtifactStore
from auto_listing.storage.image_generation_repository import ImageGenerationRepository
from auto_listing.application.ports import AgentSessionRepository


def create_app(
    *,
    task_repository: TaskRepository,
    payload_workflow: PayloadPreparationProtocol | None = None,
    publish_workflow: PublishWorkflowProtocol | None = None,
    workflow_category_service: WorkflowCategoryServiceProtocol | None = None,
    workflow_jushuitan_sku_service: WorkflowJushuitanSkuServiceProtocol | None = None,
    workflow_logistics_service: WorkflowLogisticsServiceProtocol | None = None,
    workflow_customization_service: object | None = None,
    task_cleanup_service: TaskCleanupService | None = None,
    draft_assembly_workflow: DraftAssemblyProtocol | None = None,
    draft_video_workflow: DraftVideoWorkflowProtocol | None = None,
    intelligent_detail_workflow: IntelligentDetailProtocol | None = None,
    shop_credential_manager: object | None = None,
    listing_shop_service=None,
    shop_accounts=None,
    shop_runtime_factory=None,
    settings: object | None = None,
    api_key: str | None = None,
    max_request_body_bytes: int = DEFAULT_MAX_REQUEST_BODY_BYTES,
    agent_session_repository: AgentSessionRepository | None = None,
    session_asset_store: SessionAssetStore | None = None,
    task_commit_service: TaskCommitService | None = None,
    agent_run_scheduler: AgentRunScheduler | None = None,
    agent_session_command_service: AgentSessionCommandService | None = None,
    session_assistant_service: SessionAssistantService | None = None,
    capability_state_service: CapabilityStateService | None = None,
    listing_review_service=None,
    image_generation_repository: ImageGenerationRepository | None = None,
    image_generation_service=None,
) -> FastAPI:
    """创建只暴露 Agent 主链、任务读取和业务支撑接口的 API 服务。"""

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        """恢复提交意图和主 Agent run；业务推进由主图决定。"""
        commit_service = application.state.task_commit_service
        scheduler = application.state.agent_run_scheduler
        image_service = application.state.image_generation_service
        image_worker = (
            asyncio.create_task(image_service.run()) if image_service is not None else None
        )
        if commit_service is not None:
            await commit_service.recover_pending_intents()
        if scheduler is not None:
            await scheduler.recover_runs()
        feishu_intake = getattr(application.state, "feishu_intake_service", None)
        feishu_worker = asyncio.create_task(feishu_intake.run()) if feishu_intake else None
        try:
            yield
        finally:
            if feishu_worker is not None:
                feishu_worker.cancel()
                with suppress(asyncio.CancelledError):
                    await feishu_worker
            if image_worker is not None:
                image_service.shutdown()
                await image_worker

    app = FastAPI(
        title="1688 商品自动上架准备工具",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    app.state.payload_workflow = payload_workflow
    app.state.listing_review_service = listing_review_service
    app.state.image_generation_repository = image_generation_repository or getattr(
        image_generation_service, "repository", None
    )
    app.state.image_generation_service = image_generation_service
    app.state.publish_workflow = publish_workflow
    app.state.workflow_category_service = workflow_category_service
    app.state.workflow_jushuitan_sku_service = workflow_jushuitan_sku_service
    app.state.workflow_logistics_service = workflow_logistics_service
    app.state.workflow_customization_service = workflow_customization_service
    app.state.task_repository = task_repository
    app.state.task_cleanup_service = task_cleanup_service
    task_stop_service = TaskStopService(task_repository, image_generation_service)
    app.state.task_stop_service = task_stop_service
    app.state.draft_assembly_workflow = draft_assembly_workflow
    app.state.draft_video_workflow = draft_video_workflow
    app.state.intelligent_detail_workflow = intelligent_detail_workflow
    app.state.shop_credential_manager = shop_credential_manager
    app.state.listing_shop_service = listing_shop_service
    app.state.shop_accounts = shop_accounts
    app.state.shop_runtime_factory = shop_runtime_factory
    app.state.settings = settings
    app.state.agent_session_repository = agent_session_repository
    app.state.session_asset_store = session_asset_store
    app.state.task_commit_service = task_commit_service
    app.state.agent_run_scheduler = agent_run_scheduler
    if capability_state_service is None and agent_session_repository is not None:
        output_dir = getattr(settings, "resolved_output_dir", None)
        capability_state_service = CapabilityStateService(
            session_repo=agent_session_repository,
            artifact_store=ArtifactStore(output_dir) if output_dir is not None else None,
        )
    app.state.capability_state_service = capability_state_service
    if agent_session_command_service is None and agent_session_repository is not None:
        agent_session_command_service = AgentSessionCommandService(
            session_repo=agent_session_repository,
            task_commit_service=task_commit_service,
            agent_run_scheduler=agent_run_scheduler,
            task_stop_service=task_stop_service,
            listing_review_service=listing_review_service,
            available_actions_provider=(
                capability_state_service.available_actions
                if capability_state_service is not None
                else None
            ),
        )
    app.state.agent_session_command_service = agent_session_command_service
    app.state.session_assistant_service = session_assistant_service
    app.include_router(create_api_router())
    shop_scope = [Depends(require_shop)]
    app.include_router(create_workflow_router(), dependencies=shop_scope)
    app.include_router(create_jushuitan_workflow_router(), dependencies=shop_scope)
    app.include_router(create_logistics_workflow_router(), dependencies=shop_scope)
    app.include_router(create_customization_router(), dependencies=shop_scope)
    app.include_router(create_task_v2_router())
    app.include_router(create_operations_config_router())
    app.include_router(create_shop_router())
    if listing_shop_service is not None:
        app.include_router(create_listing_shop_router())
    app.include_router(create_oauth_router())
    app.include_router(agent_router)  # Agent API routes
    app.include_router(create_listing_review_router(), dependencies=shop_scope)
    app.include_router(create_image_generation_router(), dependencies=[Depends(require_image_shop)])

    app.add_middleware(SecurityHeadersMiddleware)
    if api_key:
        app.add_middleware(
            ApiKeyMiddleware,
            api_key=api_key,
            max_request_body_bytes=max_request_body_bytes,
        )
    return app
