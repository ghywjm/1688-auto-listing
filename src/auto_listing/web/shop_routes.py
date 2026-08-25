"""店铺凭证管理API路由。"""

from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from auto_listing.services.shop_credential_manager import (
    ShopCredentialManager,
    TokenRefreshError,
)
from auto_listing.storage.shop_credential_repository import ShopCredentialNotFoundError


class ImportRefreshTokenRequest(BaseModel):
    """使用服务器保管的应用凭证导入店铺长效令牌。"""

    shop_id: str = Field(min_length=1)
    shop_name: str = Field(min_length=1)
    refresh_token: str = Field(min_length=1)


class ShopCredentialResponse(BaseModel):
    """店铺凭证响应。"""

    shop_id: str
    shop_name: str
    member_id: str
    app_key: str
    access_token_expires_at: str
    refresh_token_expires_at: str
    is_active: bool
    created_at: str
    updated_at: str
    last_refresh_at: str | None
    authorization_status: str


class ShopListResponse(BaseModel):
    """店铺列表响应。"""

    shops: list[ShopCredentialResponse]
    total: int


class RefreshResultResponse(BaseModel):
    """批量刷新结果响应。"""

    results: dict[str, str]
    success_count: int
    error_count: int
    skipped_count: int


def _to_response(credential: Any) -> ShopCredentialResponse:
    """将ShopCredential转换为响应格式。"""
    return ShopCredentialResponse(
        shop_id=credential.shop_id,
        shop_name=credential.shop_name,
        member_id=credential.member_id,
        app_key=credential.app_key,
        access_token_expires_at=credential.access_token_expires_at.isoformat(),
        refresh_token_expires_at=credential.refresh_token_expires_at.isoformat(),
        is_active=credential.is_active,
        created_at=credential.created_at.isoformat(),
        updated_at=credential.updated_at.isoformat(),
        last_refresh_at=(
            credential.last_refresh_at.isoformat()
            if credential.last_refresh_at
            else None
        ),
        authorization_status=_authorization_status(credential),
    )


def _authorization_status(credential: Any) -> str:
    """返回不泄漏令牌内容的可操作授权状态。"""
    if not credential.is_active:
        return "disabled"
    if credential.refresh_token.get_secret_value() == "PLACEHOLDER_REFRESH_TOKEN":
        return "reauthorization_required"
    now = datetime.utcnow()
    if credential.refresh_token_expires_at <= now:
        return "reauthorization_required"
    if credential.access_token_expires_at <= now:
        return "refresh_required"
    return "valid"


def _configured_secret(settings: Any, name: str) -> str:
    """只在服务端解密应用凭证。"""
    value = getattr(settings, name, None)
    return value.get_secret_value().strip() if value is not None else ""


def create_shop_router() -> APIRouter:
    """创建店铺管理路由。"""
    router = APIRouter(prefix="/api/v2/shops", tags=["shops"])

    @router.get("", response_model=ShopListResponse)
    def list_shops(request: Request, active_only: bool = True) -> ShopListResponse:
        """列出所有店铺。"""
        manager: ShopCredentialManager = request.app.state.shop_credential_manager
        if manager is None:
            raise HTTPException(status_code=503, detail="店铺管理服务未启用")

        credentials = manager.list_shops(active_only=active_only)
        shops = [_to_response(c) for c in credentials]

        return ShopListResponse(
            shops=shops,
            total=len(shops),
        )

    @router.post(
        "/import-refresh-token",
        response_model=ShopCredentialResponse,
        status_code=201,
    )
    def import_refresh_token(
        request: Request,
        body: ImportRefreshTokenRequest,
    ) -> ShopCredentialResponse:
        """导入并立即验证店铺长效令牌。"""
        manager: ShopCredentialManager = request.app.state.shop_credential_manager
        if manager is None:
            raise HTTPException(status_code=503, detail="店铺管理服务未启用")
        settings = request.app.state.settings
        app_key = _configured_secret(settings, "alibaba_app_key")
        app_secret = _configured_secret(settings, "alibaba_app_secret")
        if not app_key or not app_secret:
            raise HTTPException(
                status_code=503,
                detail="服务器未配置 1688 App Key/App Secret",
            )
        try:
            credential = manager.import_refresh_token(
                shop_id=body.shop_id,
                shop_name=body.shop_name,
                app_key=app_key,
                app_secret=app_secret,
                refresh_token=body.refresh_token,
            )
            return _to_response(credential)
        except TokenRefreshError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.get("/{shop_id}", response_model=ShopCredentialResponse)
    def get_shop(request: Request, shop_id: str) -> ShopCredentialResponse:
        """获取指定店铺的详情。"""
        manager: ShopCredentialManager = request.app.state.shop_credential_manager
        if manager is None:
            raise HTTPException(status_code=503, detail="店铺管理服务未启用")

        try:
            credential = manager.get_credential(shop_id)
            return _to_response(credential)
        except ShopCredentialNotFoundError:
            raise HTTPException(status_code=404, detail=f"店铺不存在: {shop_id}")

    @router.delete("/{shop_id}", status_code=204)
    def delete_shop(request: Request, shop_id: str) -> None:
        """删除店铺。"""
        manager: ShopCredentialManager = request.app.state.shop_credential_manager
        if manager is None:
            raise HTTPException(status_code=503, detail="店铺管理服务未启用")

        try:
            manager.delete_shop(shop_id)
        except ShopCredentialNotFoundError:
            raise HTTPException(status_code=404, detail=f"店铺不存在: {shop_id}")

    @router.patch("/{shop_id}/active", response_model=ShopCredentialResponse)
    def set_shop_active(
        request: Request, shop_id: str, is_active: bool
    ) -> ShopCredentialResponse:
        """设置店铺的启用状态。"""
        manager: ShopCredentialManager = request.app.state.shop_credential_manager
        if manager is None:
            raise HTTPException(status_code=503, detail="店铺管理服务未启用")

        try:
            manager.set_shop_active(shop_id, is_active)
            credential = manager.get_credential(shop_id)
            return _to_response(credential)
        except ShopCredentialNotFoundError:
            raise HTTPException(status_code=404, detail=f"店铺不存在: {shop_id}")

    @router.post("/{shop_id}/refresh", response_model=ShopCredentialResponse)
    def refresh_shop_token(
        request: Request, shop_id: str
    ) -> ShopCredentialResponse:
        """手动刷新指定店铺的token。"""
        manager: ShopCredentialManager = request.app.state.shop_credential_manager
        if manager is None:
            raise HTTPException(status_code=503, detail="店铺管理服务未启用")

        try:
            credential = manager.refresh_shop_token(shop_id)
            return _to_response(credential)
        except ShopCredentialNotFoundError:
            raise HTTPException(status_code=404, detail=f"店铺不存在: {shop_id}")
        except TokenRefreshError as e:
            raise HTTPException(status_code=400, detail=f"刷新失败: {e}")

    @router.post("/refresh-all", response_model=RefreshResultResponse)
    def refresh_all_shops(request: Request) -> RefreshResultResponse:
        """批量刷新所有需要刷新的店铺token。"""
        manager: ShopCredentialManager = request.app.state.shop_credential_manager
        if manager is None:
            raise HTTPException(status_code=503, detail="店铺管理服务未启用")

        results = manager.refresh_all_shops()

        success_count = sum(1 for v in results.values() if v == "success")
        error_count = sum(1 for v in results.values() if v.startswith("error"))
        skipped_count = sum(1 for v in results.values() if v == "skipped")

        return RefreshResultResponse(
            results=results,
            success_count=success_count,
            error_count=error_count,
            skipped_count=skipped_count,
        )

    return router
