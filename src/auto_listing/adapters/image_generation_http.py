"""只通过固定源站调用独立生图服务，不导入它的运行时。"""

from hashlib import sha256
from io import BytesIO
from urllib.parse import quote, urlsplit

import httpx
from PIL import Image

from auto_listing.domain.image_generation import (
    ImageAPIError,
    ImageDelivery,
    ImageTaskSnapshot,
    RemoteImage,
)


class ImageGenerationClient:
    """通过固定源站调用生图 API 2.0 的专用客户端。"""

    def __init__(self, base_url, token, *, client=None, max_download_bytes=50 * 1024 * 1024):
        """校验配置源站并保存后端鉴权与下载限制。"""
        parsed = urlsplit(base_url)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.netloc
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
            or parsed.path not in {"", "/"}
        ):
            raise ValueError("生图地址必须是完整的 HTTP(S) 源站，不能含凭证、路径或查询")
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.client = client or httpx.Client(timeout=60, follow_redirects=False, trust_env=False)
        self.max_download_bytes = max_download_bytes

    def request(self, method, path, **kwargs):
        """发起带服务鉴权且不跟随重定向的协议请求。"""
        response = self.client.request(
            method,
            self.base_url + "/v2" + path,
            headers={"Authorization": f"Bearer {self.token}"},
            follow_redirects=False,
            **kwargs,
        )
        if not response.is_success:
            payload = (
                response.json().get("error", {})
                if "application/json" in response.headers.get("content-type", "")
                else {}
            )
            raise ImageAPIError(
                payload.get("code", "image_service_http"),
                payload.get("message", f"生图服务返回 HTTP {response.status_code}"),
                response.status_code,
                payload.get("details"),
            )
        return response.json()

    def capabilities(self):
        """确认服务协议并读取上传限制。"""
        value = self.request("GET", "/capabilities")
        if value.get("protocol_version") != "2.0":
            raise ImageAPIError("protocol_mismatch", "生图服务协议不是 2.0")
        return value

    def upload(self, content, *, upload_key, task_id, revision, kind, filename):
        """用原上传键发送未经转换的素材字节。"""
        return RemoteImage.model_validate(
            self.request(
                "POST",
                "/images",
                data={
                    "upload_key": upload_key,
                    "client_task_id": task_id,
                    "generation_revision": str(revision),
                    "kind": kind,
                },
                files={"file": (filename, content)},
            )
        )

    def create(self, payload):
        """提交冻结的创建意图并解析任务快照。"""
        return ImageTaskSnapshot.model_validate(self.request("POST", "/tasks", json=payload))

    def find(self, request_id):
        """按原创建键找回可能已接受的任务。"""
        return ImageTaskSnapshot.model_validate(
            self.request("GET", "/task-requests/" + quote(request_id, safe=""))
        )

    def task(self, task_id):
        """只查询原任务状态，不发起恢复。"""
        return ImageTaskSnapshot.model_validate(
            self.request("GET", "/tasks/" + quote(task_id, safe=""))
        )

    def review(self, task_id):
        """获取当前候选、历史及审核版本。"""
        return self.request("GET", f"/tasks/{quote(task_id, safe='')}/review")

    def command(self, task_id, operation, payload):
        """按原命令键提交审核、停止或恢复。"""
        return ImageTaskSnapshot.model_validate(
            self.request("POST", f"/tasks/{quote(task_id, safe='')}/{operation}", json=payload)
        )

    def delivery(self, task_id):
        """读取已终审的固定成品清单。"""
        return ImageDelivery.model_validate(
            self.request("GET", f"/tasks/{quote(task_id, safe='')}/delivery")
        )

    def download(self, task_id, info: RemoteImage, *, cached_path=None):
        """优先读取同摘要原图，缓存缺失或损坏时从生图服务限量下载。"""
        if info.byte_size > self.max_download_bytes:
            raise ImageAPIError("image_too_large", "成品超过本地下载上限")
        if cached_path is not None and cached_path.is_file():
            content = cached_path.read_bytes()
            if len(content) == info.byte_size and sha256(content).hexdigest() == info.sha256:
                return self._verify_format(content, info)
        path = f"/v2/tasks/{quote(task_id, safe='')}/images/{quote(info.image_id, safe='')}"
        with self.client.stream(
            "GET",
            self.base_url + path,
            headers={"Authorization": f"Bearer {self.token}"},
            follow_redirects=False,
        ) as response:
            if response.status_code != 200:
                raise ImageAPIError(
                    "image_download_failed",
                    f"图片下载返回 HTTP {response.status_code}",
                    response.status_code,
                )
            content = bytearray()
            for part in response.iter_bytes():
                content.extend(part)
                if len(content) > self.max_download_bytes:
                    raise ImageAPIError("image_too_large", "成品超过本地下载上限")
        content = bytes(content)
        if len(content) != info.byte_size or sha256(content).hexdigest() != info.sha256:
            raise ImageAPIError("image_digest_mismatch", "图片内容与交付摘要不一致")
        return self._verify_format(content, info)

    @staticmethod
    def _verify_format(content, info):
        """按交付清单核验原图格式与尺寸，保留原始字节。"""
        with Image.open(BytesIO(content)) as image:
            if image.get_format_mimetype() != info.mime or image.size != (info.width, info.height):
                raise ImageAPIError("image_format_mismatch", "图片格式或尺寸与交付不一致")
            image.verify()
        return content
