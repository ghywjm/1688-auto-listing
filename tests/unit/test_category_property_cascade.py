"""验证官方3C联动条件覆盖属性补全、审核和提交。"""

from copy import deepcopy

import pytest

from auto_listing.domain.draft import (
    DraftAttribute,
    DraftCategory,
    DraftImages,
    create_product_draft,
)
from auto_listing.domain.errors import DraftValidationError
from auto_listing.domain.payload import UploadPlan
from auto_listing.services.attribute_dynamic_engine import AttributeDynamicEngine
from auto_listing.services.attribute_form_resolver import AttributeFormResolver
from auto_listing.services.attribute_result_v2_assembler import (
    _build_attributes,
    build_partial_attribute_result_v2,
    build_preflight_data_body,
)
from auto_listing.services.draft_validation_service import validate_attribute_values
from auto_listing.services.payload_service import build_publish_payload
from auto_listing.services.peer_attribute_normalizer import PeerAttributeNormalizer
from auto_listing.services.schema_service import category_property_visibility, parse_schema
from auto_listing.services.listing_review_service import ListingReviewService
from tests.unit.test_attribute_result_v2_assembler import _title
from tests.unit.test_phase3_form_and_graph import facts, schema


def _cascade_schema():
    """在真实表单结构中加入年龄、材质与3C的官方联动语法。"""
    raw = schema()
    fields = raw["data"]["catProp"]["fields"]
    material = next(prop for prop in fields["dataSource"] if prop["name"] == "p-10")
    material.update(
        name="p-287",
        propertyId=287,
        uiType="checkbox",
        dataSource=[{"value": 1, "text": "TPR"}, {"value": 2, "text": "棉"}],
    )
    fields["dataSource"].extend(
        [
            {
                "name": "p-2583",
                "propertyId": 2583,
                "label": "适用年龄",
                "uiType": "checkbox",
                "fieldType": "enum",
                "required": True,
                "dataSource": [
                    {"value": 1, "text": "14岁以上"},
                    {"value": 2, "text": "14岁"},
                    {"value": 3, "text": "13岁"},
                ],
            },
            {
                "name": "p-100020141",
                "propertyId": 100020141,
                "label": "商品3C认证码",
                "uiType": "input",
                "fieldType": "string",
                "required": True,
                "customizable": True,
            },
        ]
    )
    fields["cascadeRule"] = "2583:13岁~14岁^287:塑料~TPR=100020141"
    return raw


def _peers(age="14岁以上", *, certificate=""):
    """构造同行已提供年龄材质、可选认证码的采集结果。"""
    return (
        PeerAttributeNormalizer()
        .normalize(
            {
                "products": [
                    {
                        "attributes": {
                            "适用年龄": age,
                            "材质": "TPR",
                            "商品3C认证码": certificate,
                        }
                    }
                ]
            }
        )
        .candidates
    )


@pytest.mark.parametrize(
    "age,material,visible",
    [
        ("14岁以上", "TPR", False),
        ("14岁", "TPR", True),
        ("14岁", "棉", False),
        ("14岁以上,13岁", "TPR:50%", True),
    ],
)
def test_cascade_requires_both_age_and_material_text_match(age, material, visible):
    """年龄与材质必须同时命中，多选任一命中且材质比例不影响文本匹配。"""
    normalized = parse_schema(_cascade_schema(), category_id=3, scene="popular")
    result = category_property_visibility(normalized, {"p-2583": age, "p-287": material})
    assert result["p-100020141"] is visible
    assert next(prop for prop in normalized.item_properties if prop.name == "p-100020141").required


@pytest.mark.parametrize(
    "age,missing",
    [
        ("14岁以上", []),
        ("14岁", ["p-100020141"]),
        ("", ["p-2583"]),
    ],
)
def test_dynamic_schema_only_requires_visible_3c_and_still_requires_age(age, missing):
    """当前成人年龄可收敛，适用年龄内认证码或年龄自身缺失仍阻断。"""

    class Category:
        """返回稳定的实时子规则。"""

        def get_sub_schema(self, *args):
            """模拟没有新增字段的成功响应。"""
            return {"data": {}}

    result = AttributeDynamicEngine(Category()).resolve(
        _cascade_schema(), 3, "popular", "捏捏乐", facts(), _peers(age)
    )
    assert result["unresolved_fields"] == missing
    assert result["is_converged"] is (not missing)


def test_hidden_3c_is_removed_from_form_assembly_review_and_submission():
    """即使旧结果保留认证码，也须从动态探测、预检和最终发布参数剔除。"""
    raw = _cascade_schema()
    normalized = parse_schema(raw, category_id=3, scene="popular")
    resolver = AttributeFormResolver()
    real = facts()
    form = resolver.resolve(raw, 3, "popular", real, _peers(certificate="旧认证码"))
    assert form["cat_prop"]["p-100020141"]["value"] is None
    assert form["cat_prop"]["p-100020141"]["required"] is False
    output = resolver.assemble_output(form, raw, real, "捏捏乐")
    stale_form = deepcopy(form)
    stale_form["cat_prop"]["p-100020141"].update(value="旧认证码", text="旧认证码")
    assert "p-100020141" not in resolver.request_body(stale_form, raw, output)["data"]["catProp"]

    attributes = _build_attributes(normalized, output)
    assert "p-100020141" not in attributes
    assert validate_attribute_values(attributes, normalized) == []
    partial = build_partial_attribute_result_v2(
        output, normalized, _title(), DraftImages(), job_id="CASCADE"
    )
    assert "p-100020141" not in partial.attributes
    draft = create_product_draft(
        "CASCADE",
        DraftCategory(
            category_id=3, name="捏捏乐", scene="popular", schema_hash=normalized.schema_hash
        ),
        attributes=attributes,
    )
    draft.attributes["p-100020141"] = DraftAttribute(
        name="p-100020141",
        property_id=100020141,
        label="商品3C认证码",
        ui_type="input",
        field_type="string",
        required=True,
        value="旧认证码",
        text="旧认证码",
    )
    assert validate_attribute_values(draft.attributes, normalized) == []
    assert (
        "p-100020141" not in build_preflight_data_body(draft, schema=normalized)["data"]["catProp"]
    )
    payload = build_publish_payload(draft, normalized, UploadPlan(job_id="CASCADE"), {})
    assert "p-100020141" not in payload.data_body["formValues"]["catProp"]
    review_draft = deepcopy(draft)
    ListingReviewService._sync_fields(review_draft, normalized)
    assert "p-100020141" not in review_draft.attributes

    draft.attributes["p-2583"].value = [2]
    draft.attributes["p-2583"].text = "14岁"
    visible_payload = build_publish_payload(draft, normalized, UploadPlan(job_id="CASCADE"), {})
    assert visible_payload.data_body["formValues"]["catProp"]["p-100020141"]["value"] == "旧认证码"
    draft.attributes.pop("p-100020141")
    issues = validate_attribute_values(draft.attributes, normalized)
    assert [(issue.code, issue.field) for issue in issues] == [
        ("ATTRIBUTE_REQUIRED", "attributes.p-100020141")
    ]
    visible_form = resolver.resolve(raw, 3, "popular", real, _peers("14岁"))
    visible_output = resolver.assemble_output(visible_form, raw, real, "捏捏乐")
    with pytest.raises(DraftValidationError, match="商品3C认证码"):
        _build_attributes(normalized, visible_output)


def test_first_collection_keeps_visible_certificate_and_selected_texts(tmp_path):
    """首次接收结果须用本次年龄、材质计算联动，并保留真实认证码。"""
    from auto_listing.storage.artifact_store import ArtifactStore
    from auto_listing.storage.draft_store import DraftStore
    from auto_listing.storage.sqlite_task_repository import SQLiteTaskRepository

    raw = _cascade_schema()
    resolver = AttributeFormResolver()
    real = facts()
    form = resolver.resolve(raw, 3, "popular", real, _peers("14岁", certificate="TEST-CERT"))
    output = resolver.assemble_output(form, raw, real, "捏捏乐")
    result = {
        "output": output.model_dump(mode="json"),
        "selected_attributes": {
            name: value.value for name, value in output.cat_prop.items() if value.value is not None
        },
        "partial_artifacts": {
            "current_schema": raw,
            "selected_category": {"category_id": 3, "scene": "popular", "name": "捏捏乐"},
        },
    }
    tasks = SQLiteTaskRepository(tmp_path / "tasks.db")
    tasks.create("CASCADE")
    service = ListingReviewService(tasks, DraftStore(tmp_path), ArtifactStore(tmp_path))
    incoming = {}
    service._collect_attributes("CASCADE", service._load("CASCADE"), result, incoming)

    assert incoming["attributes"]["p-100020141"].value == "TEST-CERT"
    assert incoming["attributes"]["p-2583"].text == "14岁"
    assert incoming["attributes"]["p-287"].text == "TPR"
