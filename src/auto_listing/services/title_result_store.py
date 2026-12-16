"""标题结果存储服务。

持久化 TitleCapabilityResult 到 Artifact Store。
"""

from __future__ import annotations

from datetime import datetime

from auto_listing.application.ports import ArtifactRepository
from auto_listing.domain.title_capability import TitleCapabilityResult


class TitleResultStore:
    """标题结果存储服务。

    负责将 TitleCapabilityResult 持久化为 Artifact。
    """

    def __init__(self, artifact_store: ArtifactRepository):
        """初始化存储服务。

        Args:
            artifact_store: Artifact 存储实例
        """
        self.artifact_store = artifact_store

    def save_result(
        self,
        task_id: str,
        result: TitleCapabilityResult,
        version: str = "v1",
    ) -> str:
        """保存标题生成结果。

        Args:
            task_id: 任务 ID
            result: 标题生成结果
            version: 版本号（默认 v1）

        Returns:
            artifact_ref: Artifact 引用路径
        """
        # 构造 artifact 名称
        artifact_name = f"title_result.{version}.json"

        # 序列化结果
        result_data = {
            "execution_status": result.execution_status.value,
            "business_status": result.business_status.value,
            "publishable": result.publishable,
            "valid_count": result.valid_count,
            "selected_title": result.selected_title,
            "best_available_title": result.best_available_title,
            "all_candidates": result.all_candidates,
            "selling_points": result.selling_points,
            "review_candidates": [
                item.model_dump(mode="json") for item in result.review_candidates
            ],
            "iterations": result.iterations,
            "failure_reason": result.failure_reason,
            "evidence_artifact": result.evidence_artifact,
            "created_at": result.created_at.isoformat(),
            "timestamp": datetime.utcnow().isoformat(),
        }

        # 保存到 Artifact Store
        artifact_path = self.artifact_store.write_json(
            job_id=task_id,
            relative_path=artifact_name,
            value=result_data,
        )

        return str(artifact_path)

    def load_result(
        self,
        task_id: str,
        version: str = "v1",
    ) -> TitleCapabilityResult | None:
        """加载标题生成结果。

        Args:
            task_id: 任务 ID
            version: 版本号

        Returns:
            TitleCapabilityResult 或 None（如果不存在）
        """
        artifact_name = f"title_result.{version}.json"

        # 检查文件是否存在
        if not self.artifact_store.exists(task_id, artifact_name):
            return None

        # 从 Artifact Store 加载
        result_data = self.artifact_store.read_json(
            job_id=task_id,
            relative_path=artifact_name,
        )
        if not isinstance(result_data, dict):
            raise ValueError("标题结果产物必须是 JSON 对象")

        # 重建 TitleCapabilityResult
        from auto_listing.domain.title_capability import (
            BusinessStatus,
            ExecutionStatus,
        )

        result = TitleCapabilityResult(
            execution_status=ExecutionStatus(result_data["execution_status"]),
            business_status=BusinessStatus(result_data["business_status"]),
            publishable=result_data["publishable"],
            valid_count=result_data["valid_count"],
            selected_title=result_data.get("selected_title"),
            best_available_title=result_data.get("best_available_title"),
            all_candidates=result_data.get("all_candidates", []),
            selling_points=result_data.get("selling_points", []),
            review_candidates=result_data.get("review_candidates", []),
            iterations=result_data["iterations"],
            failure_reason=result_data.get("failure_reason"),
            evidence_artifact=result_data.get("evidence_artifact"),
        )

        return result

    def list_versions(self, task_id: str) -> list[str]:
        """列出任务的所有标题结果版本。

        Args:
            task_id: 任务 ID

        Returns:
            版本列表（如 ["v1", "v2"]）
        """
        # 获取任务目录
        task_dir = self.artifact_store.root / task_id
        if not task_dir.exists():
            return []

        # 筛选标题结果文件
        versions = []
        for file_path in task_dir.glob("title_result.*.json"):
            # 提取版本号：title_result.v1.json → v1
            version = file_path.stem.replace("title_result.", "")
            versions.append(version)

        return sorted(versions)

    def get_latest_version(self, task_id: str) -> str | None:
        """获取最新版本号。

        Args:
            task_id: 任务 ID

        Returns:
            最新版本号或 None
        """
        versions = self.list_versions(task_id)
        if not versions:
            return None

        # 假设版本格式为 v1, v2, v3...
        # 按数字排序取最大
        try:
            version_nums = [int(v.replace("v", "")) for v in versions if v.startswith("v")]
            if version_nums:
                return f"v{max(version_nums)}"
        except ValueError:
            pass

        # 降级方案：按字符串排序
        return versions[-1]
