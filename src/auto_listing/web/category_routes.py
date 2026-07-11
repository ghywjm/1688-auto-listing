"""定义任务类目搜索和人工选择的本地 HTTP 接口。"""

from typing import Protocol

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field

from auto_listing.domain.errors import (
    CategorySelectionError,
    InvalidJobIdError,
    InvalidStateTransitionError,
    JobNotFoundError,
    RevisionConflictError,
)
from auto_listing.domain.marketplace import CategoryCandidate, NormalizedSchema


class CategoryWorkflowProtocol(Protocol):
    """声明本地类目路由依赖的任务编排能力。"""

    def search_for_job(
        self,
        job_id: str,
        keyword: str,
    ) -> list[CategoryCandidate]:
        """搜索并持久化指定任务的类目候选。"""
        ...

    def select_for_job(
        self,
        job_id: str,
        category_id: int,
    ) -> NormalizedSchema:
        """确认人工选择并持久化实时发布规则。"""
        ...


class CategorySearchRequest(BaseModel):
    """表示用户提交的类目搜索关键词。"""

    keyword: str = Field(min_length=1, max_length=100)


class CategorySearchResponse(BaseModel):
    """表示本次任务可供人工选择的标准类目候选。"""

    candidates: list[CategoryCandidate]


class CategorySelectRequest(BaseModel):
    """表示用户从当前候选中选择的类目 ID。"""

    category_id: int = Field(gt=0)


def _get_category_workflow(request: Request) -> CategoryWorkflowProtocol:
    """取得已注入类目工作流，未配置时返回明确的 503。"""
    workflow = request.app.state.category_workflow
    if workflow is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="类目工作流尚未配置",
        )
    return workflow


def _raise_http_error(exc: Exception) -> None:
    """把类目流程领域异常转换为稳定的本地 HTTP 错误。"""
    if isinstance(exc, JobNotFoundError):
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if isinstance(exc, (InvalidJobIdError, ValueError)):
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if isinstance(
        exc,
        (CategorySelectionError, InvalidStateTransitionError, RevisionConflictError),
    ):
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    raise exc


def create_category_router() -> APIRouter:
    """创建类目搜索和人工选择路由集合。"""
    router = APIRouter(prefix="/api/jobs/{job_id}/category")

    @router.post("/search", response_model=CategorySearchResponse)
    def search_category(
        job_id: str,
        body: CategorySearchRequest,
        request: Request,
    ) -> CategorySearchResponse:
        """搜索指定任务的叶子类目候选并进入人工选择状态。"""
        workflow = _get_category_workflow(request)
        try:
            candidates = workflow.search_for_job(job_id, body.keyword)
        except Exception as exc:
            _raise_http_error(exc)
            raise AssertionError("异常转换函数必须抛出异常") from exc
        return CategorySearchResponse(candidates=candidates)

    @router.post("/select", response_model=NormalizedSchema)
    def select_category(
        job_id: str,
        body: CategorySelectRequest,
        request: Request,
    ) -> NormalizedSchema:
        """确认指定类目并返回已保存的标准化发布 Schema。"""
        workflow = _get_category_workflow(request)
        try:
            return workflow.select_for_job(job_id, body.category_id)
        except Exception as exc:
            _raise_http_error(exc)
            raise AssertionError("异常转换函数必须抛出异常") from exc

    return router
