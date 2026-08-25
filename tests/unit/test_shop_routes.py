"""验证店铺管理 API 可安全导入长效令牌且不回传秘密。"""

from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient
from pydantic import SecretStr

from auto_listing.domain.shop_credential import ShopCredential
from auto_listing.storage.sqlite_task_repository import SQLiteTaskRepository
from auto_listing.web.server import create_app


class _ShopManager:
    """模拟店铺长效令牌导入与保存。"""

    def __init__(self) -> None:
        """初始化导入参数记录。"""
        self.imported: dict[str, str] | None = None

    def import_refresh_token(self, **values: str) -> ShopCredential:
        """记录导入参数并返回模拟店铺凭证。"""
        self.imported = values
        now = datetime.utcnow()
        return ShopCredential(
            shop_id=values["shop_id"],
            shop_name=values["shop_name"],
            member_id="member-a",
            app_key=values["app_key"],
            app_secret=SecretStr(values["app_secret"]),
            access_token=SecretStr("access-secret"),
            refresh_token=SecretStr(values["refresh_token"]),
            access_token_expires_at=now + timedelta(hours=10),
            refresh_token_expires_at=now + timedelta(days=180),
            is_active=True,
            created_at=now,
            updated_at=now,
            last_refresh_at=now,
        )


def test_import_refresh_token_uses_server_app_credentials_and_hides_secrets(
    tmp_path: Path,
) -> None:
    """前端只需提交店铺和长效令牌，App Secret 必须来自服务器配置。"""
    manager = _ShopManager()
    settings = SimpleNamespace(
        alibaba_app_key=SecretStr("app-key"),
        alibaba_app_secret=SecretStr("app-secret"),
    )
    client = TestClient(
        create_app(
            task_repository=SQLiteTaskRepository(tmp_path / "tasks.sqlite3"),
            shop_credential_manager=manager,
            settings=settings,
        )
    )

    response = client.post(
        "/api/v2/shops/import-refresh-token",
        json={
            "shop_id": "shop-a",
            "shop_name": "A店",
            "refresh_token": "long-lived-token-a",
        },
    )

    assert response.status_code == 201
    assert manager.imported == {
        "shop_id": "shop-a",
        "shop_name": "A店",
        "app_key": "app-key",
        "app_secret": "app-secret",
        "refresh_token": "long-lived-token-a",
    }
    assert response.json()["authorization_status"] == "valid"
    assert "long-lived-token-a" not in response.text
    assert "app-secret" not in response.text


def test_legacy_oauth_exchange_endpoint_is_not_exposed(tmp_path: Path) -> None:
    """旧 OAuth 交换端点会回传令牌，正式应用不得注册该路由。"""
    app = create_app(
        task_repository=SQLiteTaskRepository(tmp_path / "tasks.sqlite3"),
    )

    response = TestClient(app).post(
        "/callback/exchange-token",
        params={
            "code": "temporary-code",
            "app_key": "browser-key",
            "app_secret": "browser-secret",
        },
    )

    assert response.status_code == 404


def test_legacy_shop_secret_write_endpoint_is_not_exposed(tmp_path: Path) -> None:
    """店铺写入只允许服务端应用密钥配合长效令牌导入。"""
    app = create_app(
        task_repository=SQLiteTaskRepository(tmp_path / "tasks.sqlite3"),
    )

    response = TestClient(app).post(
        "/api/v2/shops",
        json={
            "app_secret": "browser-secret",
            "oauth_response": {"refresh_token": "browser-refresh"},
        },
    )

    assert response.status_code == 405
