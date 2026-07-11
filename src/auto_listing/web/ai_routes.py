"""定义百炼标题和 Coze 图片异步任务的本地提交与查询接口。"""

from typing import Protocol

from fastapi import APIRouter, HTTPException, Request, status

from auto_listing.domain.ai_workflows import (
    ImageWorkflowInput,
    RemoteRunResult,
    TitleWorkflowInput,
)
from auto_listing.domain.errors import (
    ExternalConfigurationError,
    ExternalWorkflowError,
    InvalidJobIdError,
    JobNotFoundError,
    RevisionConflictError,
    WorkflowOutputError,
)


class AiWorkflowProtocol(Protocol):
    """声明 AI 路由依赖的四个单步编排动作。"""

    def submit_title(
        self,
        job_id: str,
        value: TitleWorkflowInput,
    ) -> RemoteRunResult:
        """提交标题任务。"""
        ...

    def refresh_title(self, job_id: str) -> RemoteRunResult:
        """查询标题任务一次。"""
        ...

    def submit_images(
        self,
        job_id: str,
        value: ImageWorkflowInput,
    ) -> RemoteRunResult:
        """提交图片任务。"""
        ...

    def refresh_images(self, job_id: str) -> RemoteRunResult:
        """查询图片任务一次。"""
        ...


def _get_ai_workflow(request: Request) -> AiWorkflowProtocol:
    """取得应用注入的 AI 编排器，未启用时返回 503。"""
    workflow = request.app.state.ai_workflow
    if workflow is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AI 工作流尚未配置",
        )
    return workflow


def _raise_http_error(exc: Exception) -> None:
    """将 AI 流程领域异常转换为稳定且不泄露凭证的 HTTP 错误。"""
    if isinstance(exc, JobNotFoundError):
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if isinstance(exc, (InvalidJobIdError, ValueError)):
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if isinstance(exc, ExternalConfigurationError):
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if isinstance(exc, ExternalWorkflowError):
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    if isinstance(exc, WorkflowOutputError):
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if isinstance(exc, RevisionConflictError):
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    raise exc


def create_ai_router() -> APIRouter:
    """创建两个平台各自的提交与单次查询路由。"""
    router = APIRouter(prefix="/api/jobs/{job_id}/workflows")

    @router.post("/title/submit", response_model=RemoteRunResult)
    def submit_title(
        job_id: str,
        body: TitleWorkflowInput,
        request: Request,
    ) -> RemoteRunResult:
        """幂等提交百炼标题后台任务。"""
        try:
            return _get_ai_workflow(request).submit_title(job_id, body)
        except HTTPException:
            raise
        except Exception as exc:
            _raise_http_error(exc)
            raise AssertionError("异常转换函数必须抛出异常") from exc

    @router.post("/title/refresh", response_model=RemoteRunResult)
    def refresh_title(job_id: str, request: Request) -> RemoteRunResult:
        """查询一次已提交的百炼标题任务。"""
        try:
            return _get_ai_workflow(request).refresh_title(job_id)
        except HTTPException:
            raise
        except Exception as exc:
            _raise_http_error(exc)
            raise AssertionError("异常转换函数必须抛出异常") from exc

    @router.post("/images/submit", response_model=RemoteRunResult)
    def submit_images(
        job_id: str,
        body: ImageWorkflowInput,
        request: Request,
    ) -> RemoteRunResult:
        """上传输入文件并幂等提交 Coze 图片任务。"""
        try:
            return _get_ai_workflow(request).submit_images(job_id, body)
        except HTTPException:
            raise
        except Exception as exc:
            _raise_http_error(exc)
            raise AssertionError("异常转换函数必须抛出异常") from exc

    @router.post("/images/refresh", response_model=RemoteRunResult)
    def refresh_images(job_id: str, request: Request) -> RemoteRunResult:
        """查询一次已提交的 Coze 图片任务。"""
        try:
            return _get_ai_workflow(request).refresh_images(job_id)
        except HTTPException:
            raise
        except Exception as exc:
            _raise_http_error(exc)
            raise AssertionError("异常转换函数必须抛出异常") from exc

    return router
