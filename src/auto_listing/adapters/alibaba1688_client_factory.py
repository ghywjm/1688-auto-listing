"""1688客户端工厂，支持多店铺动态切换。"""

from __future__ import annotations

import httpx

from auto_listing.adapters.alibaba1688_client import Alibaba1688Client
from auto_listing.services.shop_credential_manager import ShopCredentialManager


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
    ) -> None:
        """初始化工厂。

        Args:
            credential_manager: 店铺凭证管理器
            http_client: 共享的HTTP客户端
        """
        self.credential_manager = credential_manager
        self.http_client = http_client

    def create_client(self, shop_id: str) -> Alibaba1688Client:
        """根据shop_id创建1688客户端。

        Args:
            shop_id: 店铺ID

        Returns:
            Alibaba1688Client实例，token已刷新

        Raises:
            ShopCredentialNotFoundError: 店铺不存在
            TokenRefreshError: Token刷新失败
        """
        credential = self.credential_manager.get_credential(shop_id)

        # 获取有效token（自动刷新）
        access_token = self.credential_manager.get_valid_token(shop_id)

        return Alibaba1688Client(
            app_key=credential.app_key,
            app_secret=credential.app_secret.get_secret_value(),
            access_token=access_token,
            http_client=self.http_client,
        )

    def create_default_client(self) -> Alibaba1688Client | None:
        """创建默认店铺的客户端（第一个启用的店铺）。

        Returns:
            Alibaba1688Client实例，如果没有配置店铺则返回None
        """
        shops = self.credential_manager.list_shops(active_only=True)
        if not shops:
            return None
        return self.create_client(shops[0].shop_id)

    def has_any_shop(self) -> bool:
        """检查是否配置了任何店铺。"""
        return bool(self.credential_manager.list_shops(active_only=True))
