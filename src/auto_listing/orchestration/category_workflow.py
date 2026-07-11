"""编排类目搜索、人工选择、Schema 解析和任务产物持久化。"""

from __future__ import annotations

from auto_listing.domain.errors import CategorySelectionError
from auto_listing.domain.marketplace import CategoryCandidate, NormalizedSchema
from auto_listing.domain.states import BranchState, JobState
from auto_listing.orchestration.state_machine import transition_job_state
from auto_listing.services.attribute_service import (
    build_attribute_draft,
    dump_attribute_draft,
)
from auto_listing.services.category_service import CategoryService
from auto_listing.services.schema_service import parse_schema
from auto_listing.storage.artifact_store import ArtifactStore
from auto_listing.storage.job_store import JobStore


class CategoryWorkflow:
    """把类目服务结果与任务状态、原始证据和属性草稿连接起来。"""

    def __init__(
        self,
        job_store: JobStore,
        artifact_store: ArtifactStore,
        category_service: CategoryService,
    ) -> None:
        """保存任务存储、产物存储和无状态类目服务依赖。"""
        self.job_store = job_store
        self.artifact_store = artifact_store
        self.category_service = category_service

    def search_for_job(
        self,
        job_id: str,
        keyword: str,
    ) -> list[CategoryCandidate]:
        """搜索类目、保存标准候选并把任务置为等待人工选择。"""
        record = self.job_store.load(job_id)
        candidates = self.category_service.search(keyword)
        candidate_payload = [
            candidate.model_dump(mode="json") for candidate in candidates
        ]
        self.artifact_store.write_json(
            job_id,
            "category_candidates.json",
            candidate_payload,
        )

        branches = dict(record.branches)
        branches["category"] = BranchState.WAITING_USER
        target_state = transition_job_state(
            record.state,
            JobState.WAITING_CATEGORY_SELECTION,
        )
        updated = record.model_copy(
            update={"state": target_state, "branches": branches, "last_error": None}
        )
        self.job_store.save(updated, expected_revision=record.revision)
        return candidates

    def select_for_job(
        self,
        job_id: str,
        category_id: int,
    ) -> NormalizedSchema:
        """验证人工选择并保存完整、标准化 Schema 和属性 YAML。"""
        record = self.job_store.load(job_id)
        candidates = self._load_candidates(job_id)
        selection, raw_schema = self.category_service.select(category_id, candidates)
        normalized = parse_schema(
            raw_schema,
            category_id=selection.category_id,
            scene=selection.scene,
        )
        attribute_draft = build_attribute_draft(normalized)

        # 先完整落盘所有证据，再推进任务状态，恢复时不会看到缺失的 Schema。
        self.artifact_store.write_json(
            job_id,
            "selected_category.json",
            selection.model_dump(mode="json"),
        )
        self.artifact_store.write_json(job_id, "schema.raw.json", raw_schema)
        self.artifact_store.write_json(
            job_id,
            "schema.normalized.json",
            normalized.model_dump(mode="json"),
        )
        self.artifact_store.write_yaml(
            job_id,
            "attributes.yaml",
            dump_attribute_draft(attribute_draft),
        )

        running_state = transition_job_state(
            record.state,
            JobState.WORKFLOWS_RUNNING,
        )
        waiting_state = transition_job_state(
            running_state,
            JobState.WAITING_ATTRIBUTES,
        )
        branches = dict(record.branches)
        branches.update(
            {
                "category": BranchState.SUCCEEDED,
                "schema": BranchState.SUCCEEDED,
                "attributes": BranchState.WAITING_USER,
            }
        )
        updated = record.model_copy(
            update={"state": waiting_state, "branches": branches, "last_error": None}
        )
        self.job_store.save(updated, expected_revision=record.revision)
        return normalized

    def _load_candidates(self, job_id: str) -> list[CategoryCandidate]:
        """读取并验证当前任务最近一次保存的类目候选列表。"""
        raw_candidates = self.artifact_store.read_json(
            job_id,
            "category_candidates.json",
        )
        if not isinstance(raw_candidates, list):
            raise CategorySelectionError("任务类目候选产物不是数组")
        try:
            return [
                CategoryCandidate.model_validate(candidate)
                for candidate in raw_candidates
            ]
        except (TypeError, ValueError) as exc:
            raise CategorySelectionError("任务类目候选产物结构不合法") from exc
