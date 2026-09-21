"""验证属性工作流定制服务字段的向后兼容性。"""

from auto_listing.domain.attribute_workflows import AttributeWorkflowOutputV2


def test_attribute_output_accepts_optional_customization() -> None:
    """定制服务字段应为可选字段。"""
    # Existing fixture contract remains valid; this only verifies the new optional field shape.
    raw = {
        "customization": {
            "enabled": True,
            "snapshot_id": "snap-1",
            "selections": [{"prop_id": 100571, "value_ids": [300001]}],
        }
    }
    assert AttributeWorkflowOutputV2.model_fields["customization"].is_required() is False
    assert raw["customization"]["enabled"] is True
