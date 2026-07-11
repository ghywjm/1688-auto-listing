"""定义本地服务的健康检查和任务只读查询路由。"""

from fastapi import APIRouter, HTTPException, Request, status

from auto_listing.domain.errors import InvalidJobIdError, JobNotFoundError
from auto_listing.domain.models import JobRecord
from auto_listing.storage.job_store import JobStore


def _get_job_store(request: Request) -> JobStore:
    """从 FastAPI 应用状态中取得当前任务存储实例。"""
    return request.app.state.job_store


def create_api_router() -> APIRouter:
    """创建健康检查和任务查询路由集合。"""
    router = APIRouter()

    @router.get("/health")
    def health() -> dict[str, str]:
        """返回本地服务名称和可用状态。"""
        return {"status": "ok", "service": "1688-auto-listing"}

    @router.get("/api/jobs/{job_id}", response_model=JobRecord)
    def get_job(job_id: str, request: Request) -> JobRecord:
        """读取指定任务并转换领域异常为明确的 HTTP 状态。"""
        store = _get_job_store(request)
        try:
            return store.load(job_id)
        except InvalidJobIdError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(exc),
            ) from exc
        except JobNotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=str(exc),
            ) from exc

    return router
