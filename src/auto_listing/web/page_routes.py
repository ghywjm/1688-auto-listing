"""提供服务端渲染的本地商品草稿审核页面。"""

from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from auto_listing.domain.errors import (
    DraftNotFoundError,
    InvalidJobIdError,
    JobNotFoundError,
)


TEMPLATE_DIRECTORY = Path(__file__).resolve().parents[1] / "templates"
templates = Jinja2Templates(directory=TEMPLATE_DIRECTORY)


def create_page_router() -> APIRouter:
    """创建单个任务的本地审核页面路由。"""
    router = APIRouter()

    @router.get("/jobs/{job_id}", response_class=HTMLResponse)
    def review_job(job_id: str, request: Request) -> HTMLResponse:
        """初始化并展示任务草稿，任务不存在时返回 404。"""
        try:
            job = request.app.state.job_store.load(job_id)
            workflow = request.app.state.draft_workflow
            if workflow is None:
                raise HTTPException(status_code=503, detail="商品草稿工作流尚未配置")
            draft = workflow.initialize(job_id)
        except (JobNotFoundError, DraftNotFoundError) as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except InvalidJobIdError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return templates.TemplateResponse(
            request=request,
            name="job_review.html",
            context={"job": job, "draft": draft},
        )

    return router
