"""创建注入任务存储后的本地 FastAPI 应用。"""

from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from auto_listing.storage.job_store import JobStore
from auto_listing.application.ports import TaskRepository
from auto_listing.services.task_cleanup_service import TaskCleanupService
from auto_listing.orchestration.attribute_pipeline_service import AttributePipelineService
from auto_listing.web.ai_routes import AiWorkflowProtocol, create_ai_router
from auto_listing.web.draft_routes import DraftWorkflowProtocol, create_draft_router
from auto_listing.web.payload_routes import PayloadWorkflowProtocol, create_payload_router
from auto_listing.web.page_routes import create_page_router
from auto_listing.web.category_routes import (
    CategoryWorkflowProtocol,
    create_category_router,
)
from auto_listing.web.routes import create_api_router
from auto_listing.web.security import ApiKeyMiddleware, SecurityHeadersMiddleware
from auto_listing.web.task_v2_routes import create_task_v2_router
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


def create_app(
    job_store: JobStore,
    category_workflow: CategoryWorkflowProtocol | None = None,
    ai_workflow: AiWorkflowProtocol | None = None,
    draft_workflow: DraftWorkflowProtocol | None = None,
    payload_workflow: PayloadWorkflowProtocol | None = None,
    workflow_category_service: WorkflowCategoryServiceProtocol | None = None,
    workflow_jushuitan_sku_service: WorkflowJushuitanSkuServiceProtocol | None = None,
    workflow_logistics_service: WorkflowLogisticsServiceProtocol | None = None,
    task_repository: TaskRepository | None = None,
    task_cleanup_service: TaskCleanupService | None = None,
    attribute_pipeline_service: AttributePipelineService | None = None,
    api_key: str | None = None,
    max_request_body_bytes: int = 2 * 1024 * 1024,
) -> FastAPI:
    """创建注入任务存储后的本地审核 FastAPI 应用。"""
    app = FastAPI(
        title="1688 商品自动上架准备工具",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.job_store = job_store
    app.state.category_workflow = category_workflow
    app.state.ai_workflow = ai_workflow
    app.state.draft_workflow = draft_workflow
    app.state.payload_workflow = payload_workflow
    app.state.workflow_category_service = workflow_category_service
    app.state.workflow_jushuitan_sku_service = workflow_jushuitan_sku_service
    app.state.workflow_logistics_service = workflow_logistics_service
    app.state.task_repository = task_repository
    app.state.task_cleanup_service = task_cleanup_service
    app.state.attribute_pipeline_service = attribute_pipeline_service
    app.include_router(create_api_router())
    app.include_router(create_category_router())
    app.include_router(create_ai_router())
    app.include_router(create_draft_router())
    app.include_router(create_payload_router())
    app.include_router(create_page_router())
    app.include_router(create_workflow_router())
    app.include_router(create_jushuitan_workflow_router())
    app.include_router(create_logistics_workflow_router())
    app.include_router(create_task_v2_router())
    static_directory = Path(__file__).resolve().parents[1] / "static"
    app.mount("/static", StaticFiles(directory=static_directory), name="static")
    app.add_middleware(SecurityHeadersMiddleware)
    if api_key:
        app.add_middleware(
            ApiKeyMiddleware,
            api_key=api_key,
            max_request_body_bytes=max_request_body_bytes,
        )
    return app
