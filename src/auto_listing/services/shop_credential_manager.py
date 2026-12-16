"""店铺凭证管理器，负责Token的自动刷新和多店铺管理。"""

from __future__ import annotations

import logging
import time
from datetime import UTC, datetime, timedelta

import httpx
from pydantic import SecretStr

from auto_listing.application.ports import ShopCredentialRepositoryPort
from auto_listing.domain.errors import AutoListingError
from auto_listing.domain.shop_credential import ShopCredential

logger = logging.getLogger(__name__)


class TokenRefreshError(AutoListingError):
    """Token刷新失败。"""


class ShopAccountConflictError(TokenRefreshError):
    """拒绝使用另一 1688 会员的凭证覆盖既有店铺授权。"""


def _check_member(response: dict, bound_member_id: str | None) -> str:
    """核对授权归属，错误信息不包含平台响应或账号标识。"""
    member_id = response.get("memberId")
    if not isinstance(member_id, str) or not member_id.strip():
        raise ValueError("授权信息缺少有效的 1688 会员编号")
    member_id = member_id.strip()
    if bound_member_id and member_id != bound_member_id:
        raise ShopAccountConflictError("1688 账号与该店铺已绑定的账号不一致，已保留原授权")
    return member_id


def _utc_credential(credential: ShopCredential) -> ShopCredential:
    """统一仓储时间为 UTC，旧版 SQLite 的无时区时间按 UTC 解读。"""
    times = {}
    for field in (
        "access_token_expires_at",
        "refresh_token_expires_at",
        "created_at",
        "updated_at",
        "last_refresh_at",
    ):
        value = getattr(credential, field)
        if value is not None:
            times[field] = value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)
    return credential.model_copy(update=times)


def _refresh_expiry(response: dict, default: datetime) -> datetime:
    """按 1688 返回的时区换算有效期，旧式十四位时间沿用 UTC 语义。"""
    value = response.get("refresh_token_timeout")
    if not value:
        return default
    if len(value) == 14:
        value += "+0000"
    return datetime.strptime(value, "%Y%m%d%H%M%S%z").astimezone(UTC)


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
        repository: ShopCredentialRepositoryPort,
        http_client: httpx.Client,
    ) -> None:
        """初始化凭证管理器。"""
        self.repository = repository
        self.http_client = http_client
        self._refresh_threshold = timedelta(hours=2)  # 提前2小时刷新

    def get_valid_token(self, shop_id: str) -> str:
        """获取有效的access_token，如果即将过期则自动刷新。"""
        credential = self.get_credential(shop_id)

        if not credential.is_active:
            raise TokenRefreshError(f"店铺 {shop_id} 已被禁用")

        # 检查是否需要刷新
        now = datetime.now(UTC)
        if credential.access_token_expires_at - now < self._refresh_threshold:
            logger.info(f"Token即将过期，自动刷新: {shop_id}")
            credential = self._refresh_token(credential)

        return credential.access_token.get_secret_value()

    def get_credential(self, shop_id: str) -> ShopCredential:
        """获取店铺凭证对象。"""
        return _utc_credential(self.repository.load(shop_id))

    def list_shops(self, active_only: bool = True) -> list[ShopCredential]:
        """列出所有店铺凭证。"""
        return [_utc_credential(item) for item in self.repository.list_all(active_only=active_only)]

    def add_shop(
        self,
        shop_id: str,
        shop_name: str,
        app_key: str,
        app_secret: str,
        oauth_response: dict,
        *,
        bound_accounts: dict[str, str] | None = None,
    ) -> ShopCredential:
        """添加新店铺凭证。

        Args:
            shop_id: 店铺唯一标识
            shop_name: 店铺名称
            app_key: 应用Key
            app_secret: 应用密钥
            oauth_response: OAuth getToken接口返回的JSON
            bound_accounts: 当前有效账号映射，包含尚未写入凭证库的环境授权

        Returns:
            保存后的店铺凭证
        """
        # 已停用的授权仍占用原账号，以免重新启用后两个店铺共用一个身份。
        registered = {item.shop_id: item for item in self.list_shops(active_only=False)}
        existing = registered.get(shop_id)
        accounts = dict(bound_accounts or {})
        accounts.update((key, item.member_id) for key, item in registered.items())
        member_id = _check_member(oauth_response, accounts.get(shop_id))
        if any(key != shop_id and value == member_id for key, value in accounts.items()):
            raise ShopAccountConflictError("该 1688 账号已绑定其他店铺，请检查授权信息")
        now = datetime.now(UTC)
        credential = ShopCredential(
            shop_id=shop_id,
            shop_name=shop_name,
            member_id=member_id,
            app_key=app_key,
            app_secret=SecretStr(app_secret),
            access_token=SecretStr(oauth_response["access_token"]),
            refresh_token=SecretStr(oauth_response["refresh_token"]),
            access_token_expires_at=now + timedelta(seconds=int(oauth_response["expires_in"])),
            refresh_token_expires_at=_refresh_expiry(oauth_response, now + timedelta(days=180)),
            is_active=existing.is_active if existing else True,
            created_at=existing.created_at if existing else now,
            updated_at=now,
            last_refresh_at=existing.last_refresh_at if existing else None,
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
        credential = self.get_credential(shop_id)
        _check_member(oauth_response, credential.member_id)
        now = datetime.now(UTC)
        credential.access_token = SecretStr(oauth_response["access_token"])
        credential.refresh_token = SecretStr(oauth_response["refresh_token"])
        credential.access_token_expires_at = now + timedelta(
            seconds=int(oauth_response["expires_in"])
        )
        credential.refresh_token_expires_at = _refresh_expiry(
            oauth_response, now + timedelta(days=180)
        )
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
        credential = self.get_credential(shop_id)
        return self._refresh_token(credential)

    def refresh_all_shops(self) -> dict[str, str]:
        """批量刷新所有需要刷新的店铺token。

        Returns:
            店铺刷新结果 {shop_id: "success" | "skipped" | "error: ..."}
        """
        results = {}
        now = datetime.now(UTC)

        for credential in self.list_shops(active_only=True):
            shop_id = credential.shop_id

            # 判断是否需要刷新
            if credential.access_token_expires_at - now >= self._refresh_threshold:
                results[shop_id] = "skipped"
                continue

            try:
                self._refresh_token(credential)
                results[shop_id] = "success"
            except TokenRefreshError as exc:
                results[shop_id] = f"error: {exc}"
                logger.error("店铺 %s 授权刷新失败，%s", shop_id, exc)

        return results

    def _refresh_token(self, credential: ShopCredential) -> ShopCredential:
        """调用1688 OAuth API刷新access_token，连接级错误自动重试。

        后台线程每 7200 秒复用同一个全局 httpx.Client，连接池里的 keep-alive
        socket 可能因中间设备空闲回收而出现 ECONNREFUSED。重试可以让这种
        瞬时错误自愈，避免任务被误标失败。
        """
        attempt = 0
        while True:
            try:
                return self._call_token_api(credential)
            except httpx.HTTPError as exc:
                if (
                    not isinstance(exc, self._RETRYABLE_HTTP_ERRORS)
                    or attempt >= self._MAX_REFRESH_RETRIES
                ):
                    raise TokenRefreshError("网络请求失败，请稍后重试") from exc
                attempt += 1
                logger.info(
                    "店铺 %s token刷新遇到瞬时连接错误，%ss 后重试 (%d/%d): %s",
                    credential.shop_id,
                    self._RETRY_BACKOFF_SECONDS,
                    attempt,
                    self._MAX_REFRESH_RETRIES,
                    type(exc).__name__,
                )
                time.sleep(self._RETRY_BACKOFF_SECONDS)
            except TokenRefreshError:
                raise
            except Exception as exc:
                raise TokenRefreshError("授权刷新失败，请检查授权信息或重新授权") from exc

    def _call_token_api(self, credential: ShopCredential) -> ShopCredential:
        """单次调用1688 OAuth API，不做重试也不包装网络异常。"""
        url = (
            f"https://gw.open.1688.com/openapi/param2/1/system.oauth2/getToken/{credential.app_key}"
        )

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
            raise TokenRefreshError("1688 未返回有效的访问令牌，请重新授权")
        if "memberId" in result:
            _check_member(result, credential.member_id)

        # 更新凭证
        new_access_token = result["access_token"]
        expires_in = int(result.get("expires_in", 36000))

        # refresh_token可能会更新
        new_refresh_token = result.get("refresh_token")
        if new_refresh_token:
            credential.refresh_token = SecretStr(new_refresh_token)

        credential.refresh_token_expires_at = _refresh_expiry(
            result, credential.refresh_token_expires_at
        )
        now = datetime.now(UTC)
        credential.access_token = SecretStr(new_access_token)
        credential.access_token_expires_at = now + timedelta(seconds=expires_in)
        credential.updated_at = now
        credential.last_refresh_at = now

        self.repository.save(credential)
        logger.info(f"Token刷新成功: {credential.shop_id}")
        return credential
