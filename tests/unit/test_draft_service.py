"""验证内部商品草稿从现有任务产物初始化且不虚构商业值。"""

from pathlib import Path

import yaml

from auto_listing.services.draft_service import build_initial_draft
from auto_listing.storage.artifact_store import ArtifactStore


def _write_required_artifacts(store: ArtifactStore, job_id: str) -> None:
    """写入初始化草稿所需的类目、Schema 和属性测试产物。"""
    store.write_json(
        job_id,
        "selected_category.json",
        {"category_id": 1001, "name": "保温杯", "scene": "popular"},
    )
    store.write_json(
        job_id,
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
    store.write_yaml(
        job_id,
        "attributes.yaml",
        """# 实时 Schema 属性空稿
schema_hash: AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA
category_id: 1001
scene: popular
cat_prop:
  p-1:
    label: 材质
    required: true
    value: null
    text: null
sale_prop:
  p-2:
    label: 颜色
    required: true
    support_img: true
    values: []
sku_table: []
""",
    )


def test_build_initial_draft_combines_available_ai_results(tmp_path: Path) -> None:
    """验证草稿组合类目、属性、标题和三类图片现有结果。"""
    store = ArtifactStore(tmp_path)
    _write_required_artifacts(store, "JOB-1")
    store.write_json(
        "JOB-1",
        "title/normalized.json",
        {"raw_text": "标题甲", "candidates": ["标题甲", "标题乙"]},
    )
    store.write_json(
        "JOB-1",
        "images/groups.json",
        {
            "image_urls": ["https://example.com/main.jpg"],
            "image_urls_id": ["1", "0", "0"],
            "main_images": ["https://example.com/main.jpg"],
            "detail_images": [],
            "sku_images": [],
        },
    )

    draft = build_initial_draft("JOB-1", store)

    assert draft.category.category_id == 1001
    assert draft.category.schema_hash == "A" * 64
    assert draft.title_candidates == ["标题甲", "标题乙"]
    assert draft.selected_title == "标题甲"
    assert draft.attributes["p-1"].value is None
    assert draft.sale_properties["p-2"].values == []
    assert draft.images.main_images == ["https://example.com/main.jpg"]
    assert draft.skus == []
    assert draft.logistics == {}
    assert draft.trade == {}
    assert draft.confirmed is False


def test_build_initial_draft_allows_ai_results_still_running(tmp_path: Path) -> None:
    """验证标题或图片尚未完成时仍可先填写属性草稿。"""
    store = ArtifactStore(tmp_path)
    _write_required_artifacts(store, "JOB-1")

    draft = build_initial_draft("JOB-1", store)

    assert draft.title_candidates == []
    assert draft.selected_title == ""
    assert draft.images.main_images == []
    assert draft.images.detail_images == []
    assert draft.images.sku_images == []


def test_build_initial_draft_converts_numeric_attribute_text_to_string(
    tmp_path: Path,
) -> None:
    """验证手工 YAML 中的数字展示文本不会阻断草稿初始化。"""
    store = ArtifactStore(tmp_path)
    _write_required_artifacts(store, "JOB-1")
    raw = store.read_yaml("JOB-1", "attributes.yaml")
    raw["cat_prop"]["p-1"].update({"value": 13220, "text": 13220})
    store.write_yaml(
        "JOB-1", "attributes.yaml", yaml.safe_dump(raw, allow_unicode=True)
    )

    draft = build_initial_draft("JOB-1", store)

    assert draft.attributes["p-1"].value == 13220
    assert draft.attributes["p-1"].text == "13220"


def test_build_initial_draft_resolves_manual_attribute_text_from_live_schema(
    tmp_path: Path,
) -> None:
    """人工只填写官方 text 时，自动反查实时 Schema 的 value。"""
    store = ArtifactStore(tmp_path)
    _write_required_artifacts(store, "JOB-1")
    raw = store.read_yaml("JOB-1", "attributes.yaml")
    raw["cat_prop"]["p-1"].pop("value")
    raw["cat_prop"]["p-1"]["text"] = "不锈钢"
    store.write_yaml(
        "JOB-1", "attributes.yaml", yaml.safe_dump(raw, allow_unicode=True)
    )

    draft = build_initial_draft("JOB-1", store)

    assert draft.attributes["p-1"].value == "steel"
    assert draft.attributes["p-1"].text == "不锈钢"


def test_build_initial_draft_prefers_live_option_for_customizable_property(
    tmp_path: Path,
) -> None:
    """可自定义属性填写已有官方 text 时仍必须使用官方 value。"""
    store = ArtifactStore(tmp_path)
    _write_required_artifacts(store, "JOB-1")
    schema = store.read_json("JOB-1", "schema.normalized.json")
    schema["item_properties"][0]["customizable"] = True
    store.write_json("JOB-1", "schema.normalized.json", schema)
    raw = store.read_yaml("JOB-1", "attributes.yaml")
    raw["cat_prop"]["p-1"] = {"text": "不锈钢"}
    store.write_yaml(
        "JOB-1", "attributes.yaml", yaml.safe_dump(raw, allow_unicode=True)
    )

    draft = build_initial_draft("JOB-1", store)

    assert draft.attributes["p-1"].value == "steel"
