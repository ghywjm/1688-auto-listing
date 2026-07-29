"""定义本地服务的健康检查路由。"""

from fastapi import APIRouter


def create_api_router() -> APIRouter:
    """创建健康检查路由集合。"""
    router = APIRouter()

    @router.get("/health")
    def health() -> dict[str, str]:
        """返回本地服务名称和可用状态。"""
        return {"status": "ok", "service": "1688-auto-listing"}

    return router
