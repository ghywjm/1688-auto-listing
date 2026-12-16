"""用飞书应用身份读取多维表格、下载附件并回写接收标记。"""

import json
from collections.abc import AsyncIterator
from time import monotonic
from typing import Any

import httpx
from pydantic import BaseModel, ValidationError

from auto_listing.application.feishu import (
    SHOP_DETAIL_FIELD, FeishuAPIError, FeishuAttachment, FeishuRecord,
)

FEISHU_API_ORIGIN = "https://open.feishu.cn"
RECORD_PAGE_SIZE = 100


class _RecordPage(BaseModel):
    """验证飞书分页响应的字段列表、记录矩阵和分页标志。"""

    fields: list[str]
    field_type_list: list[str]
    record_id_list: list[str]
    data: list[list[Any]]
    has_more: bool


class FeishuBitableClient:
    """每次读取使用应用令牌，提前在到期前刷新。"""

    def __init__(
        self,
        client: httpx.AsyncClient,
        *,
        app_id: str,
        app_secret: str,
        base_token: str,
        table_id: str,
    ) -> None:
        """绑定连接、应用凭证和一个目标数据表。"""
        self.client = client
        self.app_id = app_id
        self._app_secret = app_secret
        self.base_token = base_token
        self.table_id = table_id
        self._token = ""
        self._refresh_at = 0.0

    async def unreceived_records(self, received_field: str) -> AsyncIterator[FeishuRecord]:
        """按表格返回顺序分页产出尚未勾选的记录。"""
        offset = 0
        path = f"/open-apis/base/v3/bases/{self.base_token}/tables/{self.table_id}/records"
        operation = "读取飞书记录"
        while True:
            response = await self._request(
                operation,
                "GET",
                path,
                headers=await self._authorization(),
                params={"limit": RECORD_PAGE_SIZE, "offset": offset},
            )
            data = self._json_result(operation, response).get("data")
            try:
                page = _RecordPage.model_validate(data)
                field_types = dict(zip(page.fields, page.field_type_list, strict=True))
                records = [
                    FeishuRecord(record_id, dict(zip(page.fields, values, strict=True)))
                    for record_id, values in zip(page.record_id_list, page.data, strict=True)
                ]
            except ValueError:
                raise FeishuAPIError("飞书记录分页结果与字段清单不一致") from None
            if field_types.get(received_field) != "checkbox":
                raise FeishuAPIError(f"飞书表的接收列「{received_field}」必须存在且类型为复选框")
            for record in records:
                received = record.fields[received_field]
                if received is False or received is None:
                    yield record
            if not page.has_more:
                return
            offset += len(records)
            if not records:
                raise FeishuAPIError("飞书记录分页未返回下一批数据")

    async def detail_images(self) -> list[FeishuAttachment]:
        """只取全店非空配置，包含已接收行。两行就足以判断重复配置。"""
        operation = f"读取飞书「{SHOP_DETAIL_FIELD}」"
        response = await self._request(
            operation,
            "GET",
            f"/open-apis/base/v3/bases/{self.base_token}/tables/{self.table_id}/records",
            headers=await self._authorization(),
            params={
                "field_id": SHOP_DETAIL_FIELD,
                "filter": json.dumps({"logic": "and", "conditions": [[SHOP_DETAIL_FIELD, "non_empty"]]}),
                "limit": 2,
                "offset": 0,
            },
        )
        data = self._json_result(operation, response)["data"]
        if data["field_type_list"] != ["attachment"]:
            raise FeishuAPIError(f"「{SHOP_DETAIL_FIELD}」必须是附件列")
        rows = data["data"]
        if not rows:
            return []
        if len(rows) > 1:
            raise FeishuAPIError(f"「{SHOP_DETAIL_FIELD}」全店只应填写一行")
        cell = rows[0][0]
        if not isinstance(cell, list) or len(cell) != 2:
            raise FeishuAPIError(f"「{SHOP_DETAIL_FIELD}」请在同一格按顺序放两张图片")
        try:
            return [FeishuAttachment.model_validate(item) for item in cell]
        except ValidationError:
            raise FeishuAPIError(f"「{SHOP_DETAIL_FIELD}」附件信息不完整") from None

    async def mark_received(self, record_id: str, received_field: str) -> None:
        """只更新目标行的接收复选框，并识别飞书忽略字段的响应。"""
        operation = "勾选飞书接收记录"
        response = await self._request(
            operation,
            "POST",
            f"/open-apis/base/v3/bases/{self.base_token}/tables/{self.table_id}/records/batch_update",
            headers=await self._authorization(),
            json={"update_records": {record_id: {received_field: True}}},
        )
        data = self._json_result(operation, response).get("data") or {}
        if data.get("ignored_fields"):
            raise FeishuAPIError(f"飞书未写入接收复选框「{received_field}」")

    async def download(self, file_token: str) -> bytes:
        """使用文件标识从飞书附件 API 下载原始图片。"""
        operation = "下载飞书附件"
        response = await self._request(
            operation,
            "GET",
            f"/open-apis/drive/v1/medias/{file_token}/download",
            headers=await self._authorization(),
            allow_forbidden=True,
        )
        if response.status_code == 403:
            # 部分表只允许同一应用通过飞书签发的临时链接下载附件。
            links = await self._request(
                operation,
                "GET",
                "/open-apis/drive/v1/medias/batch_get_tmp_download_url",
                headers=await self._authorization(),
                params={"file_tokens": file_token},
            )
            data = self._json_result(operation, links).get("data") or {}
            url = next(
                (
                    item.get("tmp_download_url")
                    for item in data.get("tmp_download_urls", [])
                    if item.get("file_token") == file_token
                ),
                None,
            )
            if not url or not url.startswith("https://"):
                raise FeishuAPIError("飞书未返回该附件的临时下载链接")
            response = await self._request(operation, "GET", url)
        if "application/json" in response.headers.get("content-type", ""):
            self._json_result(operation, response)
            raise FeishuAPIError("飞书附件接口未返回文件")
        return response.content

    async def aclose(self) -> None:
        """关闭此客户端持有的 HTTP 连接。"""
        await self.client.aclose()

    async def _authorization(self) -> dict[str, str]:
        """从缓存或认证接口获取请求所需的应用令牌。"""
        if not self._token or monotonic() >= self._refresh_at:
            operation = "获取飞书应用令牌"
            response = await self._request(
                operation,
                "POST",
                "/open-apis/auth/v3/tenant_access_token/internal",
                json={"app_id": self.app_id, "app_secret": self._app_secret},
            )
            payload = self._json_result(operation, response)
            token, expires = payload.get("tenant_access_token"), payload.get("expire")
            if not isinstance(token, str) or not token or not isinstance(expires, int):
                raise FeishuAPIError("飞书认证响应缺少令牌或有效期")
            self._token = token
            self._refresh_at = monotonic() + max(0, expires - 60)
        return {"Authorization": f"Bearer {self._token}"}

    async def _request(
        self,
        operation: str,
        method: str,
        path: str,
        *,
        allow_forbidden: bool = False,
        **kwargs: Any,
    ) -> httpx.Response:
        """发送飞书请求并生成不含请求细节的 HTTP 错误。"""
        try:
            response = await self.client.request(method, path, **kwargs)
        except httpx.RequestError as exc:
            raise FeishuAPIError(f"{operation}失败（{type(exc).__name__}）") from None
        if response.status_code == 401:
            self._token = ""
        if response.is_error and not (allow_forbidden and response.status_code == 403):
            if "application/json" in response.headers.get("content-type", ""):
                self._json_result(operation, response)
            raise FeishuAPIError(f"{operation}失败（HTTP {response.status_code}）")
        return response

    def _json_result(self, operation: str, response: httpx.Response) -> dict[str, Any]:
        """读取飞书业务响应，并在令牌失效时清除缓存。"""
        try:
            payload = response.json()
        except ValueError:
            raise FeishuAPIError(f"{operation}返回的响应格式异常") from None
        code = payload.get("code") if isinstance(payload, dict) else None
        if code in (99991661, 99991663, 99991664):
            self._token = ""
        if code != 0:
            raise FeishuAPIError(f"{operation}失败（飞书错误码 {code}）")
        return payload
