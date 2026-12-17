"""同一任务的完整商品资料、校验与明确发布接口。"""

import re

import httpx
from fastapi import APIRouter, HTTPException, Request, UploadFile, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, JsonValue
from auto_listing.web.shop_scope import shop_runtime

from auto_listing.domain.errors import (
    AlibabaApiError,
    AlibabaResponseError,
    CategorySelectionError,
    DraftNotFoundError,
    PublishPreconditionError,
    RevisionConflictError,
    TaskNotFoundError,
    PublishUnknownError,
    PublishRejectedError,
    AssetValidationError,
    UnsupportedCategoryTypeError,
)


class SaveReviewRequest(BaseModel):
    """携带人工修改字段和预期版本。"""
    expected_revision: int = Field(ge=0)
    changes: dict[str, JsonValue]


class ReviewVersionRequest(BaseModel):
    """指定操作所依据的审核资料版本。"""
    expected_revision: int = Field(ge=0)


class ReviewCategoryRequest(ReviewVersionRequest):
    """指定要切换的类目和资料版本。"""
    category_id: int = Field(gt=0)


class PublishReviewRequest(ReviewVersionRequest):
    """明确授权父图使用当前资料版本继续执行。"""

    confirmed: bool


def create_listing_review_router():
    """注册商品资料审核及素材路由。"""
    router = APIRouter(prefix="/api/v2/tasks/{task_id}/review")

    def service(request):
        """获取请求店铺对应的审核服务。"""
        value = shop_runtime(request).listing_review_service
        if value is None:
            raise HTTPException(503, "商品资料服务尚未配置")
        return value

    def invoke(fn, *args):
        """将业务异常转换为审核接口响应。"""
        try:
            return fn(*args)
        except (DraftNotFoundError, TaskNotFoundError) as exc:
            raise HTTPException(404, str(exc)) from exc
        except (RevisionConflictError, PublishPreconditionError) as exc:
            raise HTTPException(409, str(exc)) from exc
        except PublishUnknownError as exc:
            raise HTTPException(409, str(exc)) from exc
        except (
            PublishRejectedError,
            AssetValidationError,
            CategorySelectionError,
            UnsupportedCategoryTypeError,
        ) as exc:
            raise HTTPException(422, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @router.get("")
    def get_review(task_id: str, request: Request):
        """读取资料及工作流执行状态。"""
        current = service(request)
        repo = request.app.state.agent_session_repository
        session = repo.find_session_by_task_id(task_id, shop_id=request.state.shop_id) if repo else None
        run = repo.latest_agent_run(session.session_id) if session else None
        if not current.artifacts.exists(task_id, "listing_review.json"):
            if run is not None and run.status.value in {
                "FAILED",
                "SUCCEEDED",
                "COMPLETED",
                "WAITING_USER",
            }:
                result = dict(run.result or {})
                result.update({"task_id": task_id, "goal": session.goal})
                if run.error:
                    result["error"] = run.error
                current.capture(result, force=run.status.value == "FAILED")
        if session and current.artifacts.exists(task_id, "listing_review.json"):
            task = current.tasks.load(task_id)
            current.remember_context(
                task_id,
                session.product_context.model_dump(mode="json"),
                collection_complete=bool(
                    run
                    and run.status.value in {"FAILED", "COMPLETED", "SUCCEEDED"}
                    and task.state.value in {"REVIEW_REQUIRED", "DRAFT_READY", "READY_FOR_PUBLISH"}
                ),
            )
        return invoke(current.get, task_id)

    @router.patch("")
    def save_review(task_id: str, body: SaveReviewRequest, request: Request):
        """持久化当前任务的人工修改。"""
        return invoke(service(request).save, task_id, body.expected_revision, body.changes)

    @router.post("/category")
    def set_category(task_id: str, body: ReviewCategoryRequest, request: Request):
        """按指定版本切换类目。"""
        try:
            return invoke(
                service(request).select_category, task_id, body.expected_revision, body.category_id
            )
        except (AlibabaApiError, AlibabaResponseError) as exc:
            raise HTTPException(502, "无法读取 1688 类目表单，请检查当前店铺授权后重试") from exc

    @router.post("/input-category")
    def input_category(task_id: str, body: ReviewVersionRequest, request: Request):
        """根据输入资料恢复类目。"""
        return invoke(service(request).resolve_input_category, task_id, body.expected_revision)

    @router.post("/assemble")
    def assemble(task_id: str, body: ReviewVersionRequest, request: Request):
        """将当前审核资料组装为草稿。"""
        return invoke(service(request).assemble, task_id, body.expected_revision)

    @router.get("/schema")
    def get_schema(task_id: str, request: Request):
        """读取当前商品的类目规则。"""
        current = service(request)
        invoke(current.get, task_id)
        for path in ("review/schema.raw.json", "schema/preflight.raw.json", "schema.raw.json"):
            if current.artifacts.exists(task_id, path):
                from auto_listing.services.schema_service import parse_schema

                review = current.get(task_id)
                raw = current.artifacts.read_json(task_id, path)
                if review.product.category is None:
                    return {}
                normalized = parse_schema(
                    raw,
                    category_id=review.product.category.category_id,
                    scene=review.product.category.scene,
                )
                return {"raw_schema": raw, "normalized_schema": normalized.model_dump(mode="json")}
        return {}

    @router.get("/peers")
    def peers(task_id: str, request: Request):
        """仅展示当前任务关联的图搜结果，不触发采集或登录恢复。"""
        current = service(request)
        review = invoke(current.get, task_id)
        peer_id = (review.candidates.get("attributes") or {}).get("peer_task_id")
        if not peer_id:
            return []
        if current.peer_collector is None:
            raise HTTPException(503, "同行采集服务未配置")
        try:
            result = current.peer_collector.poll(peer_id).get("result") or {}
        except (httpx.HTTPError, ValueError) as exc:
            raise HTTPException(502, "暂时无法读取本次同行记录") from exc
        rows = []
        for item in [*result.get("products", []), *result.get("skipped_products", [])]:
            category = item.get("category") or {}
            offer = str(item.get("offer_id") or "")
            rows.append({
                "rank": item.get("search_rank"),
                "title": item.get("title") or offer,
                "url": f"https://detail.1688.com/offer/{offer}.html" if offer.isdecimal() else None,
                "sales": item.get("sales_display_text"),
                "category": category.get("observed_leaf_category"),
                "path": category.get("category_path"),
                "reason": item.get("skip_reason"),
            })
        return sorted(rows, key=lambda row: row["rank"] or float("inf"))

    @router.get("/categories")
    def categories(task_id: str, request: Request, keyword: str = Query(min_length=1)):
        """按关键词查找类目候选。"""
        current = service(request)
        current.tasks.load(task_id)
        if current.category_service is None:
            raise HTTPException(503, "类目服务未配置")
        try:
            return invoke(current.category_service.search, keyword)
        except (AlibabaApiError, AlibabaResponseError) as exc:
            raise HTTPException(502, "无法搜索 1688 类目，请检查当前店铺授权后重试") from exc

    @router.get("/customization")
    def customization(task_id: str, request: Request):
        """查询本店当前类目可选的定制服务。"""
        current = service(request)
        review = invoke(current.get, task_id)
        gateway = shop_runtime(request).workflow_customization_service
        if gateway is None or review.product.category is None:
            raise HTTPException(409, "请选择类目并配置定制服务")
        from auto_listing.services.customization_service import (
            extract_category_path,
            normalize_custom_query,
        )

        category = review.product.category
        raw = gateway.get_schema(category.category_id, category.scene)
        path = extract_category_path(raw, category.category_id)
        return normalize_custom_query(
            gateway.query_custom_services(None, *path),
            category_id=category.category_id,
            category_path=path,
        )

    @router.get("/logistics")
    def logistics(task_id: str, request: Request, address_id: int | None = None):
        """查询当前店铺的地址和运费模板。"""
        current = service(request)
        review = invoke(current.get, task_id)
        gateway = shop_runtime(request).workflow_logistics_service
        if gateway is None or review.product.category is None:
            raise HTTPException(409, "请选择类目并配置物流服务")
        from auto_listing.web.logistics_routes import _normalize_address, _normalize_template_option

        addresses = [_normalize_address(a) for a in gateway.list_send_goods_addresses()]
        templates = (
            [
                _normalize_template_option(t)
                for t in gateway.get_freight_templates(
                    review.product.category.category_id, address_id
                )
            ]
            if address_id
            else []
        )
        return {"addresses": addresses, "templates": templates}

    @router.get("/asset")
    def asset(task_id: str, request: Request, source: str):
        """读取当前任务引用的素材。"""
        from pathlib import Path

        current = service(request)
        invoke(current.get, task_id)
        root = (current.artifacts.root / task_id).resolve()
        path = Path(source).resolve()
        if (
            not path.is_relative_to(root)
            or path.suffix.lower() not in {".jpg", ".jpeg", ".png", ".webp"}
            or not path.is_file()
        ):
            raise HTTPException(404, "图片不存在")
        return FileResponse(path)

    @router.post("/prepare")
    def prepare(task_id: str, body: ReviewVersionRequest, request: Request):
        """生成当前版本的预检结果。"""
        return invoke(service(request).prepare, task_id, body.expected_revision)

    async def confirm_review(task_id, body, request, *, publish=False):
        """按当前资料版本恢复父图，明确发布时同时记录发布授权。"""
        if not body.confirmed:
            raise HTTPException(422, "请明确确认当前版本")
        repo = request.app.state.agent_session_repository
        session = repo.find_session_by_task_id(task_id, shop_id=request.state.shop_id) if repo else None
        if session is None:
            raise HTTPException(409, "任务没有可恢复的父图 Session")
        from auto_listing.services.agent_run_scheduler import AgentRunAlreadyActiveError
        from auto_listing.services.agent_session_command_service import AgentSessionCommandError

        try:
            return await request.app.state.agent_session_command_service.confirm_review(
                session.session_id,
                body.expected_revision,
                publish=publish,
            )
        except (
            AgentRunAlreadyActiveError,
            AgentSessionCommandError,
            RevisionConflictError,
            PublishPreconditionError,
        ) as exc:
            raise HTTPException(409, str(exc)) from exc

    @router.post("/confirm", status_code=202)
    async def confirm(task_id: str, body: PublishReviewRequest, request: Request):
        """沿当前发布策略确认资料并继续父图。"""
        return await confirm_review(task_id, body, request)

    @router.post("/publish", status_code=202)
    async def publish(task_id: str, body: PublishReviewRequest, request: Request):
        """明确授权当前资料完成组装和发布。"""
        return await confirm_review(task_id, body, request, publish=True)

    @router.post("/candidates/attributes/keep")
    def keep_attributes(task_id: str, body: ReviewVersionRequest, request: Request):
        """保留现有类目和属性，允许继续编辑。"""
        return invoke(service(request).keep_current_attributes, task_id, body.expected_revision)

    @router.post("/candidates/{capability}/adopt")
    def adopt(task_id: str, capability: str, body: ReviewVersionRequest, request: Request):
        """将选定能力的重试候选明确应用到商品资料。"""
        return invoke(
            service(request).adopt_capability, task_id, body.expected_revision, capability
        )

    @router.post("/media")
    async def upload(task_id: str, request: Request, file: UploadFile):
        """接收审核页上传的图片。"""
        content = await file.read(20 * 1024 * 1024 + 1)
        if len(content) > 20 * 1024 * 1024:
            raise HTTPException(413, "图片不能超过 20 MB")
        from starlette.concurrency import run_in_threadpool

        try:
            return await run_in_threadpool(invoke, service(request).upload_image, task_id, content)
        except OSError as exc:
            raise HTTPException(422, "图片格式损坏或不受支持") from exc

    @router.get("/media/{name}")
    def media(task_id: str, name: str, request: Request):
        """按受限文件名读取审核图片。"""
        if not re.fullmatch(r"[a-f0-9]{64}\.(jpg|png|webp)", name):
            raise HTTPException(404, "素材不存在")
        current = service(request)
        invoke(current.get, task_id)
        path = current.artifacts._resolve_path(task_id, f"review/media/{name}")
        if not path.is_file():
            raise HTTPException(404, "素材不存在")
        return FileResponse(path)

    return router
