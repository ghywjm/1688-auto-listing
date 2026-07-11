"""提供准备 1688 发布参数和读取本地校验结果的审核接口。"""

from typing import Protocol

from fastapi import APIRouter, HTTPException, Request

from auto_listing.domain.errors import (
    AssetValidationError,
    JobNotFoundError,
    PayloadValidationError,
)
from auto_listing.domain.payload import PayloadValidationIssue, PublishPayload


class PayloadWorkflowProtocol(Protocol):
    """声明 Payload 路由需要调用的最小编排能力。"""

    def prepare(self, job_id: str) -> PublishPayload:
        """上传图片并生成本地发布参数。"""
        ...

    def get_payload(self, job_id: str) -> PublishPayload:
        """读取已经生成的发布参数。"""
        ...

    def get_validation(self, job_id: str) -> list[PayloadValidationIssue]:
        """读取最后一次最终校验结果。"""
        ...


def _workflow(request: Request) -> PayloadWorkflowProtocol:
    """取得 Payload 编排器，未配置时向页面明确返回服务不可用。"""
    workflow = request.app.state.payload_workflow
    if workflow is None:
        raise HTTPException(status_code=503, detail="相册与发布参数工作流尚未配置")
    return workflow


def _call(action: object) -> object:
    """执行编排行为并转换为本地审核页可展示的 HTTP 错误。"""
    try:
        return action()
    except JobNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (AssetValidationError, PayloadValidationError) as exc:
        detail = getattr(exc, "issues", str(exc))
        if isinstance(detail, list):
            detail = [issue.model_dump(mode="json") for issue in detail]
        raise HTTPException(status_code=422, detail=detail) from exc


def create_payload_router() -> APIRouter:
    """创建不含商品发布动作的参数准备、读取和校验路由。"""
    router = APIRouter(prefix="/api/jobs/{job_id}")

    @router.post("/prepare-payload", response_model=PublishPayload)
    def prepare(job_id: str, request: Request) -> PublishPayload:
        """显式执行相册上传和发布参数准备，不创建 1688 商品。"""
        return _call(lambda: _workflow(request).prepare(job_id))

    @router.get("/payload", response_model=PublishPayload)
    def get_payload(job_id: str, request: Request) -> PublishPayload:
        """读取已经持久化的本地发布参数。"""
        return _call(lambda: _workflow(request).get_payload(job_id))

    @router.get("/validation", response_model=list[PayloadValidationIssue])
    def get_validation(job_id: str, request: Request) -> list[PayloadValidationIssue]:
        """读取最近一次最终参数校验的结构化结果。"""
        return _call(lambda: _workflow(request).get_validation(job_id))

    return router
