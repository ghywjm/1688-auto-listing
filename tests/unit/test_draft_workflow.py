"""验证内部商品草稿初始化、局部保存、SKU 更新和确认编排。"""

from pathlib import Path

import pytest

from auto_listing.domain.draft import DraftSaleValue, DraftSku
from auto_listing.domain.errors import DraftValidationError, RevisionConflictError
from auto_listing.orchestration.draft_workflow import DraftWorkflow
from auto_listing.domain.states import JobState
from auto_listing.storage.artifact_store import ArtifactStore
from auto_listing.storage.draft_store import DraftStore
from auto_listing.storage.job_store import JobStore


def _workflow(tmp_path: Path) -> DraftWorkflow:
    """创建拥有最小类目产物和空属性的草稿编排器。"""
    job_store = JobStore(tmp_path)
    job_store.create("JOB-1")
    artifacts = ArtifactStore(tmp_path)
    artifacts.write_json(
        "JOB-1",
        "selected_category.json",
        {"category_id": 1001, "name": "杯子", "scene": "popular"},
    )
    artifacts.write_json(
        "JOB-1",
        "schema.normalized.json",
        {
            "category_id": 1001,
            "scene": "popular",
            "context_path": "/popular",
            "active_component_ids": [],
            "components": [],
            "item_properties": [
                {
                    "name": "p-1",
                    "property_id": 1,
                    "label": "材质",
                    "ui_type": "select",
                    "field_type": "string",
                    "prop_type": "normal",
                    "required": True,
                    "options": [{"value": "steel", "text": "不锈钢"}],
                }
            ],
            "sale_properties": [
                {
                    "name": "p-2",
                    "property_id": 2,
                    "label": "颜色",
                    "ui_type": "select",
                    "field_type": "string",
                    "prop_type": "sale",
                    "required": True,
                    "support_img": True,
                    "options": [{"value": "silver", "text": "银色"}],
                }
            ],
            "schema_hash": "A" * 64,
        },
    )
    artifacts.write_yaml(
        "JOB-1",
        "attributes.yaml",
        """schema_hash: AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA
cat_prop:
  p-1: {label: 材质, required: true, value: null, text: null}
sale_prop:
  p-2: {label: 颜色, required: true, support_img: true, values: []}
sku_table: []
""",
    )
    return DraftWorkflow(job_store, DraftStore(tmp_path), artifacts)


def test_initialize_is_idempotent_and_keeps_manual_title(tmp_path: Path) -> None:
    """验证再次初始化读取现有草稿，不覆盖已经保存的人工标题。"""
    workflow = _workflow(tmp_path)
    initial = workflow.initialize("JOB-1")
    changed = workflow.update_title("JOB-1", initial.revision, "人工标题")

    loaded = workflow.initialize("JOB-1")

    assert loaded.revision == changed.revision
    assert loaded.selected_title == "人工标题"


def test_update_title_rejects_stale_revision(tmp_path: Path) -> None:
    """验证两个页面使用同一旧 revision 时第二次保存被拒绝。"""
    workflow = _workflow(tmp_path)
    initial = workflow.initialize("JOB-1")
    workflow.update_title("JOB-1", initial.revision, "页面一标题")

    with pytest.raises(RevisionConflictError):
        workflow.update_title("JOB-1", initial.revision, "页面二标题")


def test_update_attributes_rejects_value_outside_schema(tmp_path: Path) -> None:
    """验证属性编辑不能保存实时 Schema 选项之外的值。"""
    workflow = _workflow(tmp_path)
    initial = workflow.initialize("JOB-1")

    with pytest.raises(DraftValidationError, match="不在实时 Schema"):
        workflow.update_attributes(
            "JOB-1",
            initial.revision,
            {"p-1": {"value": "plastic", "text": "塑料"}},
        )


def test_update_sale_properties_generates_empty_business_skus(tmp_path: Path) -> None:
    """验证销售属性保存后生成 SKU，但不编造价格和库存。"""
    workflow = _workflow(tmp_path)
    initial = workflow.initialize("JOB-1")

    saved = workflow.update_sale_properties(
        "JOB-1",
        initial.revision,
        {"p-2": [DraftSaleValue(value="silver", text="银色")]},
    )

    assert len(saved.skus) == 1
    assert saved.skus[0].price is None
    assert saved.skus[0].stock is None


def test_update_skus_requires_exact_generated_combinations(tmp_path: Path) -> None:
    """验证 SKU 保存不能添加当前销售属性组合之外的行。"""
    workflow = _workflow(tmp_path)
    initial = workflow.initialize("JOB-1")

    with pytest.raises(DraftValidationError, match="组合"):
        workflow.update_skus(
            "JOB-1",
            initial.revision,
            [
                DraftSku(
                    combination_key='p-2="black"',
                    sale_values={"p-2": "black"},
                    price="20.00",
                    stock=10,
                )
            ],
        )


def test_update_terms_persists_logistics_and_trade(tmp_path: Path) -> None:
    """验证交易和物流草稿字段会保存并递增 revision。"""
    workflow = _workflow(tmp_path)
    initial = workflow.initialize("JOB-1")

    saved = workflow.update_terms(
        "JOB-1",
        initial.revision,
        logistics={"deliveryTemplateId": "TPL-1"},
        trade={"unit": "件"},
    )

    assert saved.revision == initial.revision + 1
    assert saved.logistics["deliveryTemplateId"] == "TPL-1"
    assert saved.trade["unit"] == "件"


def test_approve_reports_missing_title_attribute_and_sku_fields(tmp_path: Path) -> None:
    """验证内容确认会一次返回人工仍需补齐的关键字段。"""
    workflow = _workflow(tmp_path)
    initial = workflow.initialize("JOB-1")

    with pytest.raises(DraftValidationError) as captured:
        workflow.approve("JOB-1", initial.revision)

    codes = {issue.code for issue in captured.value.issues}
    assert {"TITLE_REQUIRED", "ATTRIBUTE_REQUIRED", "SALE_PROPERTY_REQUIRED"} <= codes


def test_approve_is_idempotent_after_draft_review(tmp_path: Path) -> None:
    """文件草稿重复保存时允许再次确认，而不重复迁移任务状态。"""
    workflow = _workflow(tmp_path)
    initial = workflow.initialize("JOB-1")
    titled = workflow.update_title("JOB-1", initial.revision, "不锈钢保温杯")
    attributes = workflow.update_attributes(
        "JOB-1", titled.revision, {"p-1": {"value": "steel", "text": "不锈钢"}}
    )
    sale = workflow.update_sale_properties(
        "JOB-1",
        attributes.revision,
        {"p-2": [DraftSaleValue(value="silver", text="银色")]},
    )
    sku = sale.skus[0].model_copy(update={"price": "19.9", "stock": 10})
    commercial = workflow.update_skus("JOB-1", sale.revision, [sku])
    record = workflow.job_store.load("JOB-1")
    workflow.job_store.save(
        record.model_copy(update={"state": JobState.WAITING_ATTRIBUTES}),
        expected_revision=record.revision,
    )

    first = workflow.approve("JOB-1", commercial.revision)
    second = workflow.approve("JOB-1", first.revision)

    assert second.confirmed is True
    assert workflow.job_store.load("JOB-1").state is JobState.DRAFT_REVIEW
