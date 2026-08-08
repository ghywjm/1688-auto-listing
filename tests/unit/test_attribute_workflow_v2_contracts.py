"""验证属性工作流 V2 的真实输出和核心业务不变量。"""

from __future__ import annotations

import copy
import json
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from auto_listing.domain.attribute_workflows import (
    AttributeWorkflowOutputV2,
    AttributeWorkflowTaskInputV2,
)

FIXTURE = Path(__file__).parents[1] / "fixtures/attribute_workflow_output_v2.json"


def _raw_output() -> dict[str, object]:
    """读取用户提供的完整脱敏属性结果。"""
    value = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert isinstance(value, dict)
    return value


def test_real_attribute_output_normalizes_workflow_fingerprint_and_measurements() -> None:
    """真实输出应保留工作流指纹并明确规范件重尺单位。"""
    result = AttributeWorkflowOutputV2.model_validate(_raw_output())

    assert result.category_id == 1033061
    assert result.workflow_schema_fingerprint == "DYN-525FC05A"
    assert result.pricing_values.quotation_type.value == 2
    assert result.sku_table[0].weight_g == Decimal("27")
    assert result.sku_table[0].length_cm == Decimal("10.7")


def test_attribute_task_input_is_versioned_and_rejects_unknown_fields() -> None:
    """提交给百炼的内部输入必须版本化且不能混入未声明字段。"""
    value = AttributeWorkflowTaskInputV2(
        job_id="TASK-1",
        product_code="ADXPC",
        product_name="按动橡皮擦",
        input_ref="TEST-001-images",
        facts={"platform": "1688"},
    )

    assert value.contract_version == "2.0"
    with pytest.raises(ValidationError, match="extra_forbidden"):
        AttributeWorkflowTaskInputV2.model_validate(
            {**value.model_dump(mode="json"), "api_key": "secret"}
        )


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (
            lambda raw: raw["sku_table"][1].__setitem__(
                "sku_code", raw["sku_table"][0]["sku_code"]
            ),
            "sku_code",
        ),
        (
            lambda raw: raw["sku_table"][0].__setitem__("weight", -1),
            "greater_than_equal",
        ),
        (
            lambda raw: raw.__setitem__("unexpected", True),
            "extra_forbidden",
        ),
    ],
)
def test_attribute_output_rejects_unsafe_or_ambiguous_values(
    mutate: object,
    message: str,
) -> None:
    """重复 SKU、非正件重尺和未知根字段必须在进入草稿前被拒绝。"""
    raw = copy.deepcopy(_raw_output())
    mutate(raw)  # type: ignore[operator]

    with pytest.raises(ValidationError, match=message):
        AttributeWorkflowOutputV2.model_validate(raw)
