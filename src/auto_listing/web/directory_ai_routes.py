"""暴露从受限本地目录提交百炼和 Coze 任务的 v2 接口。"""

from typing import Protocol

from fastapi import APIRouter, HTTPException, Request, status

from auto_listing.domain.ai_workflows import RemoteRunResult
from auto_listing.domain.directory_workflows import (
    DirectoryAttributeWorkflowInput,
    DirectoryWorkflowReference,
)
from auto_listing.web.ai_routes import raise_ai_workflow_http_error


class DirectoryAiWorkflowProtocol(Protocol):
    """声明目录路由所需的两个稳定提交动作。"""

    def submit_title(
        self,
        task_id: str,
        value: DirectoryWorkflowReference,
    ) -> RemoteRunResult:
        """从目录提交标题任务。"""
        ...

    def submit_images(
        self,
        task_id: str,
        value: DirectoryWorkflowReference,
    ) -> RemoteRunResult:
        """从目录提交图片任务。"""
        ...

    def retry_title(
        self,
        task_id: str,
        failed: RemoteRunResult,
    ) -> RemoteRunResult:
        """从已锁定目录输入安全重提失败的标题执行。"""
        ...

    def retry_attributes(
        self,
        task_id: str,
        failed: RemoteRunResult,
    ) -> RemoteRunResult:
        """从已锁定目录输入安全重提失败的属性执行。"""
        ...

    def submit_attributes(
        self,
        task_id: str,
        value: DirectoryAttributeWorkflowInput,
    ) -> RemoteRunResult:
        """复用标题主图从目录提交属性任务。"""
        ...


def _get_directory_ai_workflow(request: Request) -> DirectoryAiWorkflowProtocol:
    """取得目录编排器，未配置时返回稳定 503。"""
    workflow = request.app.state.directory_ai_workflow
    if workflow is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="目录 AI 工作流尚未配置",
        )
    return workflow


def create_directory_ai_router() -> APIRouter:
    """创建两个只负责验证和委托的 v2 目录提交接口。"""
    router = APIRouter(prefix="/api/v2/tasks/{task_id}/workflows")

    @router.post("/title/submit-from-directory", response_model=RemoteRunResult)
    def submit_title_from_directory(
        task_id: str,
        body: DirectoryWorkflowReference,
        request: Request,
    ) -> RemoteRunResult:
        """从配置输入根目录提交百炼标题任务。"""
        try:
            return _get_directory_ai_workflow(request).submit_title(task_id, body)
        except HTTPException:
            raise
        except Exception as exc:
            raise_ai_workflow_http_error(exc)
            raise AssertionError("异常转换函数必须抛出异常") from exc

    @router.post("/images/submit-from-directory", response_model=RemoteRunResult)
    def submit_images_from_directory(
        task_id: str,
        body: DirectoryWorkflowReference,
        request: Request,
    ) -> RemoteRunResult:
        """从配置输入根目录提交 Coze 图片任务。"""
        try:
            return _get_directory_ai_workflow(request).submit_images(task_id, body)
        except HTTPException:
            raise
        except Exception as exc:
            raise_ai_workflow_http_error(exc)
            raise AssertionError("异常转换函数必须抛出异常") from exc

    @router.post("/attributes/submit-from-directory", response_model=RemoteRunResult)
    def submit_attributes_from_directory(
        task_id: str,
        body: DirectoryAttributeWorkflowInput,
        request: Request,
    ) -> RemoteRunResult:
        """从共同主图目录提交百炼属性任务。"""
        try:
            return _get_directory_ai_workflow(request).submit_attributes(task_id, body)
        except HTTPException:
            raise
        except Exception as exc:
            raise_ai_workflow_http_error(exc)
            raise AssertionError("异常转换函数必须抛出异常") from exc

    return router
