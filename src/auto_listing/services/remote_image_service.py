"""集中执行远程图片 URL、重定向、类型和流式大小安全校验。"""

from __future__ import annotations

import ipaddress
import socket
from dataclasses import dataclass
from urllib.parse import urljoin, urlparse

import httpx

from auto_listing.domain.errors import AssetValidationError

MAX_REDIRECTS = 3


@dataclass(frozen=True)
class DownloadedImage:
    """表示经过安全边界校验后的远程图片内容。"""

    content: bytes
    media_type: str
    final_url: str


def download_remote_image(
    source_url: str,
    http_client: httpx.Client,
    *,
    max_bytes: int,
    size_limit_message: str,
) -> DownloadedImage:
    """逐跳验证公网地址并流式下载，累计大小超限时立即停止。"""
    current_url = source_url
    for redirect_count in range(MAX_REDIRECTS + 1):
        _validate_public_http_url(current_url)
        try:
            with http_client.stream(
                "GET",
                current_url,
                timeout=30.0,
                follow_redirects=False,
            ) as response:
                if response.is_redirect:
                    location = response.headers.get("location")
                    if not location:
                        raise AssetValidationError("图片下载失败：重定向响应缺少 Location")
                    if redirect_count >= MAX_REDIRECTS:
                        raise AssetValidationError("图片下载失败：重定向次数超过限制")
                    current_url = urljoin(current_url, location)
                    continue
                try:
                    response.raise_for_status()
                except httpx.HTTPStatusError as exc:
                    raise AssetValidationError(
                        f"图片下载失败：HTTP {exc.response.status_code}"
                    ) from exc
                media_type = response.headers.get("content-type", "").split(";", 1)[0].lower()
                if not media_type.startswith("image/"):
                    raise AssetValidationError("图片响应不是图片")
                content_length = response.headers.get("content-length")
                if content_length is not None:
                    try:
                        declared_size = int(content_length)
                    except ValueError as exc:
                        raise AssetValidationError("图片下载失败：Content-Length 不合法") from exc
                    if declared_size > max_bytes:
                        raise AssetValidationError(size_limit_message)
                content = bytearray()
                for chunk in response.iter_bytes():
                    content.extend(chunk)
                    if len(content) > max_bytes:
                        raise AssetValidationError(size_limit_message)
                if not content:
                    raise AssetValidationError("图片内容为空")
                return DownloadedImage(
                    content=bytes(content),
                    media_type=media_type,
                    final_url=current_url,
                )
        except AssetValidationError:
            raise
        except httpx.HTTPError as exc:
            raise AssetValidationError("图片下载失败：网络请求异常") from exc
    raise AssetValidationError("图片下载失败：重定向次数超过限制")


def _validate_public_http_url(value: str) -> None:
    """只允许解析到公网地址的 HTTP(S) URL，阻断本机和内网访问。"""
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise AssetValidationError("远程图片地址必须指向公网 HTTP(S) 服务")
    hostname = parsed.hostname.rstrip(".").lower()
    if hostname == "localhost" or hostname.endswith(".localhost"):
        raise AssetValidationError("远程图片地址必须指向公网 HTTP(S) 服务")
    try:
        literal_address = ipaddress.ip_address(hostname)
    except ValueError:
        try:
            resolved = {
                item[4][0]
                for item in socket.getaddrinfo(
                    hostname,
                    parsed.port or (443 if parsed.scheme == "https" else 80),
                    type=socket.SOCK_STREAM,
                )
            }
        except OSError as exc:
            raise AssetValidationError("远程图片域名无法安全解析为公网地址") from exc
        if not resolved:
            raise AssetValidationError("远程图片域名无法安全解析为公网地址")
        addresses = [ipaddress.ip_address(address) for address in resolved]
    else:
        addresses = [literal_address]
    if any(not address.is_global for address in addresses):
        raise AssetValidationError("远程图片地址必须指向公网 HTTP(S) 服务")
