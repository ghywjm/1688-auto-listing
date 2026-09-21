"""应用配置包的公共入口。

配置实现暂存于 :mod:`auto_listing.config_old`，这里保持原有导入契约，
同时允许 ``auto_listing.config.model_config`` 作为独立子模块存在。
"""

from auto_listing.config_old import (
    DEFAULT_MAX_REQUEST_BODY_BYTES,
    MAX_REQUEST_BODY_BYTES,
    Settings,
)

__all__ = [
    "DEFAULT_MAX_REQUEST_BODY_BYTES",
    "MAX_REQUEST_BODY_BYTES",
    "Settings",
]
