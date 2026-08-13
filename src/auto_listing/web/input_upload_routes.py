"""暴露前端上传图片并生成目录工作流输入的 v2 接口。"""

from __future__ import annotations

import json

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile, status
from pydantic import BaseModel, ValidationError

from auto_listing.domain.directory_workflows import DirectoryWorkflowParameters
from auto_listing.domain.errors import WorkflowInputError
from auto_listing.services.input_upload_service import (
    InputUploadService,
    UploadedInputImage,
)

_MAX_TOTAL_UPLOAD_BYTES = 100 * 1024 * 1024


class UploadInputsResponse(BaseModel):
    """上传成功后返回可直接用于目录提交的引用。"""

    input_ref: str
    counts: dict[str, int]
    message: str


def create_input_upload_router() -> APIRouter:
    """创建把上传图片物化为受限输入目录的路由。"""
    router = APIRouter(prefix="/api/v2")

    @router.post(
        "/inputs/upload",
        response_model=UploadInputsResponse,
        status_code=status.HTTP_201_CREATED,
    )
    async def upload_inputs(
        request: Request,
        input_ref: str = Form(...),
        workflow_json: str = Form(...),
        sku_images: list[UploadFile] = File(default_factory=list),
        moban_image: list[UploadFile] = File(default_factory=list),
        detail_images: list[UploadFile] = File(default_factory=list),
        main_images: list[UploadFile] = File(default_factory=list),
    ) -> UploadInputsResponse:
        """按槽位接收图片，校验后写入输入根目录并生成 workflow.json。"""
        settings = request.app.state.settings
        if settings is None:
            raise HTTPException(status_code=503, detail="服务配置尚未装配")

        parameters = _parse_workflow_json(workflow_json)

        images: list[UploadedInputImage] = []
        total_bytes = 0
        for slot, uploads in (
            ("sku", sku_images),
            ("moban", moban_image),
            ("detail_image", detail_images),
            ("main", main_images),
        ):
            for upload in uploads:
                content = await upload.read()
                total_bytes += len(content)
                if total_bytes > _MAX_TOTAL_UPLOAD_BYTES:
                    raise HTTPException(
                        status_code=413,
                        detail="上传图片总大小超过 100 MiB",
                    )
                images.append(
                    UploadedInputImage(
                        slot=slot,
                        filename=upload.filename or "",
                        content=content,
                    )
                )

        service = InputUploadService(settings.resolved_input_dir)
        try:
            result = service.materialize(input_ref, images, parameters)
        except WorkflowInputError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        return UploadInputsResponse(
            input_ref=result.input_ref,
            counts=result.counts,
            message="输入目录已生成，可使用 submit-from-directory 提交三路工作流",
        )

    return router


def _parse_workflow_json(raw: str) -> dict[str, object]:
    """严格校验前端提交的 workflow.json 三段结构。"""
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise HTTPException(
            status_code=422,
            detail=f"workflow_json 不是合法 JSON：第 {exc.lineno} 行第 {exc.colno} 列",
        ) from exc
    if not isinstance(payload, dict):
        raise HTTPException(status_code=422, detail="workflow_json 必须是 JSON 对象")
    try:
        DirectoryWorkflowParameters.model_validate(payload)
    except ValidationError as exc:
        raise HTTPException(
            status_code=422,
            detail=f"workflow_json 字段校验失败：{exc.error_count()} 处错误",
        ) from exc
    return payload
