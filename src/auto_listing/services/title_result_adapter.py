"""TitleCapabilityResult 适配器。

将 TitleCapabilityResult 适配到现有 DraftAssembly 所需的格式。
"""

from __future__ import annotations

from auto_listing.application.ports import ArtifactRepository
from auto_listing.services.title_result_store import TitleResultStore


class TitleResultAdapter:
    """标题结果适配器。

    将新的 TitleCapabilityResult 适配到现有 DraftAssembly 期望的格式。

    旧格式（百炼）：
    {
        "candidates": ["标题1", "标题2", ...],
        "selected": "标题1",
        ...
    }

    新格式（TitleCapabilityResult）：
    {
        "publishable": bool,
        "selected_title": str,
        "valid_candidates": [ValidTitleCandidate, ...],
        ...
    }
    """

    def __init__(
        self,
        title_result_store: TitleResultStore | None = None,
        *,
        artifact_store: ArtifactRepository | None = None,
    ):
        """初始化适配器。

        Args:
            title_result_store: 标题结果存储
        """
        if title_result_store is None:
            if artifact_store is None:
                raise ValueError("必须提供 title_result_store 或 artifact_store")
            title_result_store = TitleResultStore(artifact_store)
        self.store = title_result_store

    def load_title_result_for_draft(
        self, task_id: str
    ) -> dict[str, object] | None:
        """加载标题结果并适配到 DraftAssembly 格式。

        Args:
            task_id: 任务 ID

        Returns:
            适配后的标题结果（兼容旧格式）
        """
        # 加载 TitleCapabilityResult
        result = self.store.load_result(task_id=task_id, version="v1")

        if not result:
            return None

        # 适配到旧格式
        adapted: dict[str, object] = {
            # 核心字段：候选列表
            "candidates": (
                [result.selected_title]
                if result.publishable and result.selected_title
                else []
            ),
            # 选中的标题
            "selected": result.selected_title,
            # 最佳可用标题（即使不 publishable 也可以显示）
            "best_available": result.best_available_title,
            # 是否可发布
            "publishable": result.publishable,
            # 执行状态
            "execution_status": result.execution_status.value,
            # 业务状态
            "business_status": result.business_status.value,
            # 有效候选数
            "valid_count": result.valid_count,
            # 迭代次数
            "iterations": result.iterations,
            # 停止原因
            "stop_reason": result.failure_reason,
        }

        return adapted

    def has_title_result(self, task_id: str) -> bool:
        """检查任务是否有标题结果。

        Args:
            task_id: 任务 ID

        Returns:
            是否存在结果
        """
        versions = self.store.list_versions(task_id)
        return len(versions) > 0

    def get_selected_title(self, task_id: str) -> str | None:
        """获取选中的标题。

        Args:
            task_id: 任务 ID

        Returns:
            选中的标题或 None
        """
        result = self.store.load_result(task_id=task_id, version="v1")

        if not result:
            return None

        # 优先返回 selected_title
        if result.selected_title:
            return result.selected_title

        # 降级：返回 best_available_title（如果存在）
        if result.best_available_title:
            return result.best_available_title

        # 最后降级：返回第一个可用候选
        if result.all_candidates:
            return result.all_candidates[0]

        return None

    def is_publishable(self, task_id: str) -> bool:
        """检查标题是否可发布（通过 Gate）。

        Args:
            task_id: 任务 ID

        Returns:
            是否可发布
        """
        result = self.store.load_result(task_id=task_id, version="v1")

        if not result:
            return False

        return result.publishable

    def get_gate_reason(self, task_id: str) -> str | None:
        """获取不可发布的原因。

        Args:
            task_id: 任务 ID

        Returns:
            不可发布原因或 None（如果可发布）
        """
        result = self.store.load_result(task_id=task_id, version="v1")

        if not result:
            return "标题结果不存在"

        if result.publishable:
            return None

        # 根据 business_status 返回原因
        from auto_listing.domain.title_capability import BusinessStatus

        if result.business_status == BusinessStatus.PARTIAL_SUCCESS:
            return result.failure_reason or f"仅生成 {result.valid_count} 个合格标题"
        if result.business_status == BusinessStatus.FAILED:
            return result.failure_reason or "标题生成失败"

        return "未知原因"
