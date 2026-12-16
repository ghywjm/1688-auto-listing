"""验证店铺授权归属、有效期、接口脱敏和瞬时错误重试。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from auto_listing.domain.shop_credential import ShopCredential
from auto_listing.services.shop_credential_manager import (
    ShopCredentialManager,
    TokenRefreshError,
)
from auto_listing.web.shop_routes import create_shop_router


class _FakeRepository:
    """用内存保存凭证，模拟旧 SQLite 和 PostgreSQL 的时间格式。"""

    def __init__(self, *credentials: ShopCredential) -> None:
        """写入测试所需的初始店铺。"""
        self.items = {item.shop_id: item for item in credentials}

    def load(self, shop_id: str) -> ShopCredential:
        """按店铺编号读取凭证。"""
        return self.items[shop_id]

    def save(self, credential: ShopCredential) -> None:
        """保存测试中的授权变更。"""
        self.items[credential.shop_id] = credential

    def list_all(self, active_only: bool = True) -> list[ShopCredential]:
        """批量刷新时只返回启用的店铺。"""
        return [item for item in self.items.values() if item.is_active or not active_only]


class _FakeResponse:
    """模拟 1688 OAuth 成功响应。"""

    def __init__(self, payload: dict[str, object]) -> None:
        """保存负载并提供 raise_for_status/json 接口。"""
        self._payload = payload

    def raise_for_status(self) -> None:
        """成功响应不需要抛错。"""
        return None

    def json(self) -> dict[str, object]:
        """返回构造时传入的负载。"""
        return self._payload


class _FakeHttpClient:
    """按调用顺序返回响应或抛出异常的 httpx.Client 替身。"""

    def __init__(self, scripted: list[object]) -> None:
        """保存脚本化响应/异常队列并初始化计数器。"""
        self.scripted = list(scripted)
        self.calls = 0
        self.urls: list[str] = []
        self.requests: list[dict[str, str]] = []

    def post(self, url: str, data: dict[str, str], timeout: float) -> _FakeResponse:
        """弹出下一个脚本项：异常则抛出，否则返回响应。"""
        self.calls += 1
        self.urls.append(url)
        self.requests.append(data)
        if not self.scripted:
            raise AssertionError("post() 调用次数超过脚本长度")
        item = self.scripted.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


def _build_credential() -> ShopCredential:
    """构造旧版无时区 UTC 凭证，令访问令牌即将过期。"""
    now = datetime.now(UTC).replace(tzinfo=None)
    return ShopCredential(
        shop_id="SHOP-1",
        shop_name="测试店铺",
        member_id="member-1",
        app_key="appkey-1",
        app_secret=SecretStr("secret-1"),
        access_token=SecretStr("old-access"),
        refresh_token=SecretStr("old-refresh"),
        access_token_expires_at=now + timedelta(seconds=10),
        refresh_token_expires_at=now + timedelta(days=180),
        is_active=True,
        created_at=now,
        updated_at=now,
        last_refresh_at=None,
    )


def _success_payload() -> dict[str, object]:
    """构造 1688 OAuth 成功响应。"""
    return {
        "access_token": "new-access",
        "refresh_token": "new-refresh",
        "expires_in": 36000,
        "refresh_token_timeout": "20270822120000+0800",
        "memberId": "member-1",
    }


def test_refresh_retries_on_connection_refused_then_succeeds() -> None:
    """初次 ECONNREFUSED 时应重试，再次调用成功即返回新 token。"""
    credential = _build_credential()
    repo = _FakeRepository(credential)
    fake_client = _FakeHttpClient(
        [
            httpx.ConnectError("Connection refused"),
            _FakeResponse(_success_payload()),
        ]
    )
    manager = ShopCredentialManager(repo, fake_client)
    # 缩短退避，避免 CI 等待
    manager._RETRY_BACKOFF_SECONDS = 0.0  # noqa: SLF001

    result = manager.refresh_shop_token(credential.shop_id)

    assert fake_client.calls == 2
    assert fake_client.urls == [
        "https://gw.open.1688.com/openapi/param2/1/system.oauth2/getToken/appkey-1",
        "https://gw.open.1688.com/openapi/param2/1/system.oauth2/getToken/appkey-1",
    ]
    assert result.access_token.get_secret_value() == "new-access"
    assert result.refresh_token.get_secret_value() == "new-refresh"
    assert result.refresh_token_expires_at == datetime(2027, 8, 22, 4, tzinfo=UTC)


def test_refresh_does_not_retry_on_http_status_error() -> None:
    """HTTPStatusError 属于已收到响应，不应触发重试。"""
    credential = _build_credential()
    repo = _FakeRepository(credential)
    fake_client = _FakeHttpClient(
        [
            httpx.HTTPStatusError(
                "401", request=httpx.Request("POST", "x"), response=httpx.Response(401)
            )
        ]
    )
    manager = ShopCredentialManager(repo, fake_client)
    manager._RETRY_BACKOFF_SECONDS = 0.0  # noqa: SLF001

    with pytest.raises(TokenRefreshError, match="网络请求失败"):
        manager.refresh_shop_token(credential.shop_id)

    assert fake_client.calls == 1


def test_refresh_gives_up_after_max_retries() -> None:
    """ECONNREFUSED 连续达到上限时抛 TokenRefreshError。"""
    repo = _FakeRepository(_build_credential())
    fake_client = _FakeHttpClient(
        [
            httpx.ConnectError("Connection refused"),
            httpx.ConnectError("Connection refused"),
            httpx.ConnectError("Connection refused"),
        ]
    )
    manager = ShopCredentialManager(repo, fake_client)
    manager._RETRY_BACKOFF_SECONDS = 0.0  # noqa: SLF001

    with pytest.raises(TokenRefreshError, match="网络请求失败"):
        manager.refresh_shop_token("SHOP-1")

    assert fake_client.calls == 3


def _authorization_client(repo: _FakeRepository, *responses: object) -> TestClient:
    """挂载独立授权路由，固定巨妙的环境账号并隔绝外部请求。"""
    app = FastAPI()
    app.state.shop_credential_manager = ShopCredentialManager(
        repo, _FakeHttpClient(list(responses))
    )
    app.state.shop_accounts = lambda: {"jumiao": "jumiao-member"}
    app.include_router(create_shop_router())
    return TestClient(app)


def _manual_request(shop_id: str, oauth: dict[str, object]) -> dict[str, object]:
    """生成模拟的授权表单。"""
    return {
        "shop_id": shop_id,
        "shop_name": "测试店铺",
        "app_key": "appkey-1",
        "app_secret": "sample-app-secret",
        "oauth_response": oauth,
    }


@pytest.mark.parametrize("operation", ["bind", "update", "refresh", "jumiao"])
def test_different_member_cannot_replace_shop_authorization(operation: str) -> None:
    """不允许用另一会员覆盖已保存或环境中配置的授权。"""
    original = _build_credential()
    original.is_active = operation == "refresh"
    repo = _FakeRepository(original)
    oauth = {**_success_payload(), "memberId": "other-member"}
    with _authorization_client(repo, _FakeResponse(oauth)) as client:
        if operation == "refresh":
            response = client.post("/api/v2/shops/SHOP-1/refresh")
        elif operation == "update":
            response = client.put("/api/v2/shops/SHOP-1", json={"oauth_response": oauth})
        else:
            shop_id = "jumiao" if operation == "jumiao" else "SHOP-1"
            response = client.post("/api/v2/shops", json=_manual_request(shop_id, oauth))

    assert response.status_code == 409
    assert "已保留原授权" in response.json()["detail"]
    assert repo.items == {"SHOP-1": original}
    assert original.access_token.get_secret_value() == "old-access"
    assert original.refresh_token.get_secret_value() == "old-refresh"
    for secret in ("sample-app-secret", "new-access", "new-refresh", "other-member"):
        assert secret not in response.text


@pytest.mark.parametrize("operation", ["bind", "update"])
def test_same_member_reauthorization_keeps_disabled_state(operation: str) -> None:
    """同账号重新授权可换令牌，不能重置启用状态、创建或上次刷新时间。"""
    original = _build_credential()
    original.is_active = False
    original.last_refresh_at = original.created_at
    repo = _FakeRepository(original)
    oauth = {**_success_payload(), "expires_in": "36000"}
    with _authorization_client(repo) as client:
        if operation == "bind":
            response = client.post("/api/v2/shops", json=_manual_request("SHOP-1", oauth))
            assert response.status_code == 201
        else:
            response = client.put("/api/v2/shops/SHOP-1", json={"oauth_response": oauth})
            assert response.status_code == 200
    assert response.json()["is_active"] is False
    assert response.json()["refresh_token_expires_at"] == "2027-08-22T04:00:00+00:00"
    assert "new-access" not in response.text
    assert "new-refresh" not in response.text
    assert "sample-app-secret" not in response.text
    saved = repo.load("SHOP-1")
    assert saved.access_token.get_secret_value() == "new-access"
    assert saved.refresh_token.get_secret_value() == "new-refresh"
    assert saved.created_at == original.created_at.replace(tzinfo=UTC)
    assert saved.last_refresh_at == saved.created_at
    assert saved.updated_at.tzinfo == UTC


@pytest.mark.parametrize("source", ["active", "disabled", "environment"])
def test_member_cannot_be_registered_to_two_shops(source: str) -> None:
    """已启用、已停用和巨妙环境账号都不能重复绑定给另一店铺。"""
    original = _build_credential()
    original.is_active = source == "active"
    repo = _FakeRepository(original)
    member_id = "jumiao-member" if source == "environment" else "member-1"
    oauth = {**_success_payload(), "memberId": member_id}
    with _authorization_client(repo) as client:
        response = client.post("/api/v2/shops", json=_manual_request("SHOP-2", oauth))
    assert response.status_code == 409
    assert "其他店铺" in response.json()["detail"]
    assert repo.items == {"SHOP-1": original}
    for secret in ("sample-app-secret", "new-access", "new-refresh", member_id):
        assert secret not in response.text


@pytest.mark.parametrize("missing", ["memberId", "expires_in"])
def test_manual_authorization_validation_does_not_echo_secrets(missing: str) -> None:
    """缺少必要字段时，错误响应不能回显输入凭证。"""
    repo = _FakeRepository()
    oauth = _success_payload()
    del oauth[missing]
    with _authorization_client(repo) as client:
        response = client.post("/api/v2/shops", json=_manual_request("SHOP-1", oauth))
    assert response.status_code == 422
    assert not repo.items
    for secret in ("new-access", "new-refresh", "sample-app-secret"):
        assert secret not in response.text


def test_automatic_refresh_accepts_missing_member_and_reuses_shop_refresh_token() -> None:
    """平台仅返回新访问令牌时，沿用本店身份、刷新令牌和旧有效期。"""
    original = _build_credential()
    repo = _FakeRepository(original)
    http = _FakeHttpClient([_FakeResponse({"access_token": "new-access", "expires_in": 36000})])
    manager = ShopCredentialManager(repo, http)
    assert manager.get_valid_token("SHOP-1") == "new-access"
    assert http.requests[0]["refresh_token"] == "old-refresh"
    saved = repo.load("SHOP-1")
    assert saved.member_id == "member-1"
    assert saved.refresh_token.get_secret_value() == "old-refresh"
    assert saved.refresh_token_expires_at == original.refresh_token_expires_at.replace(tzinfo=UTC)
    assert saved.last_refresh_at.tzinfo == UTC
    assert manager.get_valid_token("SHOP-1") == "new-access"
    assert http.calls == 1


@pytest.mark.parametrize(
    ("timeout", "expected"),
    [
        ("20270822120000-05:30", "2027-08-22T17:30:00+00:00"),
        ("20270822120000", "2027-08-22T12:00:00+00:00"),
    ],
)
def test_manual_expiry_converts_offset_or_legacy_utc(timeout: str, expected: str) -> None:
    """按平台偏移换算时间，无偏移的旧格式继续按 UTC 处理。"""
    repo = _FakeRepository()
    oauth = {**_success_payload(), "refresh_token_timeout": timeout}
    with _authorization_client(repo) as client:
        response = client.post("/api/v2/shops", json=_manual_request("SHOP-1", oauth))
    assert response.status_code == 201
    assert response.json()["refresh_token_expires_at"] == expected


def test_batch_refresh_redacts_upstream_errors_and_handles_mixed_timestamps(caplog) -> None:
    """批量刷新支持两种时间格式，错误记录和日志均不回显平台返回内容。"""
    due = _build_credential()
    fresh = due.model_copy(
        update={
            "shop_id": "SHOP-2",
            "access_token_expires_at": datetime.now(UTC) + timedelta(hours=6),
        }
    )
    disabled = due.model_copy(update={"shop_id": "SHOP-3", "is_active": False})
    repo = _FakeRepository(due, fresh, disabled)
    with _authorization_client(
        repo, _FakeResponse({"error_description": "sample-app-secret"})
    ) as client:
        response = client.post("/api/v2/shops/refresh-all")
    assert response.status_code == 200
    assert response.json()["results"] == {
        "SHOP-1": "error: 1688 未返回有效的访问令牌，请重新授权",
        "SHOP-2": "skipped",
    }
    assert "sample-app-secret" not in response.text
    assert "sample-app-secret" not in caplog.text
