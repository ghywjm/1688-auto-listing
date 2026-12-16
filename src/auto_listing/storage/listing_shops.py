"""PostgreSQL `shops` 注册表仓储。"""

from __future__ import annotations

from datetime import UTC, datetime

from auto_listing.domain.errors import AutoListingError
from auto_listing.domain.listing_shop import ListingShop
from auto_listing.storage.database import Postgres, connect_repository, is_unique_violation


class ListingShopNotFoundError(AutoListingError):
    """请求的店铺尚未登记。"""


class ListingShopAlreadyExistsError(AutoListingError):
    """店铺编号或来源表格已经绑定。"""


class ListingShopRepository:
    """读取和更新 `listing_agent.shops`，表结构由应用启动 DDL 管理。"""

    _COLUMNS = (
        "shop_id, shop_name, feishu_app_id, feishu_app_secret, "
        "feishu_base_token, feishu_table_id, feishu_ready_field, "
        "auto_receive, is_active, created_at, updated_at"
    )

    def __init__(self, database: Postgres) -> None:
        """固定使用 listing_agent Schema 的 PostgreSQL 连接。"""
        self.database = database

    def list_all(self) -> list[ListingShop]:
        """按稳定的 shop_id 顺序列出完整 registry。"""
        with connect_repository(self.database) as connection:
            rows = connection.execute(
                f"SELECT {self._COLUMNS} FROM shops ORDER BY shop_id"
            ).fetchall()
        return [ListingShop.model_validate(dict(row)) for row in rows]

    def load(self, shop_id: str) -> ListingShop:
        """读取单个店铺配置，未登记时返回领域级缺失错误。"""
        with connect_repository(self.database) as connection:
            row = connection.execute(
                f"SELECT {self._COLUMNS} FROM shops WHERE shop_id = ?", (shop_id,)
            ).fetchone()
        if row is None:
            raise ListingShopNotFoundError(f"店铺不存在: {shop_id}")
        return ListingShop.model_validate(dict(row))

    def create(self, shop: ListingShop) -> ListingShop:
        """插入一条新店铺配置，不做隐式覆盖。"""
        try:
            with connect_repository(self.database) as connection:
                connection.execute(
                    """
                    INSERT INTO shops (
                        shop_id, shop_name, feishu_app_id, feishu_app_secret,
                        feishu_base_token, feishu_table_id, feishu_ready_field,
                        auto_receive, is_active, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        shop.shop_id,
                        *self._config_values(shop),
                        shop.created_at.isoformat(),
                        shop.updated_at.isoformat(),
                    ),
                )
        except Exception as exc:
            if is_unique_violation(exc):
                raise ListingShopAlreadyExistsError(
                    "店铺编号已存在或飞书表格已绑定其他店铺"
                ) from exc
            raise
        return shop

    def update(self, shop: ListingShop) -> ListingShop:
        """更新已有店铺配置；不存在时不插入新行。"""
        saved = shop.model_copy(update={"updated_at": datetime.now(UTC)})
        try:
            with connect_repository(self.database) as connection:
                result = connection.execute(
                    """
                    UPDATE shops SET
                        shop_name = ?, feishu_app_id = ?, feishu_app_secret = ?,
                        feishu_base_token = ?, feishu_table_id = ?, feishu_ready_field = ?,
                        auto_receive = ?, is_active = ?, updated_at = ?
                    WHERE shop_id = ?
                    """,
                    (*self._config_values(saved), saved.updated_at.isoformat(), saved.shop_id),
                )
                if result.rowcount == 0:
                    raise ListingShopNotFoundError(f"店铺不存在: {saved.shop_id}")
        except Exception as exc:
            if is_unique_violation(exc):
                raise ListingShopAlreadyExistsError("飞书表格已绑定其他店铺") from exc
            raise
        return saved

    @staticmethod
    def _config_values(shop: ListingShop) -> tuple[object, ...]:
        """按新增和更新共用的列顺序提取可编辑字段。"""
        return (
            shop.shop_name,
            shop.feishu_app_id,
            shop.feishu_app_secret.get_secret_value(),
            shop.base_token,
            shop.feishu_table_id,
            shop.feishu_ready_field,
            shop.auto_receive,
            shop.is_active,
        )
