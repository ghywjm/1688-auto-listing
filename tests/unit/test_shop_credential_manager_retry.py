"""验证 Token 刷新对瞬时连接错误能自动重试。"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from threading import Event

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

    def post(self, url: str, data: dict[str, str], timeout: float) -> _FakeResponse:
        """弹出下一个脚本项：异常则抛出，否则返回响应。"""
        self.calls += 1
        if not self.scripted:
            raise AssertionError("post() 调用次数超过脚本长度")
        item = self.scripted.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


class _BlockingFakeHttpClient(_FakeHttpClient):
    """在首次 OAuth 请求中停顿，用于复现同店铺并发刷新。"""

    def __init__(self, scripted: list[object]) -> None:
        """初始化脚本响应与进入、释放事件。"""
        super().__init__(scripted)
        self.entered = Event()
        self.release = Event()

    def post(self, url: str, data: dict[str, str], timeout: float) -> _FakeResponse:
        """通知测试请求已进入，等待显式释放后返回。"""
        self.entered.set()
        assert self.release.wait(timeout=2)
        return super().post(url, data, timeout)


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


def test_import_refresh_token_validates_and_persists_rotated_token(
    tmp_path: Path,
) -> None:
    """导入长效令牌时必须立即向 1688 换取 Access Token 并保存旋转后令牌。"""
    repository = ShopCredentialRepository(tmp_path / "creds.db")
    client = _FakeHttpClient([_FakeResponse(_success_payload())])
    manager = ShopCredentialManager(repository, client)

    saved = manager.import_refresh_token(
        shop_id="SHOP-1",
        shop_name="测试店铺",
        app_key="appkey-1",
        app_secret="secret-1",
        refresh_token="long-lived-refresh",
    )

    assert client.calls == 1
    assert saved.member_id == "member-1"
    assert saved.access_token.get_secret_value() == "new-access"
    assert saved.refresh_token.get_secret_value() == "new-refresh"
    assert repository.load("SHOP-1").refresh_token.get_secret_value() == "new-refresh"
    assert saved.refresh_token_expires_at == datetime(2027, 8, 22, 4, 0)


def test_import_refresh_token_rejects_placeholder_without_network(
    tmp_path: Path,
) -> None:
    """历史脚本写入的占位长效令牌必须被显式拒绝。"""
    repository = ShopCredentialRepository(tmp_path / "creds.db")
    client = _FakeHttpClient([])
    manager = ShopCredentialManager(repository, client)

    with pytest.raises(TokenRefreshError, match="占位"):
        manager.import_refresh_token(
            shop_id="SHOP-1",
            shop_name="测试店铺",
            app_key="appkey-1",
            app_secret="secret-1",
            refresh_token="PLACEHOLDER_REFRESH_TOKEN",
        )

    assert client.calls == 0


def test_import_refresh_token_rejects_whitespace_shop_identity(tmp_path: Path) -> None:
    """店铺 ID 或名称只有空白时不得请求 1688 或写库。"""
    repository = ShopCredentialRepository(tmp_path / "creds.db")
    client = _FakeHttpClient([])
    manager = ShopCredentialManager(repository, client)

    with pytest.raises(TokenRefreshError, match="店铺ID和名称"):
        manager.import_refresh_token(
            shop_id="   ",
            shop_name="A店",
            app_key="app-key",
            app_secret="app-secret",
            refresh_token="long-refresh-token",
        )

    assert client.calls == 0
    assert manager.list_shops(active_only=False) == []


def test_all_credential_write_paths_reject_placeholder_refresh_token(
    tmp_path: Path,
) -> None:
    """旧新 API 共用的 add_shop 也必须拒绝占位令牌。"""
    repository = ShopCredentialRepository(tmp_path / "creds.db")
    manager = ShopCredentialManager(repository, _FakeHttpClient([]))
    payload = _success_payload()
    payload["refresh_token"] = "PLACEHOLDER_REFRESH_TOKEN"

    with pytest.raises(TokenRefreshError, match="占位"):
        manager.add_shop(
            shop_id="SHOP-1",
            shop_name="A店",
            app_key="app-key",
            app_secret="app-secret",
            oauth_response=payload,
        )

    assert manager.list_shops(active_only=False) == []


def test_same_shop_refresh_is_single_flight(tmp_path: Path) -> None:
    """并发请求只能用旧长效令牌刷新一次。"""
    repository = ShopCredentialRepository(tmp_path / "creds.db")
    _build_credential(tmp_path)
    client = _BlockingFakeHttpClient([_FakeResponse(_success_payload())])
    manager = ShopCredentialManager(repository, client)

    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(manager.get_valid_token, "SHOP-1")
        assert client.entered.wait(timeout=2)
        second = executor.submit(manager.get_valid_token, "SHOP-1")
        client.release.set()
        assert first.result(timeout=2) == "new-access"
        assert second.result(timeout=2) == "new-access"

    assert client.calls == 1
