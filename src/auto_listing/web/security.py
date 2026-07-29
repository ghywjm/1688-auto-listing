"""为本地审核服务提供边界鉴权和基础 HTTP 防护。"""

from __future__ import annotations

import base64
import binascii
import secrets

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse, Response


class ApiKeyMiddleware(BaseHTTPMiddleware):
    """除健康检查外，要求调用方提供配置的 API Key。"""

    def __init__(self, app: object, api_key: str, max_request_body_bytes: int) -> None:
        """保存经过启动配置校验的密钥和请求体限制。"""
        super().__init__(app)
        self._api_key = api_key
        self._max_request_body_bytes = max_request_body_bytes

    async def dispatch(self, request: Request, call_next: object) -> Response:
        """先拒绝超限或未认证请求，再交给业务路由处理。"""
        if request.url.path == "/health":
            return await call_next(request)  # type: ignore[misc]

        content_length = request.headers.get("content-length")
        if (
            content_length
            and content_length.isdigit()
            and int(content_length) > self._max_request_body_bytes
        ):
            return JSONResponse({"detail": "请求体超过允许大小"}, status_code=413)

        if not self._is_authorized(request):
            return JSONResponse(
                {"detail": "缺少或无效的 API Key"},
                status_code=401,
                headers={"WWW-Authenticate": 'Basic realm="1688-auto-listing", charset="UTF-8"'},
            )
        return await call_next(request)  # type: ignore[misc]

    def _is_authorized(self, request: Request) -> bool:
        """支持 API 客户端 Bearer/X-API-Key 和浏览器 HTTP Basic 三种安全传递方式。"""
        authorization = request.headers.get("authorization", "")
        candidates = [request.headers.get("x-api-key", "")]
        if authorization.startswith("Bearer "):
            candidates.append(authorization.removeprefix("Bearer "))
        elif authorization.startswith("Basic "):
            try:
                username_password = base64.b64decode(
                    authorization.removeprefix("Basic "), validate=True
                ).decode("utf-8")
                username, password = username_password.split(":", 1)
            except (ValueError, UnicodeDecodeError, binascii.Error):
                return False
            if username == "api":
                candidates.append(password)
        return any(
            candidate and secrets.compare_digest(candidate, self._api_key)
            for candidate in candidates
        )


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """附加不会破坏本地审核页的基础浏览器安全响应头。"""

    async def dispatch(self, request: Request, call_next: object) -> Response:
        """为每一个业务响应写入防缓存和浏览器隔离策略。"""
        response = await call_next(request)  # type: ignore[misc]
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Cache-Control", "no-store")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'; "
            "img-src 'self' data:; script-src 'self'; style-src 'self'",
        )
        return response
