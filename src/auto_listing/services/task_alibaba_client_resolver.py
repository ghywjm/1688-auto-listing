"""按已持久化的任务店铺创建 1688 客户端。"""

from __future__ import annotations

from typing import Generic, Protocol, TypeVar

from auto_listing.application.ports import TaskRepository
from auto_listing.domain.errors import WorkflowInputError

ClientT = TypeVar("ClientT")
ClientT_co = TypeVar("ClientT_co", covariant=True)


class AlibabaClientFactoryProtocol(Protocol[ClientT_co]):
    """声明按店铺创建客户端的最小能力。"""

    def create_client(self, shop_id: str) -> ClientT_co:
        """返回指定店铺的有效客户端。"""
        ...


class TaskAlibabaClientResolver(Generic[ClientT]):
    """以任务中锁定的 shop_id 作为唯一店铺上下文。"""

    def __init__(
        self,
        task_repository: TaskRepository,
        client_factory: AlibabaClientFactoryProtocol[ClientT],
    ) -> None:
        """保存任务仓储和按店铺创建客户端的工厂。"""
        self.task_repository = task_repository
        self.client_factory = client_factory

    def for_task(self, task_id: str) -> ClientT:
        """创建任务所属店铺客户端，旧任务不做隐式回退。"""
        task = self.task_repository.load(task_id)
        if not task.shop_id:
            raise WorkflowInputError(
                f"任务 {task_id} 未绑定店铺，请重新创建并选择店铺"
            )
        return self.client_factory.create_client(task.shop_id)
