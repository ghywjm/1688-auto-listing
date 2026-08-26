"""店铺凭证管理API路由。"""

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from auto_listing.services.shop_credential_manager import (
    ShopCredentialManager,
    TokenRefreshError,
)
from auto_listing.storage.shop_credential_repository import ShopCredentialNotFoundError


class OAuthResponse(BaseModel):
    """OAuth getToken接口返回的响应。"""

    access_token: str
    refresh_token: str
    expires_in: str
    memberId: str
    refresh_token_timeout: str | None = None
    aliId: str | None = None
    resource_owner: str | None = None


class AddShopRequest(BaseModel):
    """添加店铺请求。"""

    shop_id: str = Field(..., description="店铺唯一标识")
    shop_name: str = Field(..., description="店铺名称")
    app_key: str = Field(..., description="应用Key")
    app_secret: str = Field(..., description="应用密钥")
    oauth_response: OAuthResponse = Field(..., description="OAuth授权响应")


class UpdateShopRequest(BaseModel):
    """更新店铺请求。"""

    oauth_response: OAuthResponse = Field(..., description="新的OAuth授权响应")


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
    )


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

    @router.post("", response_model=ShopCredentialResponse, status_code=201)
    def add_shop(request: Request, body: AddShopRequest) -> ShopCredentialResponse:
        """添加新店铺。"""
        manager: ShopCredentialManager = request.app.state.shop_credential_manager
        if manager is None:
            raise HTTPException(status_code=503, detail="店铺管理服务未启用")

        try:
            credential = manager.add_shop(
                shop_id=body.shop_id,
                shop_name=body.shop_name,
                app_key=body.app_key,
                app_secret=body.app_secret,
                oauth_response=body.oauth_response.model_dump(),
            )
            return _to_response(credential)
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"添加店铺失败: {e}")

    @router.put("/{shop_id}", response_model=ShopCredentialResponse)
    def update_shop(
        request: Request, shop_id: str, body: UpdateShopRequest
    ) -> ShopCredentialResponse:
        """更新店铺凭证（手动更换refresh_token）。"""
        manager: ShopCredentialManager = request.app.state.shop_credential_manager
        if manager is None:
            raise HTTPException(status_code=503, detail="店铺管理服务未启用")

        try:
            credential = manager.update_shop(
                shop_id=shop_id,
                oauth_response=body.oauth_response.model_dump(),
            )
            return _to_response(credential)
        except ShopCredentialNotFoundError:
            raise HTTPException(status_code=404, detail=f"店铺不存在: {shop_id}")
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"更新店铺失败: {e}")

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
