"""定义自动入队使用的飞书记录、附件与接收回写接口。"""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any, Protocol

from pydantic import BaseModel, Field

SHOP_DETAIL_FIELD = "店铺通用详情图"


class FeishuAttachment(BaseModel):
    """飞书附件的下载标识和文件名。"""

    file_token: str = Field(pattern=r"^[A-Za-z0-9_-]+$")
    name: str = Field(min_length=1)


class FeishuAPIError(RuntimeError):
    """保留可排查的错误信息，避免把请求凭证写入日志。"""


@dataclass(frozen=True)
class FeishuRecord:
    """标记一条飞书记录以及它按字段名提供的原始数据。"""

    record_id: str
    fields: dict[str, Any]


class FeishuRecordSource(Protocol):
    """声明入队服务读取商品、下载附件和勾选已接收记录的能力。"""

    base_token: str
    table_id: str

    async def detail_images(self) -> list[FeishuAttachment]:
        """按表内顺序读取本店唯一一格通用详情图。"""
        ...

    def unreceived_records(self, received_field: str) -> AsyncIterator[FeishuRecord]:
        """产出接收复选框尚未勾选的记录。"""
        ...

    async def mark_received(self, record_id: str, received_field: str) -> None:
        """将已建任务对应的接收复选框设为真。"""
        ...

    async def download(self, file_token: str) -> bytes:
        """按文件标识读取附件内容。"""
        ...

    async def aclose(self) -> None:
        """关闭读表连接。"""
        ...
