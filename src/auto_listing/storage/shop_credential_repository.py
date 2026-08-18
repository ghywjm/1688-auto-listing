"""SQLite存储层，管理多个1688店铺的授权凭证。"""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

from pydantic import SecretStr

from auto_listing.domain.errors import AutoListingError
from auto_listing.domain.shop_credential import ShopCredential

SHOP_CREDENTIAL_SCHEMA_VERSION = 1


class ShopCredentialNotFoundError(AutoListingError):
    """店铺凭证不存在。"""


class ShopCredentialRepository:
    """管理多店铺1688授权凭证的SQLite仓储。"""

    def __init__(self, database_path: Path) -> None:
        """初始化数据库并创建表结构。"""
        self.database_path = Path(database_path).resolve()
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _initialize(self) -> None:
        """创建shop_credentials表和索引。"""
        with closing(self._connect()) as connection:
            # 检查版本
            current_version = connection.execute("PRAGMA user_version").fetchone()[0]

            if current_version == 0:
                # 首次初始化
                connection.execute("""
                    CREATE TABLE IF NOT EXISTS shop_credentials (
                        shop_id TEXT PRIMARY KEY,
                        shop_name TEXT NOT NULL,
                        member_id TEXT NOT NULL,
                        app_key TEXT NOT NULL,
                        app_secret TEXT NOT NULL,
                        access_token TEXT NOT NULL,
                        refresh_token TEXT NOT NULL,
                        access_token_expires_at TEXT NOT NULL,
                        refresh_token_expires_at TEXT NOT NULL,
                        is_active INTEGER NOT NULL DEFAULT 1,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        last_refresh_at TEXT
                    )
                """)

                # 创建索引
                connection.execute("""
                    CREATE INDEX IF NOT EXISTS idx_shop_credentials_member_id
                    ON shop_credentials(member_id)
                """)

                connection.execute("""
                    CREATE INDEX IF NOT EXISTS idx_shop_credentials_is_active
                    ON shop_credentials(is_active)
                """)

                connection.execute(
                    f"PRAGMA user_version = {SHOP_CREDENTIAL_SCHEMA_VERSION}"
                )
                connection.commit()

    def _connect(self) -> sqlite3.Connection:
        """创建SQLite连接。"""
        connection = sqlite3.connect(
            self.database_path,
            isolation_level=None,  # autocommit模式
            timeout=10.0,
        )
        connection.row_factory = sqlite3.Row
        return connection

    def save(self, credential: ShopCredential) -> None:
        """保存或更新店铺凭证。"""
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                connection.execute("""
                    INSERT INTO shop_credentials (
                        shop_id, shop_name, member_id, app_key, app_secret,
                        access_token, refresh_token,
                        access_token_expires_at, refresh_token_expires_at,
                        is_active, created_at, updated_at, last_refresh_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(shop_id) DO UPDATE SET
                        shop_name = excluded.shop_name,
                        member_id = excluded.member_id,
                        app_key = excluded.app_key,
                        app_secret = excluded.app_secret,
                        access_token = excluded.access_token,
                        refresh_token = excluded.refresh_token,
                        access_token_expires_at = excluded.access_token_expires_at,
                        refresh_token_expires_at = excluded.refresh_token_expires_at,
                        is_active = excluded.is_active,
                        updated_at = excluded.updated_at,
                        last_refresh_at = excluded.last_refresh_at
                """, self._to_row(credential))
                connection.execute("COMMIT")
            except Exception:
                connection.execute("ROLLBACK")
                raise

    def load(self, shop_id: str) -> ShopCredential:
        """加载指定店铺的凭证。"""
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT * FROM shop_credentials WHERE shop_id = ?",
                (shop_id,)
            ).fetchone()

        if row is None:
            raise ShopCredentialNotFoundError(f"店铺凭证不存在: {shop_id}")

        return self._from_row(row)

    def load_by_member_id(self, member_id: str) -> ShopCredential:
        """根据会员ID加载凭证。"""
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT * FROM shop_credentials WHERE member_id = ? AND is_active = 1 LIMIT 1",
                (member_id,)
            ).fetchone()

        if row is None:
            raise ShopCredentialNotFoundError(f"会员ID对应的凭证不存在: {member_id}")

        return self._from_row(row)

    def list_all(self, active_only: bool = True) -> list[ShopCredential]:
        """列出所有店铺凭证。"""
        with closing(self._connect()) as connection:
            if active_only:
                rows = connection.execute(
                    "SELECT * FROM shop_credentials WHERE is_active = 1 ORDER BY shop_name"
                ).fetchall()
            else:
                rows = connection.execute(
                    "SELECT * FROM shop_credentials ORDER BY shop_name"
                ).fetchall()

        return [self._from_row(row) for row in rows]

    def exists(self, shop_id: str) -> bool:
        """检查店铺凭证是否存在。"""
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT 1 FROM shop_credentials WHERE shop_id = ?",
                (shop_id,)
            ).fetchone()
        return row is not None

    def delete(self, shop_id: str) -> None:
        """删除指定店铺的凭证。"""
        with closing(self._connect()) as connection:
            connection.execute(
                "DELETE FROM shop_credentials WHERE shop_id = ?",
                (shop_id,)
            )

    def set_active(self, shop_id: str, is_active: bool) -> None:
        """设置店铺的启用状态。"""
        with closing(self._connect()) as connection:
            result = connection.execute(
                "UPDATE shop_credentials SET is_active = ?, updated_at = ? WHERE shop_id = ?",
                (1 if is_active else 0, datetime.utcnow().isoformat(), shop_id)
            )
            if result.rowcount == 0:
                raise ShopCredentialNotFoundError(f"店铺凭证不存在: {shop_id}")

    def _to_row(self, credential: ShopCredential) -> tuple:
        """将ShopCredential转换为数据库行。"""
        return (
            credential.shop_id,
            credential.shop_name,
            credential.member_id,
            credential.app_key,
            credential.app_secret.get_secret_value(),
            credential.access_token.get_secret_value(),
            credential.refresh_token.get_secret_value(),
            credential.access_token_expires_at.isoformat(),
            credential.refresh_token_expires_at.isoformat(),
            1 if credential.is_active else 0,
            credential.created_at.isoformat(),
            credential.updated_at.isoformat(),
            credential.last_refresh_at.isoformat() if credential.last_refresh_at else None,
        )

    def _from_row(self, row: sqlite3.Row) -> ShopCredential:
        """从数据库行构造ShopCredential。"""
        return ShopCredential(
            shop_id=row["shop_id"],
            shop_name=row["shop_name"],
            member_id=row["member_id"],
            app_key=row["app_key"],
            app_secret=SecretStr(row["app_secret"]),
            access_token=SecretStr(row["access_token"]),
            refresh_token=SecretStr(row["refresh_token"]),
            access_token_expires_at=datetime.fromisoformat(row["access_token_expires_at"]),
            refresh_token_expires_at=datetime.fromisoformat(row["refresh_token_expires_at"]),
            is_active=bool(row["is_active"]),
            created_at=datetime.fromisoformat(row["created_at"]),
            updated_at=datetime.fromisoformat(row["updated_at"]),
            last_refresh_at=(
                datetime.fromisoformat(row["last_refresh_at"])
                if row["last_refresh_at"]
                else None
            ),
        )
