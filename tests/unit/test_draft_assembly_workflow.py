"""验证 V2 三路结果屏障、运营快照和上传前 Schema 预检。"""

from __future__ import annotations

import json
from decimal import Decimal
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
from auto_listing.services.operations_workbook_service import OperationsProfileResolver
from auto_listing.services.payload_service import _build_pricing_values, _resolve_sale_values
from auto_listing.web.operations_config_routes import OperationsConfig, _workbook_bytes
from tests.unit.test_attribute_result_v2_assembler import (
    _images,
    _profile,
    _result,
)
from auto_listing.domain.ai_workflows import TitleResult
from auto_listing.domain.attribute_capability import AttributeCapabilityResult
from auto_listing.domain.title_capability import (
    BusinessStatus,
    ExecutionStatus,
    TitleCapabilityResult,
)


VALID_TITLE = "贝雷帽女秋冬毛呢百搭显脸小复古文艺气质英伦风圆脸大头围画家帽"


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


class IncompleteAttributeReader(FakeAttributeReader):
    """返回缺少一个必填普通属性的结果。"""

    def load_result(self, job_id: str):
        """执行 load_result 对应的处理逻辑。"""
        result = _result()
        missing_name = next(
            name for name, prop in result.cat_prop.items() if prop.required
        )
        return result.model_copy(
            update={"cat_prop": {**result.cat_prop, missing_name: None}}
        )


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
        return TitleResult(raw_text=VALID_TITLE, candidates=[VALID_TITLE])

    def load_image_groups(self, job_id: str):
        """返回固定三类图片。"""
        return _images()


class FakeSchemaGateway:
    """记录完整 Schema 和增量 Schema 调用。"""

    def __init__(self) -> None:
        """初始化空调用记录。"""
        self.calls: list[str] = []
        self.sub_schema_calls: list[dict[str, object]] = []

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
        """记录数量报价两阶段预检调用并返回空增量。"""
        self.calls.append("get_sub_schema")
        self.sub_schema_calls.append(data_body)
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
    attribute_reader: FakeAttributeReader | None = None,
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
        schema,
        tmp_path / "operations.xlsx",
        operations_resolver=resolver,
    )
    from functools import partial
    ai = ai_reader or FakeAiReader()
    attr = attribute_reader or FakeAttributeReader()
    title = TitleCapabilityResult(execution_status="COMPLETED", business_status="SUCCESS", publishable=True, selected_title=VALID_TITLE, all_candidates=[VALID_TITLE], valid_count=1) if ai.title_complete else None
    attribute = AttributeCapabilityResult(execution_status="COMPLETED", business_status="SUCCESS", publishable=True, output=attr.load_result("TASK-1"), final_schema_stable=True)
    workflow.assemble = partial(workflow.assemble, title_capability=title, attribute_capability=attribute, image_groups=_images() if ai.images_complete else None)
    return workflow, repository, artifacts, schema, resolver


@pytest.mark.parametrize("minimum,cost,expected", [
    (1, "2.10", [(1, "2.9000"), (500, "2.4700"), (2000, "2.4000")]),
    (2, "2.30", [(2, "3.0700"), (500, "2.7100"), (5000, "2.6300")]),
])
def test_automatic_prices_flow_from_skus_to_locked_profile_and_payload(tmp_path, minimum, cost, expected):
    """只有物流映射时，两种自动报价均进入预检、任务快照及最终发布参数。"""
    workflow, _, artifacts, schema, _ = _workflow(tmp_path)
    workflow.operations_resolver = OperationsProfileResolver()
    schema.get_freight_templates = lambda *args: [{"id": 10, "name": "快递模板"}]
    config = OperationsConfig(
        minimum_order=minimum,
        logistics_profiles=[{"style_code": "按动橡皮擦", "freight_template_name": "快递模板"}],
        pricing_rules=[],
    )
    workflow.operations_workbook.write_bytes(_workbook_bytes(config))
    result = _result()
    for sku in result.sku_table:
        sku.cost_price = Decimal(cost)
    attribute = AttributeCapabilityResult(
        execution_status="COMPLETED", business_status="SUCCESS", publishable=True,
        output=result, final_schema_stable=True,
    )
    draft = workflow.assemble("TASK-1", attribute_capability=attribute)
    prices = [{"pricerange_beginAmount": n, "pricerange_price": p} for n, p in expected]
    assert schema.sub_schema_calls[-1]["data"]["priceRange"] == prices
    assert _build_pricing_values(draft, _resolve_sale_values(draft))["priceRange"] == prices
    assert all(sku.price is None for sku in draft.skus)
    assert artifacts.read_json("TASK-1", OPERATIONS_PROFILE_PATH)["pricing"]["rule_id"] == f"AUTO-COST-{minimum}"
    config.minimum_order = 3 - minimum
    workflow.operations_workbook.write_bytes(_workbook_bytes(config))
    assert workflow.assemble("TASK-1").pricing == draft.pricing


def test_assemble_advances_state_and_saves_snapshots(tmp_path: Path) -> None:
    """三路齐全时应预检 Schema、保存快照并进入草稿就绪。"""
    workflow, repository, artifacts, schema, resolver = _workflow(tmp_path)

    draft = workflow.assemble("TASK-1")

    assert draft.selected_title == VALID_TITLE
    assert repository.load("TASK-1").state is TaskState.DRAFT_READY
    assert artifacts.exists("TASK-1", OPERATIONS_PROFILE_PATH)
    assert artifacts.exists("TASK-1", SCHEMA_BASE_RAW_PATH)
    assert artifacts.exists("TASK-1", SCHEMA_PREFLIGHT_NORMALIZED_PATH)
    assert schema.calls == [
        "get_schema",
        "get_freight_templates",
        "get_sub_schema",
        "get_sub_schema",
        "get_sub_schema",
        "get_sub_schema",
    ]
    # 数量报价流水线下：初次预检用价格阶梯；第二阶段以规格报价形态初始化
    # SKU 字段；第三阶段再切回数量报价形态收敛规则。
    first_phase, second_phase, third_phase, cascade_phase = schema.sub_schema_calls
    assert "priceRange" in first_phase["data"]
    assert "skuTable" not in first_phase["data"]
    assert "skuTable" in second_phase["data"]
    assert "priceRange" not in second_phase["data"]
    assert "priceRange" in third_phase["data"]
    assert "skuTable" not in third_phase["data"]
    assert "priceRange" in cascade_phase["data"]
    assert "skuTable" not in cascade_phase["data"]
    assert resolver.calls == 1


def test_publish_rejected_task_can_reassemble_after_payload_fix(tmp_path: Path) -> None:
    """1688 明确拒绝后应允许复用三路结果重建草稿和发布参数。"""
    workflow, repository, _, _, _ = _workflow(tmp_path)
    original = workflow.assemble("TASK-1")
    task = repository.load("TASK-1")
    for target in (
        TaskState.ASSET_PREPARING,
        TaskState.READY_FOR_PUBLISH,
        TaskState.PUBLISHING,
        TaskState.PUBLISH_REJECTED,
    ):
        task = repository.save(
            task.model_copy(update={"state": target}),
            expected_revision=task.revision,
        )

    recovered = workflow.assemble("TASK-1")

    assert recovered.model_dump(exclude={"revision", "created_at", "updated_at"}) == (
        original.model_dump(exclude={"revision", "created_at", "updated_at"})
    )
    assert repository.load("TASK-1").state is TaskState.DRAFT_READY


def test_assemble_accepts_canonical_capability_results_without_legacy_readers(
    tmp_path: Path,
) -> None:
    """正式汇合应直接消费主 Agent 的 typed capability 结果。"""
    repository = SQLiteTaskRepository(tmp_path / ".state/tasks.sqlite3")
    repository.create("TASK-1")
    schema = FakeSchemaGateway()
    resolver = FakeOperationsResolver()
    workflow = DraftAssemblyWorkflow(
        repository,
        DraftStore(tmp_path),
        ArtifactStore(tmp_path),
        schema,
        tmp_path / "operations.xlsx",
        operations_resolver=resolver,
    )
    attribute_output = _result()
    selected_attributes = {
        key: value.value
        for key, value in attribute_output.cat_prop.items()
        if value.value is not None
    }
    title = TitleCapabilityResult(
        execution_status=ExecutionStatus.COMPLETED,
        business_status=BusinessStatus.SUCCESS,
        publishable=True,
        selected_title="1688 canonical 标题",
        all_candidates=["1688 canonical 标题", "备用标题"],
        valid_count=2,
    )
    attribute = AttributeCapabilityResult(
        execution_status=ExecutionStatus.COMPLETED,
        business_status=BusinessStatus.SUCCESS,
        publishable=True,
        output=attribute_output,
        selected_attributes=selected_attributes,
        all_candidates=[selected_attributes],
        valid_count=1,
        final_schema_stable=True,
    )

    draft = workflow.assemble(
        "TASK-1",
        title_capability=title,
        attribute_capability=attribute,
        image_groups=_images(),
    )

    assert draft.selected_title == "1688 canonical 标题"
    assert repository.load("TASK-1").state is TaskState.DRAFT_READY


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


def test_incomplete_attribute_result_is_saved_as_editable_partial_draft(
    tmp_path: Path,
) -> None:
    """属性不完整时也应保存已生成内容，供运营在详情页补全。"""
    workflow, repository, _, _, _ = _workflow(
        tmp_path,
        attribute_reader=IncompleteAttributeReader(),
    )

    with pytest.raises(DraftValidationError, match="必填普通属性"):
        workflow.assemble("TASK-1")

    draft = DraftStore(tmp_path).load("TASK-1")
    missing_name = next(name for name, item in draft.attributes.items() if item.value is None)
    assert draft.confirmed is False
    assert draft.selected_title == VALID_TITLE
    assert draft.attributes[missing_name].text is None
    assert repository.load("TASK-1").state is TaskState.RESULTS_READY


def test_manual_partial_draft_values_are_used_on_resume(tmp_path: Path) -> None:
    """运营补全部分草稿后，重新组装应使用修改后的值并进入就绪。"""
    workflow, repository, _, _, _ = _workflow(
        tmp_path,
        attribute_reader=IncompleteAttributeReader(),
    )

    with pytest.raises(DraftValidationError):
        workflow.assemble("TASK-1")
    store = DraftStore(tmp_path)
    partial = store.load("TASK-1")
    missing_name = next(name for name, item in partial.attributes.items() if item.value is None)
    updated = partial.model_copy(
        update={
            "selected_title": "人工标题",
            "attributes": {
                **partial.attributes,
                missing_name: partial.attributes[missing_name].model_copy(
                    update={"text": "人工补全", "value": None}
                ),
            },
        }
    )
    store.save(updated, expected_revision=partial.revision)

    draft = workflow.assemble("TASK-1")

    assert draft.selected_title == "人工标题"
    assert draft.attributes[missing_name].text == "人工补全"
    assert repository.load("TASK-1").state is TaskState.DRAFT_READY


def test_completed_assembly_is_idempotent_and_keeps_locked_profile(tmp_path: Path) -> None:
    """草稿就绪后重复调用不得重新查询 Schema 或运营表。"""
    workflow, _, _, schema, resolver = _workflow(tmp_path)
    first = workflow.assemble("TASK-1")
    calls_after_first = list(schema.calls)

    second = workflow.assemble("TASK-1")

    assert second == first
    # 重复调用不得再调用 Schema 网关或运营解析器
    assert schema.calls == calls_after_first
    assert resolver.calls == 1


def test_completed_assembly_rejects_changed_profile_request(tmp_path: Path) -> None:
    """运营 profile 锁定后不得通过恢复请求更换。"""
    workflow, _, _, _, _ = _workflow(tmp_path)
    workflow.assemble("TASK-1")

    with pytest.raises(DraftValidationError, match="已锁定"):
        workflow.assemble("TASK-1", operations_profile_id="OTHER")


def test_load_videos_config_reads_from_input_snapshot(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """input_snapshot.v1.json 中的 main_video / intro_video 槽位应映射到本地路径。"""
    monkeypatch.chdir(tmp_path)
    job_id = "TASK-1"
    input_ref = "bxx"
    title_dir = Path("output") / job_id / "title"
    title_dir.mkdir(parents=True)
    (title_dir / "input_manifest.json").write_text(
        '{"input_ref": "' + input_ref + '"}',
        encoding="utf-8",
    )

    snapshot_dir = Path("inputs") / input_ref
    snapshot_dir.mkdir(parents=True)
    snapshot = {
        "version": 1,
        "task_id": input_ref,
        "album_name": None,
        "workflow_parameters": {},
        "files": [
            {
                "slot": "main_video",
                "relative_path": "videos/main.mp4",
                "original_name": "main.mp4",
                "media_type": "video/mp4",
                "size_bytes": 12,
                "sha256": "a" * 64,
            },
            {
                "slot": "intro_video",
                "relative_path": "videos/intro.mp4",
                "original_name": "intro.mp4",
                "media_type": "video/mp4",
                "size_bytes": 34,
                "sha256": "b" * 64,
            },
            {
                "slot": "main",
                "relative_path": "main/0000.jpg",
                "original_name": "main.jpg",
                "media_type": "image/jpeg",
                "size_bytes": 56,
                "sha256": "c" * 64,
            },
        ],
        "snapshot_sha256": "d" * 64,
    }
    (snapshot_dir / "input_snapshot.v1.json").write_text(
        json.dumps(snapshot, ensure_ascii=False),
        encoding="utf-8",
    )

    workflow, _, _, _, _ = _workflow(tmp_path)
    videos = workflow._load_videos_config(job_id)

    assert videos is not None
    assert videos.main_video_local_path == "videos/main.mp4"
    assert videos.intro_video_local_path == "videos/intro.mp4"
    assert videos.main_video_url is None
    assert videos.intro_video_url is None


def test_load_videos_config_reads_current_task_snapshot_without_title_manifest(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """代码化标题链路没有旧 manifest 时，仍应从当前任务快照读取视频。"""
    monkeypatch.chdir(tmp_path)
    job_id = "TASK-CODED"
    snapshot_dir = Path("inputs") / job_id
    snapshot_dir.mkdir(parents=True)
    (snapshot_dir / "input_snapshot.v2.json").write_text(
        json.dumps(
            {
                "version": 2,
                "task_id": job_id,
                "files": [
                    {
                        "slot": "main_video",
                        "relative_path": "videos/main.mp4",
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    workflow, _, _, _, _ = _workflow(tmp_path)
    videos = workflow._load_videos_config(job_id)

    assert videos is not None
    assert videos.main_video_local_path == "videos/main.mp4"
    assert videos.intro_video_local_path is None


def test_load_videos_config_falls_back_to_workflow_json(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """旧 workflow.json videos 段仍可作为兜底，保留向后兼容。"""
    monkeypatch.chdir(tmp_path)
    job_id = "TASK-1"
    input_ref = "legacy"
    title_dir = Path("output") / job_id / "title"
    title_dir.mkdir(parents=True)
    (title_dir / "input_manifest.json").write_text(
        '{"input_ref": "' + input_ref + '"}',
        encoding="utf-8",
    )

    inputs_dir = Path("inputs") / input_ref
    inputs_dir.mkdir(parents=True)
    (inputs_dir / "workflow.json").write_text(
        json.dumps(
            {
                "videos": {
                    "main_video_path": "videos/main.mp4",
                    "intro_video_url": "https://example.com/intro.mp4",
                }
            }
        ),
        encoding="utf-8",
    )

    workflow, _, _, _, _ = _workflow(tmp_path)
    videos = workflow._load_videos_config(job_id)

    assert videos is not None
    assert videos.main_video_local_path == "videos/main.mp4"
    assert videos.intro_video_local_path is None
    assert videos.intro_video_url == "https://example.com/intro.mp4"
