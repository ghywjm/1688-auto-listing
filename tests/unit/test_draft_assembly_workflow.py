"""验证 V2 三路结果屏障、运营快照和上传前 Schema 预检。"""

from __future__ import annotations

from pathlib import Path

import pytest

from auto_listing.domain.errors import DraftValidationError
from auto_listing.domain.task import TaskState
from auto_listing.orchestration.draft_assembly_workflow import (
    OPERATIONS_PROFILE_PATH,
    SCHEMA_BASE_RAW_PATH,
    SCHEMA_PREFLIGHT_NORMALIZED_PATH,
    DraftAssemblyWorkflow,
)
from auto_listing.storage.artifact_store import ArtifactStore
from auto_listing.storage.draft_store import DraftStore
from auto_listing.storage.sqlite_task_repository import SQLiteTaskRepository
from tests.unit.test_attribute_result_v2_assembler import (
    _images,
    _profile,
    _result,
)
from auto_listing.domain.ai_workflows import TitleResult


class FakeAttributeReader:
    """模拟属性规范化结果读取器。"""

    def __init__(self, *, complete: bool = True) -> None:
        """设置属性分支完成状态。"""
        self.complete = complete

    def has_result(self, job_id: str) -> bool:
        """返回配置的属性完成状态。"""
        return self.complete

    def load_result(self, job_id: str):
        """返回真实夹具解析后的属性结果。"""
        return _result()


class FakeAiReader:
    """模拟标题和图片规范化结果读取器。"""

    title_enabled = True
    images_enabled = True

    def __init__(self, *, title_complete: bool = True, images_complete: bool = True) -> None:
        """设置标题和图片分支完成状态。"""
        self.title_complete = title_complete
        self.images_complete = images_complete

    def has_title_result(self, job_id: str) -> bool:
        """返回标题分支完成状态。"""
        return self.title_complete

    def has_image_groups(self, job_id: str) -> bool:
        """返回图片分支完成状态。"""
        return self.images_complete

    def load_title_result(self, job_id: str) -> TitleResult:
        """返回固定标题候选。"""
        return TitleResult(raw_text="标题", candidates=["1688 新标题"])

    def load_image_groups(self, job_id: str):
        """返回固定三类图片。"""
        return _images()


class FakeSchemaGateway:
    """记录完整 Schema 和增量 Schema 调用。"""

    def __init__(self) -> None:
        """初始化空调用记录。"""
        self.calls: list[str] = []

    def get_schema(self, category_id: int, scene: str) -> dict[str, object]:
        """返回与属性夹具对应的完整 Schema。"""
        self.calls.append("get_schema")
        return _raw_schema()

    def get_sub_schema(
        self,
        category_id: int,
        scene: str,
        data_body: dict[str, object],
    ) -> dict[str, object]:
        """断言数量报价互斥结构并返回空增量。"""
        self.calls.append("get_sub_schema")
        assert "priceRange" in data_body["data"]
        assert "skuTable" not in data_body["data"]
        return {"data": {}}

    def get_freight_templates(
        self,
        category_id: int,
        address_id: int | None = None,
    ) -> list[dict[str, object]]:
        """返回空运费模板列表。"""
        self.calls.append("get_freight_templates")
        return []


class FakeOperationsResolver:
    """返回固定运营 profile 并统计解析次数。"""

    def __init__(self) -> None:
        """初始化解析计数。"""
        self.calls = 0

    def resolve(self, *args: object, **kwargs: object):
        """返回固定有效运营 profile。"""
        self.calls += 1
        return _profile()


def _raw_schema() -> dict[str, object]:
    """构造可由正式解析器读取的动态 Schema。"""
    result = _result()
    cat_properties = [
        {
            "name": name,
            "propertyId": int(name.split("-")[1]),
            "label": value.label,
            "uiType": value.ui_type,
            "fieldType": "string",
            "propType": "item",
            "required": value.required,
            "customizable": value.customizable,
        }
        for name, value in result.cat_prop.items()
    ]
    sale_properties = [
        {
            "name": name,
            "propertyId": int(name.removeprefix("p-")),
            "label": value.label,
            "uiType": value.ui_type,
            "fieldType": "string",
            "propType": "sale",
            "required": value.required,
            "customizable": value.customizable,
            "maxItems": value.max_items,
            "supportImg": value.support_img,
        }
        for name, value in result.sale_prop.items()
    ]
    components = ["catProp", "saleProp", *result.component_values]
    data: dict[str, object] = {
        name: {"type": "component", "fields": {"label": name}} for name in components
    }
    data["catProp"] = {
        "type": "catProp",
        "fields": {"label": "普通属性", "dataSource": cat_properties},
    }
    data["saleProp"] = {
        "type": "saleProp",
        "fields": {"label": "销售属性", "dataSource": sale_properties},
    }
    return {
        "global": {"systemParam": {"contextPath": "/cbu"}},
        "data": data,
        "hierarchy": {"root": "root", "structure": {"root": components}},
    }


def _workflow(
    tmp_path: Path,
    *,
    ai_reader: FakeAiReader | None = None,
):
    """创建包含真实仓储和可观察假依赖的汇合工作流。"""
    repository = SQLiteTaskRepository(tmp_path / ".state/tasks.sqlite3")
    repository.create("TASK-1")
    artifacts = ArtifactStore(tmp_path)
    schema = FakeSchemaGateway()
    resolver = FakeOperationsResolver()
    workflow = DraftAssemblyWorkflow(
        repository,
        DraftStore(tmp_path),
        artifacts,
        FakeAttributeReader(),
        ai_reader or FakeAiReader(),
        schema,
        tmp_path / "operations.xlsx",
        operations_resolver=resolver,
    )
    return workflow, repository, artifacts, schema, resolver


def test_assemble_advances_state_and_saves_snapshots(tmp_path: Path) -> None:
    """三路齐全时应预检 Schema、保存快照并进入草稿就绪。"""
    workflow, repository, artifacts, schema, resolver = _workflow(tmp_path)

    draft = workflow.assemble("TASK-1")

    assert draft.selected_title == "1688 新标题"
    assert repository.load("TASK-1").state is TaskState.DRAFT_READY
    assert artifacts.exists("TASK-1", OPERATIONS_PROFILE_PATH)
    assert artifacts.exists("TASK-1", SCHEMA_BASE_RAW_PATH)
    assert artifacts.exists("TASK-1", SCHEMA_PREFLIGHT_NORMALIZED_PATH)
    assert schema.calls == ["get_schema", "get_freight_templates", "get_sub_schema"]
    assert resolver.calls == 1


def test_missing_branch_stays_workflows_running_and_records_error(tmp_path: Path) -> None:
    """缺标题时不得越过结果屏障，并应记录可定位错误。"""
    workflow, repository, _, schema, _ = _workflow(
        tmp_path,
        ai_reader=FakeAiReader(title_complete=False),
    )

    with pytest.raises(DraftValidationError, match="标题"):
        workflow.assemble("TASK-1")

    task = repository.load("TASK-1")
    assert task.state is TaskState.WORKFLOWS_RUNNING
    assert "标题" in (task.last_error or "")
    assert schema.calls == []


def test_completed_assembly_is_idempotent_and_keeps_locked_profile(tmp_path: Path) -> None:
    """草稿就绪后重复调用不得重新查询 Schema 或运营表。"""
    workflow, _, _, schema, resolver = _workflow(tmp_path)
    first = workflow.assemble("TASK-1")

    second = workflow.assemble("TASK-1")

    assert second == first
    assert schema.calls == ["get_schema", "get_freight_templates", "get_sub_schema"]
    assert resolver.calls == 1


def test_completed_assembly_rejects_changed_profile_request(tmp_path: Path) -> None:
    """运营 profile 锁定后不得通过恢复请求更换。"""
    workflow, _, _, _, _ = _workflow(tmp_path)
    workflow.assemble("TASK-1")

    with pytest.raises(DraftValidationError, match="已锁定"):
        workflow.assemble("TASK-1", operations_profile_id="OTHER")
