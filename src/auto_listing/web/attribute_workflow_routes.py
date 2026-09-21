"""暴露百炼属性工作流 V2 的异步提交和刷新接口。"""

from typing import Protocol

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field

from auto_listing.domain.ai_workflows import RemoteRunResult
from auto_listing.domain.attribute_workflows import AttributeWorkflowTaskInputV2
from auto_listing.domain.errors import WorkflowInputError
from auto_listing.web.ai_routes import raise_ai_workflow_http_error


class AttributeAiWorkflowProtocol(Protocol):
    """声明属性路由依赖的最小编排接口。"""

    def submit(
        self,
        job_id: str,
        value: AttributeWorkflowTaskInputV2,
    ) -> RemoteRunResult:
        """提交属性后台任务。"""
        ...

    def refresh(self, job_id: str) -> RemoteRunResult:
        """查询一次属性后台任务。"""
        ...

    def resume_human(self, job_id: str, peer_task_id: str) -> RemoteRunResult:
        """人工操作后恢复原同行异步任务。"""
        ...


class ResumeHumanRequest(BaseModel):
    peer_task_id: str = Field(min_length=1)


def _get_attribute_ai_workflow(request: Request) -> AttributeAiWorkflowProtocol:
    """取得属性编排器，未配置时返回稳定 503。"""
    workflow = request.app.state.attribute_ai_workflow
    if workflow is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="百炼属性工作流尚未配置",
        )
    return workflow


def create_attribute_workflow_router() -> APIRouter:
    """创建属性分支的两个 V2 异步接口。"""
    router = APIRouter(prefix="/api/v2/tasks/{job_id}/workflows/attributes")

    @router.post("/submit", response_model=RemoteRunResult)
    def submit_attributes(
        job_id: str,
        body: AttributeWorkflowTaskInputV2,
        request: Request,
    ) -> RemoteRunResult:
        """校验任务标识后幂等提交百炼属性任务。"""
        try:
            if body.job_id != job_id:
                raise WorkflowInputError("属性工作流输入 job_id 与路径任务标识不一致")
            return _get_attribute_ai_workflow(request).submit(job_id, body)
        except HTTPException:
            raise
        except Exception as exc:
            raise_ai_workflow_http_error(exc)
            raise AssertionError("异常转换函数必须抛出异常") from exc

    @router.post("/refresh", response_model=RemoteRunResult)
    def refresh_attributes(job_id: str, request: Request) -> RemoteRunResult:
        """查询一次百炼属性任务并在完成时触发严格解析。"""
        try:
            return _get_attribute_ai_workflow(request).refresh(job_id)
        except HTTPException:
            raise
        except Exception as exc:
            raise_ai_workflow_http_error(exc)
            raise AssertionError("异常转换函数必须抛出异常") from exc

    @router.post("/resume-human", response_model=RemoteRunResult)
    def resume_human(job_id: str, body: ResumeHumanRequest, request: Request) -> RemoteRunResult:
        """人工完成浏览器操作后显式续跑原任务。"""
        try:
            return _get_attribute_ai_workflow(request).resume_human(job_id, body.peer_task_id)
        except HTTPException:
            raise
        except Exception as exc:
            raise_ai_workflow_http_error(exc)
            raise AssertionError("异常转换函数必须抛出异常") from exc

    return router
