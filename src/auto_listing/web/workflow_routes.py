"""提供外部工作流可直接调用、无需本地任务的 1688 查询接口。"""

from typing import Literal, Never, Protocol

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field

from auto_listing.domain.errors import (
    AlibabaApiError,
    AlibabaResponseError,
    CategorySelectionError,
    SchemaStructureError,
    TaskNotFoundError,
    UnsupportedCategoryTypeError,
    WorkflowInputError,
)
from auto_listing.domain.marketplace import (
    CategoryCandidate,
    CategorySelection,
    NormalizedSchema,
)
from auto_listing.services.attribute_service import build_attribute_draft
from auto_listing.services.category_service import CategoryService
from auto_listing.services.schema_service import parse_schema
from auto_listing.services.shop_credential_manager import TokenRefreshError
from auto_listing.storage.shop_credential_repository import ShopCredentialNotFoundError


class WorkflowCategoryServiceProtocol(Protocol):
    """声明无状态类目与 Schema 路由所需的最小能力。"""

    def search(self, keyword: str) -> list[CategoryCandidate]:
        """按关键词返回有效的叶子类目候选。"""
        ...

    def get_schema_for_category(
        self,
        category_id: int,
    ) -> tuple[CategorySelection, dict[str, object]]:
        """验证已匹配类目并返回实时发布 Schema。"""
        ...

    def get_sub_schema(
        self,
        category_id: int,
        scene: str,
        data_body: dict[str, object],
    ) -> dict[str, object]:
        """返回增量 Schema，并展开本轮已填写父属性的下一层定义。"""
        ...


class WorkflowTaskRequest(BaseModel):
    """表示外部工作流请求所属的任务。"""

    task_id: str = Field(pattern=r"^[A-Za-z0-9_-]+$")


class WorkflowCategorySearchRequest(WorkflowTaskRequest):
    """表示外部工作流提交的类目搜索关键词。"""

    keyword: str = Field(min_length=1, max_length=100)


class WorkflowCategorySearchResponse(BaseModel):
    """表示无状态类目搜索返回的标准候选。"""

    candidates: list[CategoryCandidate]


class WorkflowSchemaGetRequest(WorkflowTaskRequest):
    """表示外部工作流已匹配完成的类目。"""

    category_id: int = Field(gt=0)


class WorkflowSchemaGetResponse(BaseModel):
    """表示类目发布的原始、标准化规则和 JSON 属性表。"""

    category: CategorySelection
    raw_schema: dict[str, object]
    normalized_schema: NormalizedSchema
    attribute_table: dict[str, object]


class WorkflowSubSchemaRequest(WorkflowTaskRequest):
    """表示外部工作流直接提交给 1688 getSubSchema 的业务参数。"""

    category_id: int = Field(gt=0)
    scene: Literal["cbu", "industry", "popular"]
    data_body: dict[str, object]


def _category_service(
    request: Request,
    task_id: str,
) -> WorkflowCategoryServiceProtocol:
    """读取应用中装配的无状态类目服务。"""
    resolver = request.app.state.task_alibaba_client_resolver
    if resolver is not None:
        return CategoryService(resolver.for_task(task_id))
    service = request.app.state.workflow_category_service
    if service is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="1688 类目查询服务尚未配置",
        )
    return service


def _raise_task_resolution_error(exc: Exception) -> Never:
    """把任务店铺解析失败转换为稳定、可操作的 HTTP 语义。"""
    if isinstance(exc, TaskNotFoundError):
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if isinstance(exc, (WorkflowInputError, ShopCredentialNotFoundError)):
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if isinstance(exc, TokenRefreshError):
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    raise exc


def create_workflow_router() -> APIRouter:
    """创建供外部工作流调用的无状态 1688 路由。"""
    router = APIRouter(prefix="/workflow/1688")

    @router.post("/category/search", response_model=WorkflowCategorySearchResponse)
    def search_category(
        body: WorkflowCategorySearchRequest,
        request: Request,
    ) -> WorkflowCategorySearchResponse:
        """直接调用 1688 类目搜索，不依赖 job_id 或本地任务状态。"""
        try:
            candidates = _category_service(request, body.task_id).search(body.keyword)
        except HTTPException:
            raise
        except (
            TaskNotFoundError,
            WorkflowInputError,
            ShopCredentialNotFoundError,
            TokenRefreshError,
        ) as exc:
            _raise_task_resolution_error(exc)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except (AlibabaApiError, AlibabaResponseError) as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return WorkflowCategorySearchResponse(candidates=candidates)

    @router.post("/schema/get", response_model=WorkflowSchemaGetResponse)
    def get_schema(
        body: WorkflowSchemaGetRequest,
        request: Request,
    ) -> WorkflowSchemaGetResponse:
        """根据唯一的类目 ID 聚合返回 Schema 和 JSON 属性表。"""
        try:
            category, raw_schema = _category_service(
                request,
                body.task_id,
            ).get_schema_for_category(
                body.category_id
            )
            normalized = parse_schema(
                raw_schema,
                category_id=category.category_id,
                scene=category.scene,
            )
            attribute_table = build_attribute_draft(normalized)
        except HTTPException:
            raise
        except (
            TaskNotFoundError,
            WorkflowInputError,
            ShopCredentialNotFoundError,
            TokenRefreshError,
        ) as exc:
            _raise_task_resolution_error(exc)
        except (CategorySelectionError, UnsupportedCategoryTypeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except (
            AlibabaApiError,
            AlibabaResponseError,
            SchemaStructureError,
        ) as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return WorkflowSchemaGetResponse(
            category=category,
            raw_schema=raw_schema,
            normalized_schema=normalized,
            attribute_table=attribute_table,
        )

    @router.post("/schema/subschema", response_model=dict[str, object])
    def get_sub_schema(
        body: WorkflowSubSchemaRequest,
        request: Request,
    ) -> dict[str, object]:
        """返回已展开当前已填写父属性下一层定义的 getSubSchema 结果。"""
        try:
            return _category_service(request, body.task_id).get_sub_schema(
                body.category_id,
                body.scene,
                body.data_body,
            )
        except HTTPException:
            raise
        except (
            TaskNotFoundError,
            WorkflowInputError,
            ShopCredentialNotFoundError,
            TokenRefreshError,
        ) as exc:
            _raise_task_resolution_error(exc)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except (
            AlibabaApiError,
            AlibabaResponseError,
            SchemaStructureError,
        ) as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    return router
