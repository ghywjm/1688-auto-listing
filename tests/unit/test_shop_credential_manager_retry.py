"""验证 Token 刷新对瞬时连接错误能自动重试。"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr

from auto_listing.domain.shop_credential import ShopCredential
from auto_listing.services.shop_credential_manager import (
    ShopCredentialManager,
    TokenRefreshError,
)
from auto_listing.storage.shop_credential_repository import ShopCredentialRepository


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

    def post(self, url: str, data: dict[str, str], timeout: float) -> _FakeResponse:
        """弹出下一个脚本项：异常则抛出，否则返回响应。"""
        self.calls += 1
        self.urls.append(url)
        if not self.scripted:
            raise AssertionError("post() 调用次数超过脚本长度")
        item = self.scripted.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


def _build_credential(tmp_path: Path) -> ShopCredential:
    """写入一个即将过期的店铺凭证，便于触发刷新路径。"""
    repo = ShopCredentialRepository(tmp_path / "creds.db")
    now = datetime.utcnow()
    credential = ShopCredential(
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
    repo.save(credential)
    return credential


def _success_payload() -> dict[str, object]:
    """构造 1688 OAuth 成功响应。"""
    return {
        "access_token": "new-access",
        "refresh_token": "new-refresh",
        "expires_in": 36000,
        "refresh_token_timeout": "20270822120000+0800",
        "memberId": "member-1",
    }


def test_refresh_retries_on_connection_refused_then_succeeds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """初次 ECONNREFUSED 时应重试，再次调用成功即返回新 token。"""
    repo = ShopCredentialRepository(tmp_path / "creds.db")
    credential = _build_credential(tmp_path)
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


def test_refresh_does_not_retry_on_http_status_error(
    tmp_path: Path,
) -> None:
    """HTTPStatusError 属于已收到响应，不应触发重试。"""
    repo = ShopCredentialRepository(tmp_path / "creds.db")
    credential = _build_credential(tmp_path)
    fake_client = _FakeHttpClient(
        [httpx.HTTPStatusError("401", request=httpx.Request("POST", "x"), response=httpx.Response(401))]
    )
    manager = ShopCredentialManager(repo, fake_client)
    manager._RETRY_BACKOFF_SECONDS = 0.0  # noqa: SLF001

    with pytest.raises(TokenRefreshError, match="网络请求失败"):
        manager.refresh_shop_token(credential.shop_id)

    assert fake_client.calls == 1


def test_refresh_gives_up_after_max_retries(
    tmp_path: Path,
) -> None:
    """ECONNREFUSED 连续达到上限时抛 TokenRefreshError。"""
    repo = ShopCredentialRepository(tmp_path / "creds.db")
    _build_credential(tmp_path)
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
