"""提供服务端渲染的本地商品草稿审核页面。"""

from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse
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

    @router.get("/jobs/{job_id}/images/{file_name}")
    def local_image(job_id: str, file_name: str, request: Request) -> FileResponse:
        """仅返回当前任务本地图片目录中的单个持久化图片。"""
        try:
            request.app.state.job_store.load(job_id)
        except (JobNotFoundError, InvalidJobIdError) as exc:
            raise HTTPException(status_code=404, detail="图片任务不存在") from exc
        if "/" in file_name or "\\" in file_name:
            raise HTTPException(status_code=404, detail="图片不存在")
        path = request.app.state.job_store.root / job_id / "images" / "original" / file_name
        if not path.is_file():
            raise HTTPException(status_code=404, detail="图片不存在")
        return FileResponse(path)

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
        local_groups = _load_local_groups(job_id, request)
        return templates.TemplateResponse(
            request=request,
            name="job_review.html",
            context={"job": job, "draft": draft, "local_groups": local_groups},
        )

    return router


def _load_local_groups(job_id: str, request: Request) -> dict[str, list[str]]:
    """读取可选本地图片映射，并转换为受限的审核图片路由。"""
    path = request.app.state.job_store.root / job_id / "images" / "local_groups.json"
    if not path.is_file():
        return {"main_images": [], "detail_images": [], "sku_images": []}
    try:
        import json

        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"main_images": [], "detail_images": [], "sku_images": []}
    result: dict[str, list[str]] = {}
    for key in ("main_images", "detail_images", "sku_images"):
        paths = value.get(key, []) if isinstance(value, dict) else []
        result[key] = [
            f"/jobs/{job_id}/images/{Path(item).name}"
            for item in paths
            if isinstance(item, str) and Path(item).parent.name == "original"
        ]
    return result
