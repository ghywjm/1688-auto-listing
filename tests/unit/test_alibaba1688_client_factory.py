"""验证多店铺 1688 客户端工厂始终使用指定店铺的有效 Token。"""

from datetime import datetime, timedelta

import httpx
from pydantic import SecretStr

from auto_listing.adapters.alibaba1688_client_factory import Alibaba1688ClientFactory
from auto_listing.domain.shop_credential import ShopCredential


class _CredentialManager:
    """只暴露工厂真正应依赖的最小接口。"""

    def __init__(self) -> None:
        """构造包含过期字面值的测试凭证。"""
        now = datetime.utcnow()
        self.credential = ShopCredential(
            shop_id="shop-a",
            shop_name="A店",
            member_id="member-a",
            app_key="app-key-a",
            app_secret=SecretStr("app-secret-a"),
            access_token=SecretStr("stale-token"),
            refresh_token=SecretStr("refresh-a"),
            access_token_expires_at=now + timedelta(hours=8),
            refresh_token_expires_at=now + timedelta(days=180),
            is_active=True,
            created_at=now,
            updated_at=now,
            last_refresh_at=None,
        )
        self.requested_shop_ids: list[str] = []

    def get_credential(self, shop_id: str) -> ShopCredential:
        """返回指定店铺凭证。"""
        assert shop_id == "shop-a"
        return self.credential

    def get_valid_token(self, shop_id: str) -> str:
        """记录店铺并返回模拟的有效 Token。"""
        self.requested_shop_ids.append(shop_id)
        return "fresh-token-a"


def test_factory_builds_client_with_requested_shops_valid_token() -> None:
    """工厂不得读取不存在的 get_access_token 或回退到默认店铺。"""
    manager = _CredentialManager()
    with httpx.Client() as http_client:
        client = Alibaba1688ClientFactory(manager, http_client).create_client("shop-a")

    assert manager.requested_shop_ids == ["shop-a"]
    assert client.app_key == "app-key-a"
    assert client._access_token == "fresh-token-a"  # noqa: SLF001


def test_factory_does_not_expose_implicit_default_shop() -> None:
    """多店铺工厂不得提供选第一家店铺的隐式回退。"""
    with httpx.Client() as http_client:
        factory = Alibaba1688ClientFactory(_CredentialManager(), http_client)
        assert not hasattr(factory, "create_default_client")
