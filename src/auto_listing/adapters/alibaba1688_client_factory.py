"""1688客户端工厂，支持多店铺动态切换。"""

from __future__ import annotations

import httpx

from auto_listing.adapters.alibaba1688_client import Alibaba1688Client
from auto_listing.services.shop_credential_manager import ShopCredentialManager
from auto_listing.storage.shop_credential_repository import ShopCredentialNotFoundError


class Alibaba1688ClientFactory:
    """1688客户端工厂，根据shop_id创建对应的客户端实例。

    核心优势：
    1. 业务层通过shop_id动态获取客户端
    2. Token自动刷新透明化
    3. 保持原有Alibaba1688Client API不变
    """

    def __init__(
        self,
        credential_manager: ShopCredentialManager,
        http_client: httpx.Client,
        *,
        managed_clients: dict[str, tuple[str, Alibaba1688Client]] | None = None,
    ) -> None:
        """初始化工厂。

        Args:
            credential_manager: 店铺凭证管理器
            http_client: 共享的HTTP客户端
        """
        self.credential_manager = credential_manager
        self.http_client = http_client
        self.managed_clients = managed_clients or {}

    def accounts(self) -> dict[str, str]:
        """目录和接收服务使用同一套绑定，独立凭证的停用状态优先。"""
        accounts = {shop_id: binding[0] for shop_id, binding in self.managed_clients.items()}
        for item in self.credential_manager.list_shops(active_only=False):
            if item.is_active:
                accounts[item.shop_id] = item.member_id
            else:
                accounts.pop(item.shop_id, None)
        return accounts

    def create_client(self, shop_id: str) -> Alibaba1688Client | None:
        """按登记店铺绑定客户端，实际调用平台时才读取并刷新令牌。"""
        try:
            credential = self.credential_manager.get_credential(shop_id)
        except ShopCredentialNotFoundError:
            binding = self.managed_clients.get(shop_id)
            return binding[1] if binding else None
        if not credential.is_active:
            return None

        return Alibaba1688Client(
            app_key=credential.app_key,
            app_secret=credential.app_secret.get_secret_value(),
            access_token="",
            http_client=self.http_client,
            access_token_provider=lambda: self.credential_manager.get_valid_token(shop_id),
        )
