"""提供外部工作流可直接调用的聚水潭商品名称查询接口。"""

from typing import Literal, Protocol

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field

from auto_listing.domain.errors import JushuitanApiError, JushuitanResponseError


class WorkflowJushuitanSkuServiceProtocol(Protocol):
    """声明无状态 SKU 查询路由所需的最小能力。"""

    def query_skus_by_name(
        self,
        product_name: str,
        *,
        exact_match: bool = False,
        page_index: int = 1,
        page_size: int = 100,
    ) -> dict[str, object]:
        """按商品名称查询聚水潭普通商品资料。"""
        ...


class WorkflowJushuitanSkuQueryRequest(BaseModel):
    """表示外部工作流提交的聚水潭商品名称查询条件。"""

    name: str = Field(min_length=1, max_length=200)
    match_mode: Literal["fuzzy", "exact"] = "fuzzy"
    page_index: int = Field(default=1, ge=1)
    page_size: int = Field(default=100, ge=1, le=100)


class WorkflowJushuitanSkuQueryResponse(BaseModel):
    """表示聚水潭普通商品查询的分页结果。"""

    page_index: int
    page_size: int
    data_count: int
    page_count: int
    has_next: bool
    datas: list[dict[str, object]]


def _sku_service(request: Request) -> WorkflowJushuitanSkuServiceProtocol:
    """读取应用中装配的无状态聚水潭 SKU 查询服务。"""
    service = request.app.state.workflow_jushuitan_sku_service
    if service is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="聚水潭 SKU 查询服务尚未配置",
        )
    return service


def create_jushuitan_workflow_router() -> APIRouter:
    """创建供外部工作流调用的聚水潭路由。"""
    router = APIRouter(prefix="/workflow/jushuitan")

    @router.post("/sku/query", response_model=WorkflowJushuitanSkuQueryResponse)
    def query_skus(
        body: WorkflowJushuitanSkuQueryRequest,
        request: Request,
    ) -> WorkflowJushuitanSkuQueryResponse:
        """按商品名称代理查询聚水潭普通商品资料。"""
        try:
            data = _sku_service(request).query_skus_by_name(
                body.name,
                exact_match=body.match_mode == "exact",
                page_index=body.page_index,
                page_size=body.page_size,
            )
            return WorkflowJushuitanSkuQueryResponse.model_validate(data)
        except HTTPException:
            raise
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except (JushuitanApiError, JushuitanResponseError) as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    return router
