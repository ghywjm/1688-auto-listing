"""OAuth授权回调处理路由。"""

import logging

import httpx
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import HTMLResponse

logger = logging.getLogger(__name__)


def create_oauth_router() -> APIRouter:
    """创建OAuth授权回调路由。"""
    router = APIRouter(prefix="/callback", tags=["oauth"])

    @router.get("", response_class=HTMLResponse)
    def oauth_callback(
        request: Request,
        code: str = Query(..., description="1688返回的临时授权码"),
        state: str | None = Query(None, description="自定义状态参数"),
    ) -> str:
        """处理1688 OAuth授权回调。

        用户在1688授权页面确认后，会跳转到这个地址并带上code参数。
        前端需要捕获这个code，然后调用后端API完成店铺添加。
        """
        logger.info(f"收到OAuth回调: code={code[:10]}..., state={state}")

        # 返回一个简单的HTML页面，将code传递给前端
        html_content = f"""
        <!DOCTYPE html>
        <html>
        <head>
            <meta charset="UTF-8">
            <title>1688授权成功</title>
            <style>
                body {{
                    font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
                    display: flex;
                    justify-content: center;
                    align-items: center;
                    min-height: 100vh;
                    margin: 0;
                    background: #0F172A;
                    color: #F8FAFC;
                }}
                .container {{
                    text-align: center;
                    padding: 2rem;
                    background: #1E293B;
                    border-radius: 8px;
                    border: 1px solid #334155;
                    max-width: 500px;
                }}
                .success {{
                    color: #4FD1C5;
                    font-size: 48px;
                    margin-bottom: 1rem;
                }}
                h1 {{
                    font-size: 24px;
                    margin-bottom: 1rem;
                }}
                .code {{
                    background: #0F172A;
                    padding: 1rem;
                    border-radius: 4px;
                    font-family: monospace;
                    word-break: break-all;
                    margin: 1rem 0;
                    border: 1px solid #334155;
                }}
                .instructions {{
                    color: #94A3B8;
                    font-size: 14px;
                    line-height: 1.5;
                }}
                button {{
                    margin-top: 1rem;
                    padding: 0.75rem 1.5rem;
                    background: #38BDF8;
                    color: #0F172A;
                    border: none;
                    border-radius: 4px;
                    font-size: 14px;
                    font-weight: 600;
                    cursor: pointer;
                }}
                button:hover {{
                    background: #22D3EE;
                }}
            </style>
        </head>
        <body>
            <div class="container">
                <div class="success">✓</div>
                <h1>1688授权成功</h1>
                <p class="instructions">已获取到授权码，请复制以下代码到前端完成店铺添加</p>
                <div class="code" id="code">{code}</div>
                <button onclick="copyCode()">复制授权码</button>
                <p class="instructions" style="margin-top: 1rem;">
                    您可以关闭此页面，返回管理后台完成店铺配置。
                </p>
            </div>
            <script>
                function copyCode() {{
                    const codeElement = document.getElementById('code');
                    navigator.clipboard.writeText(codeElement.textContent).then(() => {{
                        alert('授权码已复制到剪贴板');
                    }});
                }}

                // 如果是在iframe或popup中，尝试通过postMessage传递code
                if (window.opener) {{
                    window.opener.postMessage({{
                        type: '1688_oauth_callback',
                        code: '{code}',
                        state: '{state or ""}'
                    }}, '*');
                }}
            </script>
        </body>
        </html>
        """
        return html_content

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
