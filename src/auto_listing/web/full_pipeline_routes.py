"""提供一键运行全流程的统一入口。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from auto_listing.application.contracts import AttributeWorkflowInputV1
from auto_listing.application.ports import TaskRepository
from auto_listing.domain.ai_workflows import ImageWorkflowInput, TitleWorkflowInput
from auto_listing.domain.errors import (
    InvalidJobIdError,
    TaskAlreadyExistsError,
)
from auto_listing.services.shop_credential_manager import TokenRefreshError
from auto_listing.storage.shop_credential_repository import ShopCredentialNotFoundError


class FullPipelineInput(BaseModel):
    """声明一键运行全流程所需的完整输入。"""

    task_id: str = Field(pattern=r"^[A-Za-z0-9_-]+$")
    shop_id: str | None = None
    title_input: TitleWorkflowInput
    image_input: ImageWorkflowInput
    attribute_input: dict  # 原始workflow.json格式
    album_name: str = "1688自动上架"


class FullPipelineResponse(BaseModel):
    """全流程提交后的响应。"""

    task_id: str
    title_remote_id: str | None
    image_remote_id: str | None
    attribute_status: str
    message: str


def create_full_pipeline_router() -> APIRouter:
    """创建一键运行全流程的路由。"""
    router = APIRouter(prefix="/api/v2")

    @router.post("/full-pipeline/submit", response_model=FullPipelineResponse)
    def submit_full_pipeline(
        body: FullPipelineInput,
        request: Request,
    ) -> FullPipelineResponse:
        """一键提交三路工作流并发运行。

        等价于：
        1. POST /api/v2/tasks (创建任务)
        2. POST /api/jobs/{task_id}/workflows/title/submit (并发)
        3. POST /api/jobs/{task_id}/workflows/images/submit (并发)
        4. POST /api/v2/tasks/{task_id}/attribute-workflow/run (并发)
        """
        task_id = body.task_id

        # 1. 创建任务
        task_repository: TaskRepository = request.app.state.task_repository
        if task_repository is None:
            raise HTTPException(status_code=503, detail="v2 任务仓储尚未配置")

        shop_id = (body.shop_id or "").strip() or None
        manager = request.app.state.shop_credential_manager
        if manager is not None:
            if shop_id is None:
                raise HTTPException(status_code=422, detail="请选择任务所属店铺")
            try:
                manager.get_valid_token(shop_id)
            except ShopCredentialNotFoundError as exc:
                raise HTTPException(status_code=422, detail=f"店铺不存在: {shop_id}") from exc
            except TokenRefreshError as exc:
                raise HTTPException(status_code=422, detail=f"店铺授权不可用: {exc}") from exc
        try:
            task_repository.create(task_id, shop_id=shop_id)
        except InvalidJobIdError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except TaskAlreadyExistsError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

        # 2. 并发提交三路工作流
        ai_workflow = request.app.state.ai_workflow
        if ai_workflow is None:
            raise HTTPException(status_code=503, detail="AI 工作流尚未配置")

        attribute_pipeline = request.app.state.attribute_pipeline_service
        if attribute_pipeline is None:
            raise HTTPException(status_code=503, detail="属性工作流尚未配置")

        title_remote_id = None
        image_remote_id = None
        attribute_status = "UNKNOWN"

        # 2.1 提交标题工作流
        try:
            title_result = ai_workflow.submit_title(task_id, body.title_input)
            title_remote_id = title_result.remote_id
        except Exception:
            # 标题失败不阻塞其他工作流
            pass

        # 2.2 提交图片工作流
        try:
            image_result = ai_workflow.submit_images(task_id, body.image_input)
            image_remote_id = image_result.remote_id
        except Exception:
            # 图片失败不阻塞其他工作流
            pass

        # 2.3 提交属性工作流
        try:
            # 需要转换为 AttributeWorkflowInputV1 格式
            attr_input = AttributeWorkflowInputV1.model_validate(body.attribute_input)
            attribute_pipeline.run(task_id, attr_input)
            attribute_status = "SUBMITTED"
        except Exception as exc:
            attribute_status = f"FAILED: {str(exc)}"

        return FullPipelineResponse(
            task_id=task_id,
            title_remote_id=title_remote_id,
            image_remote_id=image_remote_id,
            attribute_status=attribute_status,
            message="三路工作流已并发提交，使用轮询接口查询状态",
        )

    @router.get("/full-pipeline/{task_id}/status")
    def get_full_pipeline_status(
        task_id: str,
        request: Request,
    ) -> dict[str, object]:
        """查询三路工作流的当前状态。"""
        ai_workflow = request.app.state.ai_workflow
        task_repository: TaskRepository = request.app.state.task_repository

        if ai_workflow is None or task_repository is None:
            raise HTTPException(status_code=503, detail="服务尚未配置")

        # 查询任务状态
        try:
            task = task_repository.load(task_id)
        except Exception as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        # 查询三路状态
        title_status = "UNKNOWN"
        image_status = "UNKNOWN"

        try:
            title_result = ai_workflow.refresh_title(task_id)
            title_status = title_result.status
        except Exception:
            pass

        try:
            image_result = ai_workflow.refresh_images(task_id)
            image_status = image_result.status
        except Exception:
            pass

        return {
            "task_id": task_id,
            "task_state": task.state,
            "title_status": title_status,
            "image_status": image_status,
            "last_error": task.last_error,
            "all_completed": (
                title_status == "COMPLETED"
                and image_status == "COMPLETED"
                and task.state == "DRAFT_READY"
            ),
        }

    return router
