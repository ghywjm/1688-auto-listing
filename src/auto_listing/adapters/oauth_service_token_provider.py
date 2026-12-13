"""从独立 OAuth 服务读取当前有效的 1688 access token。"""

import httpx

from auto_listing.domain.errors import ExternalConfigurationError


class OAuthServiceTokenProvider:
    """通过 OAuth 服务的受鉴权内部接口获取当前 access token。"""

    def __init__(
        self,
        service_url: str,
        api_token: str,
        member_id: str,
        http_client: httpx.Client,
    ) -> None:
        """保存 OAuth 接口地址、调用凭证和共享 HTTP 客户端。"""
        self._url = f"{service_url.rstrip('/')}/internal/access-token"
        self._api_token = api_token
        self._member_id = member_id
        self._http_client = http_client

    def get_access_token(self) -> str:
        """读取 OAuth 服务当前有效 token，刷新职责由 OAuth 服务负责。"""
        try:
            response = self._http_client.post(
                self._url,
                headers={"X-API-Token": self._api_token},
                json={"member_id": self._member_id},
                timeout=10.0,
            )
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise ExternalConfigurationError(
                "无法从云端 OAuth 服务获取有效的 1688 access token"
            ) from exc

        if (
            not isinstance(payload, dict)
            or payload.get("success") is not True
            or payload.get("member_id") != self._member_id
        ):
            raise ExternalConfigurationError(
                "云端 OAuth 服务未确认当前账号的 token 请求"
            )

        access_token = payload.get("access_token")
        if not isinstance(access_token, str) or not access_token:
            raise ExternalConfigurationError(
                "云端 OAuth 服务未返回有效的 1688 access token"
            )
        return access_token
