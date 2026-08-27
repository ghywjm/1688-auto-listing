"""店铺凭证管理器，负责Token的自动刷新和多店铺管理。"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

import httpx
from pydantic import SecretStr

from auto_listing.domain.errors import AutoListingError
from auto_listing.domain.shop_credential import ShopCredential
from auto_listing.storage.shop_credential_repository import (
    ShopCredentialNotFoundError,
    ShopCredentialRepository,
)

if TYPE_CHECKING:
    from pathlib import Path

logger = logging.getLogger(__name__)


class TokenRefreshError(AutoListingError):
    """Token刷新失败。"""


class ShopCredentialManager:
    """管理多个1688店铺的授权凭证，提供自动刷新和账号轮换功能。"""

    _RETRYABLE_HTTP_ERRORS: tuple[type[httpx.HTTPError], ...] = (
        httpx.ConnectError,
        httpx.ConnectTimeout,
        httpx.ReadTimeout,
        httpx.WriteTimeout,
        httpx.PoolTimeout,
    )
    _MAX_REFRESH_RETRIES = 2
    _RETRY_BACKOFF_SECONDS = 1.0

    def __init__(
        self,
        repository: ShopCredentialRepository,
        http_client: httpx.Client,
    ) -> None:
        """初始化凭证管理器。"""
        self.repository = repository
        self.http_client = http_client
        self._refresh_threshold = timedelta(hours=2)  # 提前2小时刷新

    def get_valid_token(self, shop_id: str) -> str:
        """获取有效的access_token，如果即将过期则自动刷新。"""
        credential = self.repository.load(shop_id)

        if not credential.is_active:
            raise TokenRefreshError(f"店铺 {shop_id} 已被禁用")

        # 检查是否需要刷新
        now = datetime.utcnow()
        if credential.access_token_expires_at - now < self._refresh_threshold:
            logger.info(f"Token即将过期，自动刷新: {shop_id}")
            credential = self._refresh_token(credential)

        return credential.access_token.get_secret_value()

    def get_credential(self, shop_id: str) -> ShopCredential:
        """获取店铺凭证对象。"""
        return self.repository.load(shop_id)

    def list_shops(self, active_only: bool = True) -> list[ShopCredential]:
        """列出所有店铺凭证。"""
        return self.repository.list_all(active_only=active_only)

    def add_shop(
        self,
        shop_id: str,
        shop_name: str,
        app_key: str,
        app_secret: str,
        oauth_response: dict,
    ) -> ShopCredential:
        """添加新店铺凭证。

        Args:
            shop_id: 店铺唯一标识
            shop_name: 店铺名称
            app_key: 应用Key
            app_secret: 应用密钥
            oauth_response: OAuth getToken接口返回的JSON

        Returns:
            保存后的店铺凭证
        """
        # 解析OAuth响应
        access_token = oauth_response["access_token"]
        refresh_token = oauth_response["refresh_token"]
        expires_in = int(oauth_response["expires_in"])  # 秒
        member_id = oauth_response["memberId"]

        # 解析refresh_token过期时间
        refresh_token_timeout = oauth_response.get("refresh_token_timeout", "")
        if refresh_token_timeout:
            # 格式: "20260820120000+0800"
            refresh_expires_at = datetime.strptime(
                refresh_token_timeout[:14], "%Y%m%d%H%M%S"
            )
        else:
            # 默认6个月
            refresh_expires_at = datetime.utcnow() + timedelta(days=180)

        now = datetime.utcnow()
        credential = ShopCredential(
            shop_id=shop_id,
            shop_name=shop_name,
            member_id=member_id,
            app_key=app_key,
            app_secret=SecretStr(app_secret),
            access_token=SecretStr(access_token),
            refresh_token=SecretStr(refresh_token),
            access_token_expires_at=now + timedelta(seconds=expires_in),
            refresh_token_expires_at=refresh_expires_at,
            is_active=True,
            created_at=now,
            updated_at=now,
            last_refresh_at=None,
        )

        self.repository.save(credential)
        logger.info(f"成功添加店铺凭证: {shop_id} ({shop_name})")
        return credential

    def update_shop(
        self,
        shop_id: str,
        oauth_response: dict,
    ) -> ShopCredential:
        """更新店铺凭证（用于手动更换refresh_token）。"""
        credential = self.repository.load(shop_id)

        # 更新token信息
        access_token = oauth_response["access_token"]
        refresh_token = oauth_response["refresh_token"]
        expires_in = int(oauth_response["expires_in"])

        refresh_token_timeout = oauth_response.get("refresh_token_timeout", "")
        if refresh_token_timeout:
            refresh_expires_at = datetime.strptime(
                refresh_token_timeout[:14], "%Y%m%d%H%M%S"
            )
        else:
            refresh_expires_at = datetime.utcnow() + timedelta(days=180)

        now = datetime.utcnow()
        credential.access_token = SecretStr(access_token)
        credential.refresh_token = SecretStr(refresh_token)
        credential.access_token_expires_at = now + timedelta(seconds=expires_in)
        credential.refresh_token_expires_at = refresh_expires_at
        credential.updated_at = now

        self.repository.save(credential)
        logger.info(f"成功更新店铺凭证: {shop_id}")
        return credential

    def delete_shop(self, shop_id: str) -> None:
        """删除店铺凭证。"""
        self.repository.delete(shop_id)
        logger.info(f"已删除店铺凭证: {shop_id}")

    def set_shop_active(self, shop_id: str, is_active: bool) -> None:
        """设置店铺的启用状态。"""
        self.repository.set_active(shop_id, is_active)
        status = "启用" if is_active else "禁用"
        logger.info(f"已{status}店铺: {shop_id}")

    def refresh_shop_token(self, shop_id: str) -> ShopCredential:
        """手动刷新指定店铺的token。"""
        credential = self.repository.load(shop_id)
        return self._refresh_token(credential)

    def refresh_all_shops(self) -> dict[str, str]:
        """批量刷新所有需要刷新的店铺token。

        Returns:
            店铺刷新结果 {shop_id: "success" | "skipped" | "error: ..."}
        """
        results = {}
        now = datetime.utcnow()

        for credential in self.repository.list_all(active_only=True):
            shop_id = credential.shop_id

            # 判断是否需要刷新
            if credential.access_token_expires_at - now >= self._refresh_threshold:
                results[shop_id] = "skipped"
                continue

            try:
                self._refresh_token(credential)
                results[shop_id] = "success"
            except Exception as e:
                error_msg = f"error: {e}"
                results[shop_id] = error_msg
                logger.error(f"店铺 {shop_id} token刷新失败: {e}")

        return results

    def _refresh_token(self, credential: ShopCredential) -> ShopCredential:
        """调用1688 OAuth API刷新access_token，连接级错误自动重试。

        后台线程每 7200 秒复用同一个全局 httpx.Client，连接池里的 keep-alive
        socket 可能因中间设备空闲回收而出现 ECONNREFUSED。重试可以让这种
        瞬时错误自愈，避免任务被误标失败。
        """
        last_error: TokenRefreshError | None = None
        for attempt in range(self._MAX_REFRESH_RETRIES + 1):
            try:
                return self._call_token_api(credential)
            except httpx.HTTPError as exc:
                wrapped = TokenRefreshError(f"网络请求失败: {exc}")
                wrapped.__cause__ = exc
                last_error = wrapped
                if not isinstance(exc, self._RETRYABLE_HTTP_ERRORS):
                    raise wrapped from exc
                if attempt >= self._MAX_REFRESH_RETRIES:
                    logger.warning(
                        "店铺 %s token刷新连接错误已达上限 (%d) 次，仍失败: %s",
                        credential.shop_id,
                        self._MAX_REFRESH_RETRIES + 1,
                        exc,
                    )
                    raise wrapped from exc
                logger.info(
                    "店铺 %s token刷新遇到瞬时连接错误，%ss 后重试 (%d/%d): %s",
                    credential.shop_id,
                    self._RETRY_BACKOFF_SECONDS,
                    attempt + 1,
                    self._MAX_REFRESH_RETRIES,
                    exc,
                )
                time.sleep(self._RETRY_BACKOFF_SECONDS)
            except Exception as exc:
                raise TokenRefreshError(f"刷新token时发生错误: {exc}") from exc
        if last_error is not None:
            raise last_error
        raise TokenRefreshError("刷新token时发生未知错误")

    def _call_token_api(self, credential: ShopCredential) -> ShopCredential:
        """单次调用1688 OAuth API，不做重试也不包装网络异常。"""
        url = f"https://gw.open.1688.com/openapi/param2/1/system.oauth2/getToken/{credential.app_key}"

        data = {
            "grant_type": "refresh_token",
            "client_id": credential.app_key,
            "client_secret": credential.app_secret.get_secret_value(),
            "refresh_token": credential.refresh_token.get_secret_value(),
        }

        response = self.http_client.post(url, data=data, timeout=10.0)
        response.raise_for_status()
        result = response.json()

        # 检查返回结果
        if not result.get("access_token"):
            raise TokenRefreshError(
                f"刷新失败: {result.get('errorCode', 'unknown')} - "
                f"{result.get('errorMessage', 'No error message')}"
            )

        # 更新凭证
        new_access_token = result["access_token"]
        expires_in = int(result.get("expires_in", 36000))

        # refresh_token可能会更新
        new_refresh_token = result.get("refresh_token")
        if new_refresh_token:
            credential.refresh_token = SecretStr(new_refresh_token)

            # 更新refresh_token过期时间
            refresh_token_timeout = result.get("refresh_token_timeout", "")
            if refresh_token_timeout:
                credential.refresh_token_expires_at = datetime.strptime(
                    refresh_token_timeout[:14], "%Y%m%d%H%M%S"
                )

        now = datetime.utcnow()
        credential.access_token = SecretStr(new_access_token)
        credential.access_token_expires_at = now + timedelta(seconds=expires_in)
        credential.updated_at = now
        credential.last_refresh_at = now

        self.repository.save(credential)
        logger.info(f"Token刷新成功: {credential.shop_id}")
        return credential


def build_shop_credential_manager(
    database_path: Path,
    http_client: httpx.Client,
) -> ShopCredentialManager:
    """构建店铺凭证管理器。

    Args:
        database_path: SQLite数据库文件路径
        http_client: HTTP客户端

    Returns:
        店铺凭证管理器实例
    """
    repository = ShopCredentialRepository(database_path)
    return ShopCredentialManager(repository, http_client)
