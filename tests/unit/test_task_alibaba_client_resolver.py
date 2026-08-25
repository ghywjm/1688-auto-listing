"""验证任务级 1688 客户端解析不使用全局默认店铺。"""

from pathlib import Path

import pytest

from auto_listing.domain.errors import WorkflowInputError
from auto_listing.services.task_alibaba_client_resolver import TaskAlibabaClientResolver
from auto_listing.storage.sqlite_task_repository import SQLiteTaskRepository


class _ClientFactory:
    """模拟按店铺创建 1688 客户端的工厂。"""

    def __init__(self) -> None:
        """初始化店铺请求记录。"""
        self.requested: list[str] = []

    def create_client(self, shop_id: str) -> object:
        """记录店铺并返回模拟客户端。"""
        self.requested.append(shop_id)
        return {"shop_id": shop_id}


def test_resolver_uses_shop_bound_to_each_task(tmp_path: Path) -> None:
    """并发任务必须分别使用自己绑定的店铺客户端。"""
    repository = SQLiteTaskRepository(tmp_path / "tasks.sqlite3")
    repository.create("TASK-A", shop_id="shop-a")
    repository.create("TASK-B", shop_id="shop-b")
    factory = _ClientFactory()
    resolver = TaskAlibabaClientResolver(repository, factory)

    client_a = resolver.for_task("TASK-A")
    client_b = resolver.for_task("TASK-B")

    assert client_a == {"shop_id": "shop-a"}
    assert client_b == {"shop_id": "shop-b"}
    assert factory.requested == ["shop-a", "shop-b"]


def test_resolver_rejects_legacy_task_without_shop(tmp_path: Path) -> None:
    """旧任务没有店铺时必须失败，不得回退到第一家店铺。"""
    repository = SQLiteTaskRepository(tmp_path / "tasks.sqlite3")
    repository.create("LEGACY")
    factory = _ClientFactory()

    with pytest.raises(WorkflowInputError, match="未绑定店铺"):
        TaskAlibabaClientResolver(repository, factory).for_task("LEGACY")

    assert factory.requested == []
