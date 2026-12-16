"""上架工作台的生图接口；浏览器不持有生图服务令牌。"""

from fastapi import APIRouter, HTTPException, Request, UploadFile, Form
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
import httpx

from auto_listing.adapters.image_generation_http import ImageAPIError
from auto_listing.domain.errors import (
    DraftNotFoundError,
    PublishPreconditionError,
    RevisionConflictError,
    TaskNotFoundError,
)
from auto_listing.domain.image_generation import (
    ImageGenerationInput,
    ImageReviewCommand,
    ImageResumeCommand,
    ImageStopCommand,
)


class CreateGenerationRequest(BaseModel):
    """新的输入版本及完整业务入参。"""

    generation_revision: int = Field(ge=1)
    input: ImageGenerationInput


class BindImagesRequest(BaseModel):
    """用户确认的视觉规格与平台 SKU 对应关系。"""

    bindings: dict[str, list[str]]


class AdoptImagesRequest(BaseModel):
    """明确采用成品时的商品资料版本。"""

    expected_revision: int = Field(ge=0)


class ResumeImagesRequest(ImageResumeCommand):
    """恢复命令及同端点再次计费的人工确认。"""

    confirmed_replay: bool = False


def create_image_generation_router():
    """建立只通过上架后端访问的生图工作台路由。"""
    router = APIRouter(prefix="/api/v2")

    def service(request):
        """要求已配置专用生图协调服务。"""
        current = request.app.state.image_generation_service
        if current is None:
            raise HTTPException(503, "生图 API 服务尚未配置")
        return current

    def invoke(fn, *args, **kwargs):
        """把领域及远端边界错误映射为可处理的 HTTP 响应。"""
        try:
            return fn(*args, **kwargs)
        except ImageAPIError as exc:
            raise HTTPException(
                exc.status or 502,
                detail={"code": exc.code, "message": str(exc), "details": exc.details},
            ) from exc
        except httpx.TransportError as exc:
            raise HTTPException(503, "暂时无法连接生图服务，原任务关联已保留") from exc
        except (TaskNotFoundError, DraftNotFoundError, KeyError) as exc:
            raise HTTPException(404, str(exc)) from exc
        except (PublishPreconditionError, RevisionConflictError) as exc:
            raise HTTPException(409, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @router.get("/image-service/capabilities")
    def capabilities(request: Request):
        """查询配置状态及生图服务能力。"""
        current = request.app.state.image_generation_service
        if current is None:
            return {"configured": False}
        return {"configured": True, **invoke(current.client.capabilities)}

    @router.get("/tasks/{task_id}/image-generations")
    def list_generations(task_id: str, request: Request):
        """列出商品的当前与历史生成版本。"""
        current = request.app.state.image_generation_service
        if not hasattr(request.state, "shop_task"):
            invoke(request.app.state.task_repository.load, task_id)
        return (
            []
            if current is None
            else [current.view(value) for value in current.repository.list(task_id)]
        )

    @router.post("/tasks/{task_id}/image-generations", status_code=202)
    def create(task_id: str, body: CreateGenerationRequest, request: Request):
        """保存新生成意图，后台再执行远端创建。"""
        return invoke(service(request).create, task_id, body.generation_revision, body.input)

    @router.get("/tasks/{task_id}/image-generations/{revision}/review")
    def review(task_id: str, revision: int, request: Request):
        """获取原版本的候选和当前审核凭据。"""
        return invoke(service(request).review, task_id, revision,
                      scope=getattr(request.state, "image_scope", None))

    @router.get("/tasks/{task_id}/image-generations/{revision}/context")
    def review_context(task_id: str, revision: int, request: Request):
        """审核操作只需要商品状态、资料版本与运营替换图。"""
        current = service(request)
        scope = getattr(request.state, "image_scope", None)
        if scope is not None:
            state = scope["task_state"]
        else:
            task = getattr(request.state, "shop_task", None) or invoke(current.tasks.load, task_id)
            state = task.state.value
        return {"state": state, **invoke(current.reviews.image_context, task_id)}

    @router.post("/tasks/{task_id}/image-generations/{revision}/replacements/{image_key}")
    async def replace_image(
        task_id: str,
        revision: int,
        image_key: str,
        request: Request,
        file: UploadFile,
        expected_revision: int = Form(ge=0),
    ):
        """上传并保存指定图位的运营替换成品。"""
        content = await file.read(20 * 1024 * 1024 + 1)
        if len(content) > 20 * 1024 * 1024:
            raise HTTPException(413, "图片不能超过 20 MB")
        from starlette.concurrency import run_in_threadpool

        try:
            return await run_in_threadpool(
                invoke,
                service(request).replace_image,
                task_id,
                revision,
                image_key,
                expected_revision,
                content,
            )
        except OSError as exc:
            raise HTTPException(422, "图片格式损坏或不受支持") from exc

    @router.post("/tasks/{task_id}/image-generations/{revision}/review", status_code=202)
    def submit_review(task_id: str, revision: int, body: ImageReviewCommand, request: Request):
        """保存整轮审核命令，不在浏览器直接调用生图。"""
        return invoke(
            service(request).queue_command,
            task_id,
            revision,
            "review",
            body.model_dump(mode="json"),
        )

    @router.post("/tasks/{task_id}/image-generations/{revision}/resume", status_code=202)
    def resume(task_id: str, revision: int, body: ResumeImagesRequest, request: Request):
        """校验人工费用确认后保存原任务恢复命令。"""
        if body.allow_uncertain_replay and not body.confirmed_replay:
            raise HTTPException(422, "同端点重发可能再次计费，请明确确认")
        return invoke(
            service(request).queue_command,
            task_id,
            revision,
            "resume",
            body.model_dump(mode="json", exclude={"confirmed_replay"}),
        )

    @router.post("/tasks/{task_id}/image-generations/{revision}/stop", status_code=202)
    def stop(task_id: str, revision: int, body: ImageStopCommand, request: Request):
        """保存协作停止意图，等待远端确认。"""
        return invoke(
            service(request).queue_command, task_id, revision, "stop", body.model_dump(mode="json")
        )

    @router.post("/tasks/{task_id}/image-generations/{revision}/manual")
    def manual(task_id: str, revision: int, request: Request):
        """切换人工补图并请求停止原生图任务。"""
        return invoke(service(request).manual, task_id, revision)

    @router.put("/tasks/{task_id}/image-generations/{revision}/bindings")
    def bindings(task_id: str, revision: int, body: BindImagesRequest, request: Request):
        """保存平台 SKU 到稳定视觉规格的显式对应。"""
        return invoke(service(request).bind, task_id, revision, body.bindings)

    @router.post("/tasks/{task_id}/image-generations/{revision}/adopt")
    def adopt(task_id: str, revision: int, body: AdoptImagesRequest, request: Request):
        """按当前商品资料版本采用指定成品。"""
        return invoke(
            service(request).adopt,
            task_id,
            revision,
            explicit=True,
            expected_revision=body.expected_revision,
        )

    @router.get("/tasks/{task_id}/image-generations/{revision}/images/{image_id}")
    def image(task_id: str, revision: int, image_id: str, request: Request, thumbnail: bool = False):
        """代理读取本任务允许的候选图片。"""
        path, mime = invoke(service(request).preview, task_id, revision, image_id,
                            scope=getattr(request.state, "image_scope", None), thumbnail=thumbnail)
        return FileResponse(path, media_type=mime, headers={
            "Cache-Control": "private, max-age=300, must-revalidate",
            "Vary": "Cookie, Authorization, X-API-Key",
        })

    @router.get("/tasks/{task_id}/image-generations/{revision}/originals/{image_id}")
    def original(task_id: str, revision: int, image_id: str, request: Request):
        """下载本地已核验归档的原始成品。"""
        current = service(request)
        value = invoke(current.get, task_id, revision)
        file = value["files"].get(image_id)
        if file is None:
            raise HTTPException(404, "原始成品尚未导入")
        return FileResponse(
            file["original_path"], filename=file["original_path"].rsplit("/", 1)[-1]
        )

    return router
