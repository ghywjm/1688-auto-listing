"""为本地 SQLite 和应用专属 PostgreSQL Schema 提供统一的仓储连接。"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.string import TextLoader
from psycopg_pool import ConnectionPool


@dataclass(frozen=True)
class Postgres:
    """固定隔离到 listing_agent Schema 的 PostgreSQL 连接配置。"""

    dsn: str = field(repr=False)

    @property
    def connection_dsn(self) -> str:
        """返回只覆盖当前连接 search_path 的 libpq DSN。"""
        from psycopg.conninfo import make_conninfo

        return make_conninfo(self.dsn, options="-c search_path=listing_agent -c timezone=UTC")

    def connect(self) -> psycopg.Connection[tuple[Any, ...]]:
        """创建默认 tuple-row 的原生 psycopg 连接。"""
        return psycopg.connect(self.connection_dsn)

    @cached_property
    def pool(self) -> ConnectionPool:
        """由服务启动和关闭，脚本和迁移仍可使用独立连接。"""
        return ConnectionPool(
            self.connection_dsn, kwargs={"row_factory": dict_row},
            min_size=2, max_size=8, open=False,
        )


class Connection:
    """限定占位符转换范围的轻量 repository 连接适配器。"""

    def __init__(self, connection: sqlite3.Connection | psycopg.Connection, pool=None) -> None:
        """接管单次仓储操作的底层连接。"""
        self.raw = connection
        self.pool = pool

    def execute(self, statement: str, parameters: Any = ()) -> Any:
        """把仓储使用的问号参数和事务起始语句转为当前驱动的形式。"""
        if isinstance(self.raw, sqlite3.Connection):
            return self.raw.execute(statement, parameters)
        if statement == "BEGIN IMMEDIATE":
            statement = "BEGIN"
        else:
            statement = statement.replace("?", "%s")
        return self.raw.execute(statement, parameters)

    def commit(self) -> None:
        """提交显式事务。"""
        self.raw.commit()

    def rollback(self) -> None:
        """撤销当前事务。"""
        self.raw.rollback()

    def close(self) -> None:
        """只读仓储也会开启事务，归还前回滚未提交的操作。"""
        if self.pool is None:
            self.raw.close()
            return
        try:
            if not self.raw.closed:
                self.raw.rollback()
        finally:
            self.pool.putconn(self.raw)

    def __enter__(self) -> Connection:
        """支持仓储使用上下文管理事务。"""
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        """正常结束提交，异常结束回滚，两种情况都释放连接。"""
        try:
            if exc_type is None:
                self.raw.commit()
            else:
                self.raw.rollback()
        finally:
            self.close()


Database = Path | str | Postgres


def connect_repository(database: Database) -> Connection:
    """仓储统一按列名读取，原生连接保留驱动的默认行类型。"""
    if isinstance(database, Postgres):
        pool = None if database.pool.closed else database.pool
        connection = pool.getconn() if pool else psycopg.connect(database.connection_dsn, row_factory=dict_row)
        # 与 SQLite 共用仓储的 JSON 解码入口，原生连接仍返回 PostgreSQL 的结构化数据。
        connection.adapters.register_loader("jsonb", TextLoader)
        return Connection(connection, pool)
    path = Path(database)
    connection = sqlite3.connect(path, timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return Connection(connection)


def is_integrity_error(error: BaseException) -> bool:
    """统一识别两种底层驱动报告的约束冲突。"""
    return isinstance(error, sqlite3.IntegrityError | psycopg.IntegrityError)


def is_unique_violation(error: BaseException) -> bool:
    """区分主键/唯一冲突与店铺引用等其他约束错误。"""
    if isinstance(error, sqlite3.IntegrityError):
        return "unique" in str(error).lower() or "primary key" in str(error).lower()
    return isinstance(error, psycopg.errors.UniqueViolation)


def is_postgres(database: Database) -> bool:
    """识别已经由配置入口选定的 PostgreSQL 后端。"""
    return isinstance(database, Postgres)
