"""PostgreSQL 后端选择与仓储行为测试。

这些测试通过 SQLite 测试库承载适配层，验证仓储将连接路由到注入的数据库后端；
它们不连接本地 BI 库，也不执行 PostgreSQL DDL。真实 PostgreSQL 语法另由隔离环境验证。
"""

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from auto_listing.domain.agent_session import AgentSession
from auto_listing.domain.image_generation import (
    ImageGenerationInput,
    ImageGenerationRecord,
    ImageVariant,
)
from auto_listing.domain.video import UploadedVideoReference
from auto_listing.storage.database import Connection, Postgres
from auto_listing.storage.image_generation_repository import ImageGenerationRepository
from auto_listing.storage.sqlite_agent_session_repository import SQLiteAgentSessionRepository
from auto_listing.storage.upload_store import UploadStore


def _route_postgres_to_sqlite(monkeypatch, module, db_path: Path) -> None:
    """用既有 SQLite schema 模拟 Postgres 连接路由，不触碰外部数据库。"""

    def connect(database):
        """断言已传入统一数据源并返回临时测试连接。"""
        assert isinstance(database, Postgres)
        connection = sqlite3.connect(db_path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return Connection(connection)

    monkeypatch.setattr(module, "connect_repository", connect)


def test_agent_session_repository_uses_injected_postgres_backend(
    tmp_path: Path, monkeypatch
) -> None:
    """Session 仓储可复用已初始化的数据库，并保持保存/读取能力。"""
    path = tmp_path / "sessions.sqlite3"
    SQLiteAgentSessionRepository(path)

    import auto_listing.storage.sqlite_agent_session_repository as module

    _route_postgres_to_sqlite(monkeypatch, module, path)
    repository = SQLiteAgentSessionRepository(Postgres("dbname=isolated-test"))

    repository.save(AgentSession(session_id="PG-SESSION-1"))

    assert repository.load("PG-SESSION-1").session_id == "PG-SESSION-1"


def test_image_generation_repository_uses_injected_postgres_backend(
    tmp_path: Path, monkeypatch
) -> None:
    """生图记录和命令缓存可路由至选择的数据库后端。"""
    path = tmp_path / "sessions.sqlite3"
    ImageGenerationRepository(path)

    import auto_listing.storage.image_generation_repository as module

    _route_postgres_to_sqlite(monkeypatch, module, path)
    repository = ImageGenerationRepository(Postgres("dbname=isolated-test"))
    record = ImageGenerationRecord(
        task_id="TASK-1",
        session_id="SESSION-1",
        generation_revision=1,
        client_request_id="REQUEST-1",
        input=ImageGenerationInput(
            product_name="测试商品",
            product_asset_ids=["asset-1"],
            front_asset_id="asset-1",
            variants=[
                ImageVariant(
                    client_variant_id="variant-1",
                    color_name="默认",
                    reference_asset_id="asset-1",
                    is_main=True,
                )
            ],
        ),
        materials={},
        selected=True,
    )

    repository.add(record)
    saved = repository.get("TASK-1")

    assert saved is not None
    assert saved.task_id == "TASK-1"
    assert saved.generation_revision == 1


def test_upload_store_uses_database_backend_for_video_cache(
    tmp_path: Path, monkeypatch
) -> None:
    """文件产物仍落在本地目录，视频引用缓存使用指定数据库。"""
    root = tmp_path / "artifacts"
    UploadStore(root)  # 创建仅用于测试承载的 SQLite 缓存表。

    import auto_listing.storage.upload_store as module

    cache_path = root / ".state" / "video_upload_cache.sqlite3"
    _route_postgres_to_sqlite(monkeypatch, module, cache_path)
    store = UploadStore(root, database=Postgres("dbname=isolated-test"))
    reference = UploadedVideoReference(
        source_sha256="a" * 64,
        video_id=123,
        source_task_id="TASK-1",
        video_name="商品视频",
        updated_at=datetime.now(UTC),
    )

    store.save_video_reference("shop-1", reference)

    assert store.load_video_reference("shop-1", "a" * 64) == reference
