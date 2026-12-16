"""飞书商品来源店铺的注册与连接配置。"""

from __future__ import annotations

from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator


class ListingShopCreate(BaseModel):
    """新增店铺时只接受可配置字段，默认暂停自动接收。"""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    shop_id: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,47}$", frozen=True)
    shop_name: str = Field(min_length=1, max_length=80)
    feishu_app_id: str = ""
    feishu_app_secret: SecretStr = Field(default_factory=lambda: SecretStr(""))
    feishu_base_token: SecretStr = Field(default_factory=lambda: SecretStr(""))
    feishu_table_id: str = ""
    feishu_ready_field: str = Field(default="复选框", min_length=1)
    auto_receive: bool = False
    is_active: bool = True


class ListingShop(ListingShopCreate):
    """单个已注册店铺及其飞书表格来源。"""

    uses_shared_app: bool = False
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @property
    def base_token(self) -> str:
        """为现有来源客户端提供解封装的 Base 标识。"""
        return self.feishu_base_token.get_secret_value()

    @property
    def table_id(self) -> str:
        """为现有来源客户端提供表格标识。"""
        return self.feishu_table_id

    @property
    def has_source(self) -> bool:
        """判断店铺最终使用的飞书应用和表格配置是否齐全。"""
        return bool(
            self.feishu_app_id
            and self.feishu_app_secret.get_secret_value().strip()
            and self.base_token.strip()
            and self.feishu_table_id
            and self.feishu_ready_field
        )


class ListingShopPatch(BaseModel):
    """仅接受店铺配置变更，不接受修改 registry 主键。"""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    shop_name: str | None = Field(default=None, min_length=1, max_length=80)
    feishu_app_id: str | None = None
    feishu_app_secret: SecretStr | None = None
    feishu_base_token: SecretStr | None = None
    feishu_table_id: str | None = None
    feishu_ready_field: str | None = Field(default=None, min_length=1)
    auto_receive: bool | None = None
    is_active: bool | None = None

    @model_validator(mode="after")
    def reject_explicit_nulls(self) -> ListingShopPatch:
        """将 null 留给“字段未提供”，避免意外清除必需的 registry 值。"""
        for field_name in self.model_fields_set:
            if getattr(self, field_name) is None:
                raise ValueError(f"{field_name} 不能为 null")
        return self
