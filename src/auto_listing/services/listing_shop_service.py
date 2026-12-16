"""处理店铺来源 registry 的新增、读取与部分更新。"""

from __future__ import annotations

from typing import Protocol

from pydantic import SecretStr

from auto_listing.domain.errors import ExternalConfigurationError
from auto_listing.domain.listing_shop import ListingShop, ListingShopCreate, ListingShopPatch


class ListingShopStore(Protocol):
    """管理店铺注册记录的最小持久化接口。"""

    def list_all(self) -> list[ListingShop]:
        """读取所有已登记店铺。"""
        ...

    def load(self, shop_id: str) -> ListingShop:
        """读取单店的原始配置。"""
        ...

    def create(self, shop: ListingShop) -> ListingShop:
        """登记新店铺。"""
        ...

    def update(self, shop: ListingShop) -> ListingShop:
        """更新单店配置。"""
        ...


class ListingShopService:
    """将 API 请求转换为对 PostgreSQL 店铺 registry 的明确操作。"""

    def __init__(
        self,
        repository: ListingShopStore,
        *,
        default_app_id: str = "",
        default_app_secret: str = "",
    ) -> None:
        """共享应用仅供未单独指定飞书应用的店铺在运行时使用。"""
        self.repository = repository
        self.default_app_id = default_app_id
        self.default_app_secret = SecretStr(default_app_secret)

    def _resolve(self, shop: ListingShop) -> ListingShop:
        """仅在应用配置均留空时共用一整套凭证，表格来源始终来自本店。"""
        if shop.feishu_app_id or shop.feishu_app_secret.get_secret_value():
            return shop
        return shop.model_copy(
            update={
                "uses_shared_app": True,
                "feishu_app_id": self.default_app_id,
                "feishu_app_secret": self.default_app_secret,
            }
        )

    def list_shops(self) -> list[ListingShop]:
        """返回所有登记店铺。"""
        return [self._resolve(shop) for shop in self.repository.list_all()]

    def list_intake_shops(self) -> list[ListingShop]:
        """每轮只为已启用、允许接收且来源齐全的店铺创建飞书客户端。"""
        return [
            shop
            for shop in self.list_shops()
            if shop.is_active and shop.auto_receive and shop.has_source
        ]

    def get_shop(self, shop_id: str) -> ListingShop:
        """读取指定店铺，不对缺失 ID 创建默认配置。"""
        return self._resolve(self.repository.load(shop_id))

    def create_shop(self, request: ListingShopCreate) -> ListingShop:
        """创建新店，沿用输入中的手动接收默认值。"""
        shop = ListingShop.model_construct(**request.model_dump())
        if bool(shop.feishu_app_id) != bool(shop.feishu_app_secret.get_secret_value().strip()):
            raise ExternalConfigurationError("独立飞书应用需要同时填写应用 ID 和密钥")
        if shop.auto_receive and not self._resolve(shop).has_source:
            raise ExternalConfigurationError("开启自动接收前请补齐飞书应用与表格配置")
        return self._resolve(self.repository.create(shop))

    def update_shop(self, shop_id: str, patch: ListingShopPatch) -> ListingShop:
        """只应用本次请求实际提交的字段。"""
        shop = self.repository.load(shop_id)
        changes = patch.model_dump(exclude_unset=True)

        for key in ("feishu_app_secret", "feishu_base_token"):
            if key in changes and not changes[key].get_secret_value().strip():
                del changes[key]
        app_id = changes.get("feishu_app_id", shop.feishu_app_id)
        if not app_id:
            if "feishu_app_secret" in changes:
                raise ExternalConfigurationError("使用独立飞书密钥时需要同时填写应用 ID")
            if shop.feishu_app_id:
                changes["feishu_app_secret"] = SecretStr("")
        elif app_id != shop.feishu_app_id and "feishu_app_secret" not in changes:
            raise ExternalConfigurationError("更换飞书应用 ID 时需要同时填写新密钥")
        updated = shop.model_copy(update=changes)
        if updated.auto_receive and not self._resolve(updated).has_source:
            raise ExternalConfigurationError("开启自动接收前请补齐飞书应用与表格配置")
        return self._resolve(self.repository.update(updated))
