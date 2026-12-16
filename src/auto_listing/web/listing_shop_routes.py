"""飞书上架来源店铺 registry API。"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from fastapi import APIRouter, HTTPException, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel

from auto_listing.domain.errors import ExternalConfigurationError
from auto_listing.domain.listing_shop import ListingShop, ListingShopCreate, ListingShopPatch
from auto_listing.services.listing_shop_service import ListingShopService
from auto_listing.storage.listing_shops import (
    ListingShopAlreadyExistsError,
    ListingShopNotFoundError,
)


class ListingShopDirectoryEntry(BaseModel):
    """店铺选择器所需的安全摘要。"""

    shop_id: str
    shop_name: str
    auto_receive: bool
    has_source: bool
    account_bound: bool
    member_id: str
    is_active: bool
    has_feishu_app_secret: bool


class ListingShopDirectoryResponse(BaseModel):
    """店铺目录和系统级飞书接收开关。"""

    shops: list[ListingShopDirectoryEntry]
    total: int
    intake_enabled: bool


class ListingShopDetailResponse(ListingShopDirectoryEntry):
    """店铺详情中可安全读取的 Feishu 非密钥字段。"""

    uses_shared_app: bool
    feishu_app_id: str
    feishu_table_id: str
    feishu_ready_field: str
    created_at: str
    updated_at: str


def _service(request: Request) -> ListingShopService:
    """读取应用装配的店铺 service，未装配时返回稳定的 503。"""
    service = getattr(request.app.state, "listing_shop_service", None)
    if service is None:
        raise HTTPException(status_code=503, detail="店铺来源配置服务未启用")
    return service


def _accounts(request: Request, *, enabling_shop_id: str | None = None) -> dict[str, str]:
    """用同一份有效账号清单判断自动接收资格并显示店铺授权状态。"""
    account_provider = getattr(request.app.state, "shop_accounts", None)
    if account_provider is not None:
        accounts = account_provider()
        if enabling_shop_id is not None and enabling_shop_id not in accounts:
            raise HTTPException(422, detail="开启自动接收前请先关联本店的 1688 账号")
        return accounts
    manager = getattr(request.app.state, "shop_credential_manager", None)
    if manager is None:
        return {}
    return {
        credential.shop_id: credential.member_id
        for credential in manager.list_shops(active_only=True)
    }


def _directory_entry(shop: ListingShop, accounts: dict[str, str]) -> ListingShopDirectoryEntry:
    """将 registry 与 1688 凭证绑定状态合并成安全摘要。"""
    return ListingShopDirectoryEntry(
        shop_id=shop.shop_id,
        shop_name=shop.shop_name,
        auto_receive=shop.auto_receive,
        has_source=shop.has_source,
        account_bound=shop.shop_id in accounts,
        member_id=accounts.get(shop.shop_id, ""),
        is_active=shop.is_active,
        has_feishu_app_secret=bool(shop.feishu_app_secret.get_secret_value()),
    )


def _detail(shop: ListingShop, accounts: dict[str, str]) -> ListingShopDetailResponse:
    """构造单店安全详情，不序列化应用密钥或 Base token。"""
    return ListingShopDetailResponse(
        **_directory_entry(shop, accounts).model_dump(),
        uses_shared_app=shop.uses_shared_app,
        feishu_app_id=shop.feishu_app_id,
        feishu_table_id=shop.feishu_table_id,
        feishu_ready_field=shop.feishu_ready_field,
        created_at=shop.created_at.isoformat(),
        updated_at=shop.updated_at.isoformat(),
    )


def _intake_enabled(request: Request) -> bool:
    """读取全局 Feishu 接收开关。"""
    settings = getattr(request.app.state, "settings", None)
    return bool(getattr(settings, "feishu_enabled", False))


class _ListingShopRoute(APIRoute):
    """将店铺配置异常转换为安全响应，避免默认校验错误回显密钥。"""

    def get_route_handler(self) -> Callable[[Request], Awaitable[Response]]:
        """仅在店铺配置路由使用脱敏的错误处理。"""
        route_handler = super().get_route_handler()

        async def handler(request: Request) -> Response:
            """对校验和业务异常返回对应状态码。"""
            try:
                return await route_handler(request)
            except RequestValidationError:
                raise HTTPException(
                    422, detail="店铺配置格式错误，请检查店铺编号和填写内容"
                ) from None
            except ExternalConfigurationError as exc:
                raise HTTPException(422, detail=str(exc)) from exc
            except ListingShopNotFoundError as exc:
                raise HTTPException(404, detail=str(exc)) from exc
            except ListingShopAlreadyExistsError as exc:
                raise HTTPException(409, detail=str(exc)) from exc

        return handler


def create_listing_shop_router() -> APIRouter:
    """创建与 1688 OAuth 店铺管理隔离的飞书来源店铺 API。"""
    router = APIRouter(
        prefix="/api/v2/listing-shops", tags=["listing-shops"], route_class=_ListingShopRoute
    )

    @router.get("", response_model=ListingShopDirectoryResponse)
    def list_listing_shops(request: Request) -> ListingShopDirectoryResponse:
        """列出安全店铺摘要与全局自动接收状态。"""
        shops = _service(request).list_shops()
        accounts = _accounts(request)
        entries = [_directory_entry(shop, accounts) for shop in shops]
        return ListingShopDirectoryResponse(
            shops=entries,
            total=len(entries),
            intake_enabled=_intake_enabled(request),
        )

    @router.get("/{shop_id}", response_model=ListingShopDetailResponse)
    def get_listing_shop(request: Request, shop_id: str) -> ListingShopDetailResponse:
        """读取指定店铺的非密钥配置和授权摘要。"""
        shop = _service(request).get_shop(shop_id)
        return _detail(shop, _accounts(request))

    @router.post(
        "",
        response_model=ListingShopDetailResponse,
        status_code=status.HTTP_201_CREATED,
    )
    def create_listing_shop(request: Request, body: ListingShopCreate) -> ListingShopDetailResponse:
        """新增店铺来源；新店默认不自动接收。"""
        accounts = _accounts(request, enabling_shop_id=body.shop_id if body.auto_receive else None)
        shop = _service(request).create_shop(body)
        return _detail(shop, accounts)

    @router.patch("/{shop_id}", response_model=ListingShopDetailResponse)
    def patch_listing_shop(
        request: Request, shop_id: str, body: ListingShopPatch
    ) -> ListingShopDetailResponse:
        """部分更新已登记店铺，固定 shop_id 不能被修改。"""
        accounts = _accounts(request, enabling_shop_id=shop_id if body.auto_receive else None)
        shop = _service(request).update_shop(shop_id, body)
        return _detail(shop, accounts)

    return router
