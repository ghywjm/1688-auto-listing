"""OAuth授权回调处理路由。"""

import logging

import httpx
from fastapi import APIRouter, HTTPException, Query, Request

logger = logging.getLogger(__name__)


def create_oauth_router() -> APIRouter:
    """创建OAuth授权回调路由。"""
    router = APIRouter(prefix="/callback", tags=["oauth"])

    @router.get("")
    def oauth_callback(
        request: Request,
        code: str = Query(..., description="1688返回的临时授权码"),
        state: str | None = Query(None, description="自定义状态参数"),
    ) -> dict[str, str | None]:
        """接收 1688 临时授权码，交由调用方完成后续店铺配置。"""
        return {"code": code, "state": state}

    @router.post("/exchange-token")
    def exchange_token(
        request: Request,
        code: str,
        app_key: str,
        app_secret: str,
        redirect_uri: str = "https://binle.asia/callback",
    ) -> dict:
        """使用授权码换取access_token和refresh_token。

        这个接口供前端调用，用于将code转换为可用的token。
        """
        url = f"https://gw.open.1688.com/openapi/http/1/system.oauth2/getToken/{app_key}"

        data = {
            "grant_type": "authorization_code",
            "need_refresh_token": "true",
            "client_id": app_key,
            "client_secret": app_secret,
            "redirect_uri": redirect_uri,
            "code": code,
        }

        try:
            # 使用应用的http_client
            http_client: httpx.Client = request.app.state.settings.http_client if hasattr(request.app.state.settings, 'http_client') else httpx.Client(timeout=10.0)

            response = http_client.post(url, data=data, timeout=10.0)
            response.raise_for_status()
            result = response.json()

            if not result.get("access_token"):
                raise HTTPException(
                    status_code=400,
                    detail=f"换取token失败: {result.get('errorCode', 'unknown')} - {result.get('errorMessage', 'No error message')}",
                )

            return result

        except httpx.HTTPError as e:
            logger.error(f"换取token网络错误: {e}")
            raise HTTPException(status_code=502, detail=f"网络请求失败: {e}")
        except Exception as e:
            logger.error(f"换取token异常: {e}")
            raise HTTPException(status_code=500, detail=f"换取token时发生错误: {e}")

    return router
