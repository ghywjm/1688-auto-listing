"""验证类目搜索、人工选择、Schema 和属性草稿的任务编排。"""

import json
from pathlib import Path

from auto_listing.domain.marketplace import CategoryCandidate, CategoryInfo
from auto_listing.domain.states import BranchState, JobState
from auto_listing.orchestration.category_workflow import CategoryWorkflow
from auto_listing.services.category_service import CategoryService
from auto_listing.storage.artifact_store import ArtifactStore
from auto_listing.storage.job_store import JobStore


FIXTURE_ROOT = Path(__file__).resolve().parents[1] / "fixtures"


class FakeCategoryGateway:
    """为类目任务编排测试返回固定类目和成功 Schema。"""

    def __init__(self) -> None:
        """加载一次成功 getSchema 夹具供选择阶段返回。"""
        self.raw_schema = json.loads(
            (FIXTURE_ROOT / "parsed_schema.json").read_text(encoding="utf-8")
        )

    def search_categories(self, keyword: str) -> list[CategoryCandidate]:
        """返回一个与测试关键词匹配的叶子类目。"""
        return [
            CategoryCandidate(
                category_id=125748004,
                name="烘焙用纸",
                is_leaf=True,
            )
        ]

    def get_category(self, category_id: int) -> CategoryInfo:
        """返回主流商品叶子类目的完整信息。"""
        return CategoryInfo(
            category_id=category_id,
            name="烘焙用纸",
            is_leaf=True,
            category_type=3,
        )

    def get_schema(self, category_id: int, scene: str) -> dict[str, object]:
        """返回真实成功 Schema 夹具。"""
        return self.raw_schema


def _build_workflow(tmp_path: Path) -> tuple[CategoryWorkflow, JobStore, ArtifactStore]:
    """创建共享同一输出目录的任务、产物和类目编排对象。"""
    job_store = JobStore(tmp_path)
    artifact_store = ArtifactStore(tmp_path)
    workflow = CategoryWorkflow(
        job_store,
        artifact_store,
        CategoryService(FakeCategoryGateway()),
    )
    return workflow, job_store, artifact_store


def test_search_for_job_persists_candidates_and_waiting_state(tmp_path: Path) -> None:
    """验证类目搜索会保存候选并把任务置为等待人工选择。"""
    workflow, job_store, artifact_store = _build_workflow(tmp_path)
    job_store.create("JOB-001")

    candidates = workflow.search_for_job("JOB-001", "空气炸锅纸")

    record = job_store.load("JOB-001")
    stored = artifact_store.read_json("JOB-001", "category_candidates.json")
    assert candidates[0].category_id == 125748004
    assert stored[0]["category_id"] == 125748004
    assert record.state is JobState.WAITING_CATEGORY_SELECTION
    assert record.branches["category"] is BranchState.WAITING_USER


def test_select_for_job_persists_schema_and_attribute_draft(tmp_path: Path) -> None:
    """验证人工选择后保存全部规则证据并进入等待属性填写状态。"""
    workflow, job_store, artifact_store = _build_workflow(tmp_path)
    job_store.create("JOB-001")
    workflow.search_for_job("JOB-001", "空气炸锅纸")

    normalized = workflow.select_for_job("JOB-001", 125748004)

    record = job_store.load("JOB-001")
    assert normalized.category_id == 125748004
    assert len(normalized.item_properties) == 14
    assert record.state is JobState.WAITING_ATTRIBUTES
    assert record.branches["category"] is BranchState.SUCCEEDED
    assert record.branches["schema"] is BranchState.SUCCEEDED
    assert record.branches["attributes"] is BranchState.WAITING_USER
    assert artifact_store.read_json("JOB-001", "selected_category.json")["scene"] == "popular"
    assert artifact_store.read_json("JOB-001", "schema.normalized.json")["schema_hash"]
    attributes_path = tmp_path / "JOB-001" / "attributes.yaml"
    assert attributes_path.read_text(encoding="utf-8").startswith(
        "# 本文件根据实时 1688 Schema 生成"
    )
