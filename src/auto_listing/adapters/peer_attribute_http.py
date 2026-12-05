"""用户提供的异步同行属性 API；与标题服务的 /api/collect 独立配置。"""
from __future__ import annotations

import base64
import re
from urllib.parse import quote, urlparse
import httpx


class PeerAttributeHttpAdapter:
    def __init__(self, base_url: str, api_key: str, *, client=None, max_upload_bytes=20 * 1024 * 1024):
        if urlparse(base_url).scheme not in {"http", "https"} or not urlparse(base_url).netloc:
            raise ValueError("同行属性服务基础地址必须是 HTTP(S) URL")
        if not api_key:
            raise ValueError("同行属性服务 X-API-Key 未配置")
        self.base_url = base_url.rstrip("/")
        self.headers = {"X-API-Key": api_key}
        self.client = client or httpx.Client(timeout=30, trust_env=False)
        self.owns_client = client is None
        self.max_upload_bytes = max_upload_bytes

    def health(self):
        response = self.client.get(f"{self.base_url}/healthz")
        response.raise_for_status()
        return response.json()

    def submit(self, *, image_url, category_name, candidate_limit=20, target_product_count=10, minimum_comment_count=10):
        from auto_listing.services.main_image_input import model_image_url
        image_url = model_image_url(image_url, self.max_upload_bytes)
        if not category_name.strip():
            raise ValueError("同行筛选必须包含类目名称")
        if not 1 <= target_product_count <= candidate_limit or minimum_comment_count < 0:
            raise ValueError("同行采集数量参数非法")
        payload = {"target_leaf_category": category_name.strip(), "candidate_limit": candidate_limit,
                   "target_product_count": target_product_count, "minimum_comment_count": minimum_comment_count}
        if image_url.startswith("data:"):
            matched = re.fullmatch(r"data:(image/(?:jpeg|png|webp));base64,(.+)", image_url, re.S)
            if not matched:
                raise ValueError("本地主图必须为 JPEG/PNG/WebP base64 data URL")
            content = base64.b64decode(matched[2], validate=True)
            if not content or len(content) > self.max_upload_bytes:
                raise ValueError("主图为空或超过同行服务上传上限")
            response = self.client.post(f"{self.base_url}/api/v1/tasks", headers=self.headers,
                data={k: str(v) for k, v in payload.items()}, files={"image_file": ("main." + matched[1].split("/")[1], content, matched[1])})
        else:
            if urlparse(image_url).scheme not in {"http", "https"}:
                raise ValueError("同行图搜需要 HTTP(S) 主图 URL 或本地上传图")
            response = self.client.post(f"{self.base_url}/api/v1/tasks", headers=self.headers,
                                        json={**payload, "image_url": image_url})
        response.raise_for_status()
        data = response.json()
        task_id = data.get("task_id") if isinstance(data, dict) else None
        if not isinstance(task_id, str) or not task_id.strip():
            raise ValueError("同行采集提交响应缺少 task_id；禁止自动重提")
        return task_id

    def poll(self, task_id):
        response = self.client.get(f"{self.base_url}/api/v1/tasks/{quote(task_id, safe='')}", headers=self.headers)
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict):
            raise ValueError("同行任务状态不是对象")
        status = str(data.get("status", "")).upper()
        status = {"PENDING": "QUEUED", "WAITING_HUMAN": "WAITING_FOR_HUMAN"}.get(status, status)
        if status not in {"QUEUED", "RUNNING", "COMPLETED", "FAILED", "WAITING_FOR_HUMAN"}:
            raise ValueError(f"同行服务返回未知状态：{status}")
        return {**data, "status": status}

    def resume(self, task_id):
        """HTTP 会话就绪后恢复原任务；提交结果不确定时只查询原 task ID。"""
        session = self.client.get(f"{self.base_url}/api/v1/session/status", headers=self.headers)
        session.raise_for_status()
        snapshot = session.json()
        if not isinstance(snapshot, dict) or snapshot.get("ready") is not True:
            raise ValueError("同行 HTTP 会话尚未就绪，请完成登录或验证并同步会话后重试")
        try:
            response = self.client.post(
                f"{self.base_url}/api/v1/tasks/{quote(task_id, safe='')}/resume",
                headers=self.headers,
            )
            response.raise_for_status()
        except (httpx.TransportError, httpx.HTTPStatusError) as exc:
            if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code != 409:
                raise
            current = self.poll(task_id)
            if current["status"] in {"QUEUED", "RUNNING", "COMPLETED"}:
                return current
            raise
        data = response.json()
        if not isinstance(data, dict) or data.get("task_id") != task_id:
            raise ValueError("同行恢复响应的任务 ID 不一致")
        status = str(data.get("status", "")).upper()
        if status not in {"QUEUED", "RUNNING", "COMPLETED"}:
            raise ValueError(f"同行恢复响应状态非法：{status}")
        return {**data, "status": status}

    def close(self):
        if self.owns_client:
            self.client.close()
