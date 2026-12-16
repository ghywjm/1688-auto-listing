"""验证飞书店铺目录隔离、部分更新及密钥脱敏。"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from auto_listing.services.listing_shop_service import ListingShopService
from auto_listing.storage.database import Postgres, connect_repository
from auto_listing.storage.listing_shops import ListingShopRepository
from auto_listing.web.listing_shop_routes import create_listing_shop_router


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    """创建只路由到本地 SQLite 测试表的店铺 API。"""
    database_path = tmp_path / "listing-shops.sqlite3"
    connection = sqlite3.connect(database_path)
    connection.execute(
        """
        CREATE TABLE shops (
            shop_id TEXT PRIMARY KEY,
            shop_name TEXT NOT NULL,
            feishu_app_id TEXT NOT NULL,
            feishu_app_secret TEXT NOT NULL,
            feishu_base_token TEXT NOT NULL,
            feishu_table_id TEXT NOT NULL,
            feishu_ready_field TEXT NOT NULL,
            auto_receive BOOLEAN NOT NULL,
            is_active BOOLEAN NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    connection.execute(
        "CREATE UNIQUE INDEX unique_shop_source ON shops(feishu_base_token, feishu_table_id) "
        "WHERE feishu_base_token <> '' AND feishu_table_id <> ''"
    )
    now = datetime.now(UTC).isoformat()
    connection.executemany(
        """
        INSERT INTO shops VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                "jumiao",
                "巨妙",
                "jumiao-app",
                "jumiao-secret",
                "jumiao-base",
                "jumiao-table",
                "复选框",
                1,
                1,
                now,
                now,
            ),
            (
                "second-shop",
                "第二店",
                "second-app",
                "second-secret",
                "second-base",
                "second-table",
                "是否已接收",
                0,
                1,
                now,
                now,
            ),
        ],
    )
    connection.commit()
    connection.close()
    monkeypatch.setattr(
        "auto_listing.storage.listing_shops.connect_repository",
        lambda _database: connect_repository(database_path),
    )

    repository = ListingShopRepository(Postgres("dbname=isolated-test"))
    app = FastAPI()
    app.state.listing_shop_service = ListingShopService(repository)
    app.state.settings = SimpleNamespace(feishu_enabled=True)
    app.include_router(create_listing_shop_router())
    return TestClient(app)


def test_shop_detail_is_scoped_to_requested_shop_and_never_returns_secret(
    client: TestClient,
) -> None:
    """读取第二家店时不串用默认店铺信息，且响应不含密钥。"""
    response = client.get("/api/v2/listing-shops/second-shop")

    assert response.status_code == 200
    assert response.json() == {
        "shop_id": "second-shop",
        "shop_name": "第二店",
        "uses_shared_app": False,
        "feishu_app_id": "second-app",
        "feishu_table_id": "second-table",
        "feishu_ready_field": "是否已接收",
        "auto_receive": False,
        "is_active": True,
        "has_source": True,
        "account_bound": False,
        "member_id": "",
        "has_feishu_app_secret": True,
        "created_at": response.json()["created_at"],
        "updated_at": response.json()["updated_at"],
    }
    assert "second-secret" not in response.text
    assert "jumiao-secret" not in response.text
    assert "second-base" not in response.text
    assert "feishu_base_token" not in response.json()
    assert "feishu_app_secret" not in response.json()


def test_shop_directory_lists_registered_shops_without_secrets(client: TestClient) -> None:
    """目录只返回已登记店铺的安全配置摘要。"""
    response = client.get("/api/v2/listing-shops")

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 2
    assert body["intake_enabled"] is True
    assert [shop["shop_id"] for shop in body["shops"]] == ["jumiao", "second-shop"]
    assert body["shops"][0] == {
        "shop_id": "jumiao",
        "shop_name": "巨妙",
        "auto_receive": True,
        "has_source": True,
        "account_bound": False,
        "member_id": "",
        "is_active": True,
        "has_feishu_app_secret": True,
    }
    assert "jumiao-secret" not in response.text
    assert "second-secret" not in response.text
    assert "jumiao-base" not in response.text
    assert "second-base" not in response.text


def test_patch_updates_only_requested_shop_fields_and_does_not_echo_secret(
    client: TestClient,
) -> None:
    """部分更新只作用于路径店铺，并且密钥只通过 configured 标记确认。"""
    response = client.patch(
        "/api/v2/listing-shops/second-shop",
        json={
            "feishu_app_secret": "new-second-secret",
            "feishu_base_token": "updated-second-base",
            "auto_receive": True,
        },
    )

    assert response.status_code == 200
    assert response.json()["has_feishu_app_secret"] is True
    assert response.json()["has_source"] is True
    assert response.json()["auto_receive"] is True
    assert "new-second-secret" not in response.text
    assert "updated-second-base" not in response.text
    assert "feishu_base_token" not in response.json()
    assert "feishu_app_secret" not in response.json()

    jumiao = client.get("/api/v2/listing-shops/jumiao").json()
    second = client.get("/api/v2/listing-shops/second-shop").json()
    assert jumiao["feishu_table_id"] == "jumiao-table"
    assert jumiao["auto_receive"] is True
    assert second["feishu_app_id"] == "second-app"
    assert second["auto_receive"] is True


def test_missing_shop_returns_not_found_without_creating_a_registry_row(
    client: TestClient,
) -> None:
    """不存在的店铺返回 404，PATCH 不隐式创建新登记。"""
    response = client.get("/api/v2/listing-shops/not-registered")
    assert response.status_code == 404

    response = client.patch(
        "/api/v2/listing-shops/not-registered",
        json={"feishu_base_token": "should-not-create"},
    )
    assert response.status_code == 404
    assert client.get("/api/v2/listing-shops").json()["total"] == 2


def test_patch_cannot_change_the_registry_key(client: TestClient) -> None:
    """店铺 ID 属于 registry 固定键，不能由配置补丁变更。"""
    response = client.patch(
        "/api/v2/listing-shops/second-shop",
        json={"shop_id": "jumiao"},
    )

    assert response.status_code == 422


def test_blank_patch_secret_keeps_the_existing_value(client: TestClient) -> None:
    """PATCH 中留空的应用密钥表示不变更已有密钥。"""
    response = client.patch(
        "/api/v2/listing-shops/second-shop",
        json={"feishu_app_secret": ""},
    )

    assert response.status_code == 200
    shop = client.app.state.listing_shop_service.get_shop("second-shop")
    assert shop.feishu_app_secret.get_secret_value() == "second-secret"
    assert "second-secret" not in response.text


def test_create_shop_defaults_to_manual_intake_and_returns_no_tokens(
    client: TestClient,
) -> None:
    """新店经 POST 登记，默认不自动接收且响应不含 Feishu token。"""
    response = client.post(
        "/api/v2/listing-shops",
        json={
            "shop_id": "new-shop",
            "shop_name": "新店",
            "feishu_app_id": "new-app",
            "feishu_app_secret": "new-secret",
            "feishu_base_token": "new-base",
            "feishu_table_id": "new-table",
            "feishu_ready_field": "已接收",
        },
    )

    assert response.status_code == 201
    assert response.json()["shop_id"] == "new-shop"
    assert response.json()["shop_name"] == "新店"
    assert response.json()["auto_receive"] is False
    assert response.json()["has_source"] is True
    assert response.json()["has_feishu_app_secret"] is True
    assert "new-secret" not in response.text
    assert "new-base" not in response.text
    assert client.get("/api/v2/listing-shops").json()["total"] == 3


def test_create_duplicate_shop_id_returns_conflict(client: TestClient) -> None:
    """重复 registry 主键返回冲突，既有店铺不被覆盖。"""
    response = client.post(
        "/api/v2/listing-shops",
        json={"shop_id": "jumiao", "shop_name": "覆盖尝试"},
    )

    assert response.status_code == 409
    assert client.get("/api/v2/listing-shops/jumiao").json()["shop_name"] == "巨妙"
    assert client.get("/api/v2/listing-shops").json()["total"] == 2


def test_shared_application_only_applies_to_a_complete_source(client: TestClient) -> None:
    """共享应用最多补齐应用凭证，店铺各自必须指定完整的表格来源。"""
    service = ListingShopService(
        client.app.state.listing_shop_service.repository,
        default_app_id="shared-app",
        default_app_secret="shared-secret",
    )
    client.app.state.listing_shop_service = service
    for shop_id, extra in (
        ("no-table", {}),
        ("half-app", {"feishu_app_id": "isolated", "feishu_table_id": "half-table"}),
        ("half-secret", {"feishu_app_secret": "isolated", "feishu_table_id": "other-table"}),
        ("shared", {"feishu_table_id": "shared-table"}),
    ):
        response = client.post(
            "/api/v2/listing-shops",
            json={"shop_id": shop_id, "shop_name": shop_id, "feishu_base_token": "base", **extra},
        )
        if shop_id.startswith("half-"):
            assert response.status_code == 422
            assert "isolated" not in response.text
            continue
        assert response.status_code == 201
        assert response.json()["uses_shared_app"]
        assert response.json()["has_source"] == (shop_id == "shared")
        assert "shared-secret" not in response.text

    assert [shop.shop_id for shop in service.list_intake_shops()] == ["jumiao"]
    assert (
        client.patch("/api/v2/listing-shops/no-table", json={"auto_receive": True}).status_code
        == 422
    )
    assert client.patch("/api/v2/listing-shops/shared", json={"auto_receive": True}).is_success
    assert client.patch("/api/v2/listing-shops/jumiao", json={"is_active": False}).is_success
    (shared,) = service.list_intake_shops()
    assert shared.shop_id == "shared"
    assert shared.feishu_app_id == "shared-app"
    assert shared.feishu_app_secret.get_secret_value() == "shared-secret"
    assert shared.base_token == "base"
    assert not service.repository.load("shared").feishu_app_secret.get_secret_value()
    assert not service.repository.load("shared").feishu_app_id


def test_changing_feishu_app_requires_matching_secret_and_can_restore_shared(
    client: TestClient,
) -> None:
    """更换应用不能复用旧密钥，切回共享时移除原店的独立密钥。"""
    service = ListingShopService(
        client.app.state.listing_shop_service.repository,
        default_app_id="shared-app",
        default_app_secret="shared-key",
    )
    client.app.state.listing_shop_service = service
    path = "/api/v2/listing-shops/second-shop"
    assert client.patch(path, json={"feishu_app_id": "another"}).status_code == 422
    assert service.get_shop("second-shop").feishu_app_id == "second-app"
    response = client.patch(path, json={"feishu_app_id": ""})
    assert response.json()["uses_shared_app"] and response.json()["feishu_app_id"] == "shared-app"
    assert not service.repository.load("second-shop").feishu_app_secret.get_secret_value()
    assert client.patch(path, json={"feishu_app_secret": "secret-only"}).status_code == 422
    assert client.get(path).json()["uses_shared_app"]
    changed = client.patch(path, json={"feishu_app_id": "another", "feishu_app_secret": "new-key"})
    assert not changed.json()["uses_shared_app"] and changed.json()["has_source"]
    assert "new-key" not in changed.text and "shared-key" not in response.text


def test_cannot_create_auto_receiving_shop_without_a_source(client: TestClient) -> None:
    """拒绝启用没有表格的店铺，失败时不留下半成品。"""
    response = client.post(
        "/api/v2/listing-shops",
        json={"shop_id": "empty", "shop_name": "未配置", "auto_receive": True},
    )
    assert response.status_code == 422
    assert client.get("/api/v2/listing-shops/empty").status_code == 404


@pytest.mark.parametrize("method", ["POST", "PATCH"])
def test_source_conflicts_do_not_expose_or_replace_another_shop(method, client: TestClient) -> None:
    """重复来源在新增或更新时均被拒绝，并保留另一家店铺原有的绑定。"""
    payload = {"feishu_base_token": " jumiao-base ", "feishu_table_id": "jumiao-table"}
    path = "/api/v2/listing-shops"
    if method == "POST":
        payload.update(shop_id="copy", shop_name="新店")
    else:
        path += "/second-shop"
    response = client.request(method, path, json=payload)
    assert response.status_code == 409
    assert "jumiao-base" not in response.text
    assert client.app.state.listing_shop_service.get_shop("second-shop").base_token == "second-base"


@pytest.mark.parametrize(
    ("method", "path", "payload"),
    [
        ("POST", "", {"feishu_app_secret": "private-secret", "feishu_base_token": "private-base"}),
        ("PATCH", "/jumiao", {"feishu_app_secret": "private-secret", "shop_name": None}),
        ("PATCH", "/jumiao", {"feishu_base_token": ["private-base"]}),
    ],
)
def test_validation_errors_never_reflect_submitted_secrets(method, path, payload, client) -> None:
    """缺字段、格式错误和空值校验均不把入参明文写入 HTTP 响应。"""
    response = client.request(method, "/api/v2/listing-shops" + path, json=payload)
    assert response.status_code == 422
    assert "private-secret" not in response.text
    assert "private-base" not in response.text


def test_directory_projects_bound_1688_member_without_exposing_credentials(
    client: TestClient,
) -> None:
    """安全目录能投影已绑定会员，同时不回传 1688 凭证字段。"""
    client.app.state.shop_credential_manager = SimpleNamespace(
        list_shops=lambda active_only=False: (
            [SimpleNamespace(shop_id="second-shop", member_id="member-200", is_active=True)]
            if active_only
            else [SimpleNamespace(shop_id="jumiao", member_id="inactive", is_active=False)]
        )
    )

    response = client.get("/api/v2/listing-shops")

    assert response.status_code == 200
    entry = next(shop for shop in response.json()["shops"] if shop["shop_id"] == "second-shop")
    assert entry["account_bound"] is True
    assert entry["member_id"] == "member-200"
    assert "member-200" in response.text
    assert "feishu_app_secret" not in entry
    assert "app_secret" not in entry
    assert "access_token" not in response.text
    assert "refresh_token" not in response.text


def test_auto_receive_requires_the_corresponding_active_1688_account(client: TestClient) -> None:
    """授权清单中的环境账号可无会员编号，未绑定店铺禁止自动接收。"""
    client.app.state.shop_accounts = lambda: {"jumiao": ""}
    client.app.state.shop_credential_manager = SimpleNamespace(
        list_shops=lambda active_only: [SimpleNamespace(shop_id="second-shop", member_id="ignored")]
    )
    path = "/api/v2/listing-shops"
    jumiao, second = client.get(path).json()["shops"]
    assert jumiao["account_bound"] is True and jumiao["member_id"] == ""
    assert second["account_bound"] is False
    assert client.patch(path + "/jumiao", json={"auto_receive": True}).is_success
    response = client.patch(path + "/second-shop", json={"auto_receive": True})
    assert response.status_code == 422
    assert "1688" in response.text
    assert client.get(path + "/second-shop").json()["auto_receive"] is False
    response = client.post(
        path,
        json={
            "shop_id": "noauth",
            "shop_name": "新店",
            "auto_receive": True,
            "feishu_app_id": "app",
            "feishu_app_secret": "sensitive",
            "feishu_base_token": "base",
            "feishu_table_id": "table",
        },
    )
    assert response.status_code == 422
    assert "1688" in response.text and "sensitive" not in response.text
    assert client.get(path + "/noauth").status_code == 404
