"""提供给属性工作流调用的 1688 定制服务查询接口。"""
from typing import Protocol
from fastapi import APIRouter, HTTPException, Request, status
from auto_listing.web.shop_scope import shop_runtime
from pydantic import BaseModel, Field
from auto_listing.domain.customization import CustomServiceQueryResult
from auto_listing.services.customization_service import extract_category_path, normalize_custom_query

class CustomizationGateway(Protocol):
    """声明定制服务查询路由所需的最小网关能力。"""

    def get_schema(self, category_id: int, scene: str) -> dict[str, object]:
        """获取指定类目的实时发布 Schema。"""
        ...

    def query_custom_services(self, offer_id: int | None, cate1_id: int, cate2_id: int, cate3_id: int) -> dict[str, object]:
        """查询商家可用的定制服务及其 V 值。"""
        ...

class CustomizationQueryRequest(BaseModel):
    """定义工作流查询定制服务所需的类目参数。"""
    category_id: int = Field(gt=0)
    scene: str = Field(min_length=1)
    offer_id: int | None = Field(default=None, gt=0)

def create_customization_router() -> APIRouter:
    """创建供属性工作流调用的定制服务查询路由。"""
    router = APIRouter(prefix="/workflow/1688/customization")

    @router.post("/query", response_model=CustomServiceQueryResult)
    def query(request_body: CustomizationQueryRequest, request: Request) -> CustomServiceQueryResult:
        """查询并标准化当前类目可用的定制服务。"""
        gateway = shop_runtime(request).workflow_customization_service
        if gateway is None:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="1688定制服务尚未配置")
        try:
            schema = gateway.get_schema(request_body.category_id, request_body.scene)
            path = extract_category_path(schema, request_body.category_id)
            raw = gateway.query_custom_services(request_body.offer_id, *path)
            return normalize_custom_query(raw, category_id=request_body.category_id, category_path=path)
        except HTTPException:
            raise
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    return router
