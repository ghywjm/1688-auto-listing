"""统一确定本次请求的店铺，并在进入业务路由前校验资源归属。"""

from fastapi import HTTPException, Request

from auto_listing.domain.errors import InvalidJobIdError, TaskNotFoundError
from auto_listing.storage.database import is_postgres
from auto_listing.storage.listing_shops import ListingShopNotFoundError


def require_image_shop(request: Request) -> None:
    """指定版本的图片读取用一次查询完成实时授权，写操作沿用完整校验。"""
    state = request.app.state
    images = state.image_generation_repository
    revision = request.path_params.get("revision")
    if (request.method != "GET" or revision is None or state.listing_shop_service is None
            or not is_postgres(getattr(images, "database", None))):
        return require_shop(request)
    shop_id = request.query_params.get("shop_id", "jumiao")
    try:
        revision = int(revision)
    except ValueError as exc:
        raise HTTPException(422, "生成版本应为整数") from exc
    scope = images.image_scope(shop_id, request.path_params["task_id"], revision)
    if scope is None:
        raise HTTPException(404, "生图版本不存在")
    if not scope["is_active"]:
        raise HTTPException(409, "店铺已停用，请切换店铺")
    request.state.shop_id = shop_id
    request.state.image_scope = scope


def require_shop(request: Request) -> None:
    """未启用店铺目录的旧应用仍可读取全部历史任务。"""
    state = request.app.state
    shops = getattr(state, "listing_shop_service", None)
    if shops is None:
        request.state.shop_id = None
        return

    shop_id = request.query_params.get("shop_id", "jumiao")
    try:
        shop = shops.get_shop(shop_id)
    except ListingShopNotFoundError as exc:
        raise HTTPException(404, "店铺不存在") from exc
    if not shop.is_active:
        raise HTTPException(409, "店铺已停用，请切换店铺")
    request.state.shop_id = shop.shop_id

    task_id = request.path_params.get("task_id")
    if task_id:
        try:
            task = state.task_repository.load(task_id)
        except InvalidJobIdError as exc:
            raise HTTPException(400, str(exc)) from exc
        except TaskNotFoundError as exc:
            raise HTTPException(404, "任务不存在") from exc
        if task.shop_id != shop.shop_id:
            raise HTTPException(404, "任务不存在")
        request.state.shop_task = task

    session_id = request.path_params.get("session_id")
    run_id = request.path_params.get("run_id")
    if session_id or run_id:
        sessions = state.agent_session_repository
        if sessions is None:
            raise HTTPException(503, "会话仓储尚未配置")
        if run_id:
            run = sessions.load_agent_run(run_id)
            if run is None or (session_id and run.session_id != session_id):
                raise HTTPException(404, "运行记录不存在")
            session_id = run.session_id
        try:
            session = sessions.load(session_id)
        except KeyError as exc:
            raise HTTPException(404, "会话不存在") from exc
        if session.shop_id != shop.shop_id:
            raise HTTPException(404, "运行记录不存在" if run_id else "会话不存在")
        request.state.shop_session = session


def check_body_shop(request: Request, shop_id: str | None) -> None:
    """查询参数指定当前店铺，写入时拒绝来自另一店铺的表单。"""
    selected = request.state.shop_id
    if selected is not None and shop_id is not None and selected != shop_id:
        raise HTTPException(409, "提交内容与当前店铺不一致，请切换店铺后重试")


def shop_runtime(request: Request):
    """在一次请求内共用当前店铺的工作流和平台账号。"""
    factory = getattr(request.app.state, "shop_runtime_factory", None)
    if factory is None:
        return request.app.state
    if not hasattr(request.state, "shop_runtime"):
        request.state.shop_runtime = factory(request.state.shop_id)
    return request.state.shop_runtime
