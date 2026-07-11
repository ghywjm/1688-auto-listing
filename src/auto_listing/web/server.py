"""创建注入任务存储后的本地 FastAPI 应用。"""

from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from auto_listing.storage.job_store import JobStore
from auto_listing.web.ai_routes import AiWorkflowProtocol, create_ai_router
from auto_listing.web.draft_routes import DraftWorkflowProtocol, create_draft_router
from auto_listing.web.payload_routes import PayloadWorkflowProtocol, create_payload_router
from auto_listing.web.page_routes import create_page_router
from auto_listing.web.category_routes import (
    CategoryWorkflowProtocol,
    create_category_router,
)
from auto_listing.web.routes import create_api_router


def create_app(
    job_store: JobStore,
    category_workflow: CategoryWorkflowProtocol | None = None,
    ai_workflow: AiWorkflowProtocol | None = None,
    draft_workflow: DraftWorkflowProtocol | None = None,
    payload_workflow: PayloadWorkflowProtocol | None = None,
) -> FastAPI:
    """创建注入任务存储后的本地审核 FastAPI 应用。"""
    app = FastAPI(title="1688 商品自动上架准备工具")
    app.state.job_store = job_store
    app.state.category_workflow = category_workflow
    app.state.ai_workflow = ai_workflow
    app.state.draft_workflow = draft_workflow
    app.state.payload_workflow = payload_workflow
    app.include_router(create_api_router())
    app.include_router(create_category_router())
    app.include_router(create_ai_router())
    app.include_router(create_draft_router())
    app.include_router(create_payload_router())
    app.include_router(create_page_router())
    static_directory = Path(__file__).resolve().parents[1] / "static"
    app.mount("/static", StaticFiles(directory=static_directory), name="static")
    return app
