"""店铺授权凭证领域模型。"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, SecretStr


class ShopCredential(BaseModel):
    """1688店铺的OAuth授权凭证。"""

    shop_id: str
    """店铺唯一标识"""

    shop_name: str
    """店铺名称"""

    member_id: str
    """1688会员ID"""

    app_key: str
    """应用Key"""

    app_secret: SecretStr
    """应用密钥"""

    access_token: SecretStr
    """访问令牌，有效期10小时"""

    refresh_token: SecretStr
    """刷新令牌，有效期6个月"""

    access_token_expires_at: datetime
    """访问令牌过期时间（UTC）"""

    refresh_token_expires_at: datetime
    """刷新令牌过期时间（UTC）"""

    is_active: bool = True
    """是否启用该店铺"""

    created_at: datetime
    """创建时间（UTC）"""

    updated_at: datetime
    """更新时间（UTC）"""

    last_refresh_at: datetime | None = None
    """最后一次刷新时间（UTC）"""

    class Config:
        """Pydantic配置。"""

        json_encoders = {
            SecretStr: lambda v: v.get_secret_value() if v else None,
            datetime: lambda v: v.isoformat() if v else None,
        }
