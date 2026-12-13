"""验证业务后端从云端 OAuth 服务读取当前 1688 access token。"""

from urllib.parse import parse_qs

import httpx
import pytest
from pydantic import SecretStr

from auto_listing.adapters.alibaba1688_client import Alibaba1688Client
from auto_listing.adapters.oauth_service_token_provider import OAuthServiceTokenProvider
from auto_listing.app import build_alibaba_client
from auto_listing.config import Settings
from auto_listing.domain.errors import ExternalConfigurationError


def test_provider_reads_access_token_from_protected_cloud_endpoint() -> None:
    """使用 member_id 和服务令牌访问 OAuth 内部接口，不暴露 refresh token。"""

    def handler(request: httpx.Request) -> httpx.Response:
        """验证内部接口请求格式并返回模拟的有效 token。"""
        assert request.method == "POST"
        assert request.url == "http://oauth.internal:3389/internal/access-token"
        assert request.headers["X-API-Token"] == "service-secret"
        assert request.read() == b'{"member_id":"member-1"}'
        return httpx.Response(
            200,
            json={
                "success": True,
                "member_id": "member-1",
                "access_token": "latest-access-token",
                "expires_at": "2026-12-13T15:16:10",
            },
        )

    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    provider = OAuthServiceTokenProvider(
        service_url="http://oauth.internal:3389/",
        api_token="service-secret",
        member_id="member-1",
        http_client=http_client,
    )

    assert provider.get_access_token() == "latest-access-token"


def test_provider_reports_unavailable_token_without_echoing_secrets() -> None:
    """OAuth 服务未能返回有效 token 时给出不包含凭证内容的错误。"""

    def handler(_: httpx.Request) -> httpx.Response:
        """模拟 OAuth 服务无法刷新指定账号的响应。"""
        return httpx.Response(409, json={"detail": "refresh token 已过期"})

    provider = OAuthServiceTokenProvider(
        service_url="http://oauth.internal:3389",
        api_token="service-secret",
        member_id="member-1",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    with pytest.raises(ExternalConfigurationError, match="云端 OAuth 服务") as error:
        provider.get_access_token()

    assert "service-secret" not in str(error.value)
    assert "latest-access-token" not in str(error.value)


@pytest.mark.parametrize(
    "payload",
    [
        {
            "success": False,
            "member_id": "member-1",
            "access_token": "unexpected-token",
        },
        {
            "success": True,
            "member_id": "another-member",
            "access_token": "unexpected-token",
        },
    ],
)
def test_provider_rejects_unsuccessful_or_wrong_account_response(payload: dict) -> None:
    """只接受成功且 member_id 与请求账号一致的 OAuth 响应。"""

    def handler(_: httpx.Request) -> httpx.Response:
        """模拟错误账号或失败状态但带有 token 的响应。"""
        return httpx.Response(200, json=payload)

    provider = OAuthServiceTokenProvider(
        service_url="http://oauth.internal:3389",
        api_token="service-secret",
        member_id="member-1",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    with pytest.raises(ExternalConfigurationError, match="云端 OAuth 服务"):
        provider.get_access_token()


def test_alibaba_client_uses_latest_token_for_each_api_request() -> None:
    """1688 请求签名和表单都使用动态读取的 token，而不是启动时的旧值。"""

    def handler(request: httpx.Request) -> httpx.Response:
        """验证 1688 请求携带最新读取的 token。"""
        form = parse_qs(request.content.decode("utf-8"))
        assert form["access_token"] == ["latest-access-token"]
        return httpx.Response(
            200,
            json={"success": "true", "products": []},
        )

    client = Alibaba1688Client(
        "123456",
        "secret",
        "stale-startup-token",
        httpx.Client(transport=httpx.MockTransport(handler)),
        access_token_provider=lambda: "latest-access-token",
    )

    assert client.search_categories("帽子") == []


def test_cloud_refresh_setting_uses_oauth_service_in_business_client(tmp_path) -> None:
    """线上自动刷新开启时业务客户端使用云端 token，而非静态 env token。"""
    oauth_requests = 0

    def handler(request: httpx.Request) -> httpx.Response:
        """分别模拟 OAuth token 获取和 1688 类目查询。"""
        nonlocal oauth_requests
        if request.url.path == "/internal/access-token":
            oauth_requests += 1
            assert request.headers["X-API-Token"] == "service-secret"
            assert request.read() == b'{"member_id":"member-1"}'
            return httpx.Response(
                200,
                json={
                    "success": True,
                    "member_id": "member-1",
                    "access_token": "latest-access-token",
                },
            )

        form = parse_qs(request.content.decode("utf-8"))
        assert form["access_token"] == ["latest-access-token"]
        return httpx.Response(200, json={"success": "true", "products": []})

    settings = Settings(
        project_root=tmp_path,
        _env_file=None,
        token_auto_refresh_enabled=True,
        alibaba_app_key=SecretStr("123456"),
        alibaba_app_secret=SecretStr("app-secret"),
        alibaba_access_token=SecretStr("stale-startup-token"),
        oauth_service_url="http://oauth.internal:3389",
        oauth_service_api_token=SecretStr("service-secret"),
        alibaba_member_id="member-1",
    )
    http_client = httpx.Client(transport=httpx.MockTransport(handler))

    client = build_alibaba_client(settings, http_client)

    assert client is not None
    assert client.search_categories("帽子") == []
    assert oauth_requests == 2


def test_cloud_refresh_setting_rejects_missing_oauth_configuration(tmp_path) -> None:
    """云端自动刷新不能因 OAuth 配置缺失而回退到静态 token。"""
    settings = Settings(
        project_root=tmp_path,
        _env_file=None,
        token_auto_refresh_enabled=True,
        alibaba_app_key=SecretStr("123456"),
        alibaba_app_secret=SecretStr("app-secret"),
        alibaba_access_token=SecretStr("stale-startup-token"),
    )
    http_client = httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200)))

    with pytest.raises(ExternalConfigurationError, match="云端 token 自动刷新"):
        build_alibaba_client(settings, http_client)
