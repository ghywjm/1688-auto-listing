"""暴露前端上传图片并生成目录工作流输入的 v2 接口。"""

from __future__ import annotations

import json

from fastapi import (
    APIRouter,
    File,
    Form,
    HTTPException,
    Request,
    Response,
    UploadFile,
    status,
)
from pydantic import BaseModel, ValidationError

from auto_listing.domain.directory_workflows import DirectoryWorkflowParameters
from auto_listing.domain.errors import (
    InputSnapshotConflictError,
    InvalidJobIdError,
    RevisionConflictError,
    TaskAlreadyExistsError,
    TaskNotFoundError,
    WorkflowInputError,
)
from auto_listing.domain.task import ListingTask, TaskState
from auto_listing.domain.task_input import TaskInputSnapshot
from auto_listing.services.input_upload_service import (
    InputUploadService,
    UploadedInputImage,
    UploadedInputVideo,
)
from auto_listing.services.shop_credential_manager import TokenRefreshError
from auto_listing.storage.shop_credential_repository import ShopCredentialNotFoundError

_MAX_TOTAL_UPLOAD_BYTES = 100 * 1024 * 1024
_MAX_TASK_INPUT_BYTES = 300 * 1024 * 1024


class UploadInputsResponse(BaseModel):
    """上传成功后返回可直接用于目录提交的引用。"""

    input_ref: str
    counts: dict[str, int]
    message: str


class TaskInputSnapshotResponse(BaseModel):
    """返回任务、不可变输入快照和本次是否新建。"""

    task: ListingTask
    snapshot: TaskInputSnapshot
    counts: dict[str, int]
    created: bool


def create_input_upload_router() -> APIRouter:
    """创建把上传图片物化为受限输入目录的路由。"""
    router = APIRouter(prefix="/api/v2")

    @router.put(
        "/tasks/{task_id}/input-snapshot",
        response_model=TaskInputSnapshotResponse,
    )
    async def put_task_input_snapshot(
        task_id: str,
        request: Request,
        response: Response,
        shop_id: str | None = Form(default=None),
        album_name: str | None = Form(default=None),
        auto_publish: bool = Form(default=True),
        workflow_json: str = Form(...),
        sku_images: list[UploadFile] = File(default_factory=list),
        moban_image: list[UploadFile] = File(default_factory=list),
        detail_images: list[UploadFile] = File(default_factory=list),
        main_images: list[UploadFile] = File(default_factory=list),
        main_video: list[UploadFile] = File(default_factory=list),
        intro_video: list[UploadFile] = File(default_factory=list),
    ) -> TaskInputSnapshotResponse:
        """幂等创建任务输入快照，并把新任务推进到上下文就绪。"""
        settings = request.app.state.settings
        repository = request.app.state.task_repository
        if settings is None or repository is None:
            raise HTTPException(status_code=503, detail="服务配置尚未装配")
        manager = request.app.state.shop_credential_manager
        normalized_shop_id = (shop_id or "").strip() or None
        if manager is not None:
            if normalized_shop_id is None:
                raise HTTPException(status_code=422, detail="请选择任务所属店铺")
            try:
                manager.get_valid_token(normalized_shop_id)
            except ShopCredentialNotFoundError as exc:
                raise HTTPException(status_code=422, detail=f"店铺不存在: {normalized_shop_id}") from exc
            except TokenRefreshError as exc:
                raise HTTPException(status_code=422, detail=f"店铺授权不可用: {exc}") from exc
        parameters = _parse_workflow_json(workflow_json)
        images: list[UploadedInputImage] = []
        videos: list[UploadedInputVideo] = []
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
                if total_bytes > _MAX_TASK_INPUT_BYTES:
                    raise HTTPException(status_code=413, detail="任务输入总大小超过 300 MiB")
                images.append(
                    UploadedInputImage(
                        slot=slot,
                        filename=upload.filename or "",
                        content=content,
                    )
                )
        for slot, uploads in (
            ("main_video", main_video),
            ("intro_video", intro_video),
        ):
            for upload in uploads:
                content = await upload.read()
                total_bytes += len(content)
                if total_bytes > _MAX_TASK_INPUT_BYTES:
                    raise HTTPException(status_code=413, detail="任务输入总大小超过 300 MiB")
                videos.append(
                    UploadedInputVideo(
                        slot=slot,
                        filename=upload.filename or "",
                        content=content,
                    )
                )

        try:
            task = repository.load(task_id)
        except TaskNotFoundError:
            task = None
        except InvalidJobIdError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        snapshot_path = (
            settings.resolved_input_dir / task_id / "input_snapshot.v1.json"
        )
        if task is not None and task.auto_publish is not auto_publish:
            raise HTTPException(status_code=409, detail="任务发布策略与输入快照请求不一致")
        if task is not None and task.shop_id != normalized_shop_id:
            raise HTTPException(status_code=409, detail="任务已绑定其他店铺，禁止更换")
        if (
            task is not None
            and task.album_name is not None
            and task.album_name != album_name
        ):
            raise HTTPException(status_code=409, detail="任务相册名称与输入快照请求不一致")
        if task is not None and task.state is not TaskState.CREATED and not snapshot_path.is_file():
            raise HTTPException(
                status_code=409,
                detail="任务已经进入后续状态但缺少输入快照，禁止补写",
            )
        service = InputUploadService(settings.resolved_input_dir)
        try:
            result = service.materialize(
                task_id,
                images,
                parameters,
                shop_id=normalized_shop_id,
                album_name=album_name,
                videos=videos,
            )
        except InputSnapshotConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except WorkflowInputError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        task_created = False
        if task is None:
            try:
                task = repository.create(
                    task_id,
                    auto_publish=auto_publish,
                    shop_id=normalized_shop_id,
                )
                task_created = True
            except TaskAlreadyExistsError:
                task = repository.load(task_id)
                if task.auto_publish is not auto_publish:
                    raise HTTPException(
                        status_code=409,
                        detail="任务发布策略已被并发请求锁定",
                    )
                if task.shop_id != normalized_shop_id:
                    raise HTTPException(
                        status_code=409,
                        detail="任务店铺已被并发请求锁定",
                    )
                if task.album_name is not None and task.album_name != album_name:
                    raise HTTPException(
                        status_code=409,
                        detail="任务相册已被并发请求锁定",
                    )
        if task.state is TaskState.CREATED:
            updated = task.model_copy(
                update={
                    "state": TaskState.CONTEXT_READY,
                    "album_name": album_name,
                }
            )
            try:
                task = repository.save(updated, expected_revision=task.revision)
            except RevisionConflictError as exc:
                latest = repository.load(task_id)
                if (
                    latest.state is TaskState.CREATED
                    or latest.album_name != album_name
                ):
                    raise HTTPException(
                        status_code=409,
                        detail="任务状态并发更新且内容不一致，请刷新后重试",
                    ) from exc
                task = latest
        elif task.album_name != album_name:
            raise HTTPException(status_code=409, detail="任务相册名称与输入快照不一致")

        response.status_code = status.HTTP_201_CREATED if task_created else status.HTTP_200_OK
        return TaskInputSnapshotResponse(
            task=task,
            snapshot=result.snapshot,
            counts=result.counts,
            created=result.created or task_created,
        )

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
