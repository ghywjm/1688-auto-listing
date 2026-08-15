"""验证百炼 Responses 输出只接受单一严格 JSON 对象。"""

from __future__ import annotations

from pathlib import Path

import pytest

import auto_listing.services.attribute_workflow_output_service as output_service
from auto_listing.domain.errors import WorkflowOutputError
from auto_listing.services.attribute_workflow_output_service import (
    parse_attribute_response,
)

FIXTURE = Path(__file__).parents[1] / "fixtures/attribute_workflow_output_v2.json"


def _response(texts: list[str]) -> dict[str, object]:
    """构造按顺序包含多个 output_text 片段的完成响应。"""
    return {
        "output": [
            {
                "type": "message",
                "content": [{"type": "output_text", "text": text} for text in texts],
            }
        ]
    }


def test_extracts_single_json_document_from_output_text() -> None:
    """解析器应拼接文本片段并验证真实 V2 结果。"""
    text = FIXTURE.read_text(encoding="utf-8")

    result = parse_attribute_response(_response([text[:100], text[100:]]))

    assert result.category_id == 1033061
    assert result.sku_table[0].sku_code == "ADXPC-001"


def test_extracts_successful_business_envelope() -> None:
    """成功信封中的 result 必须继续按正式 V2 契约验证。"""
    result_payload = FIXTURE.read_text(encoding="utf-8")
    envelope = (
        '{"success":true,"retryable":false,"result":'
        f"{result_payload},\"message\":\"ok\"}}"
    )

    outcome_parser = getattr(output_service, "parse_attribute_outcome", None)
    assert callable(outcome_parser)
    result = outcome_parser(_response([envelope]))

    assert result.__class__.__name__ != "AttributeWorkflowBusinessFailure"
    assert result.category_id == 1033061


def test_preserves_non_retryable_business_failure() -> None:
    """业务失败信封必须保留错误码和显式不可重试事实。"""
    outcome_parser = getattr(output_service, "parse_attribute_outcome", None)
    assert callable(outcome_parser)
    failure = outcome_parser(
        _response(
            [
                '{"success":false,"retryable":false,"result":{},'
                '"error_code":"DATA_CLEAN_FAILED",'
                '"message":"同行采集结果中没有找到 products 数组"}'
            ]
        )
    )

    assert failure.__class__.__name__ == "AttributeWorkflowBusinessFailure"
    assert failure.retryable is False
    assert failure.error_code == "DATA_CLEAN_FAILED"
    assert "products" in failure.message


@pytest.mark.parametrize(
    "raw_response",
    [
        {"output": []},
        _response(["```json\n{}\n```"]),
        _response(["说明：", "{}"]),
        _response(["{}{}"]),
        {"output": [{"type": "message", "content": [{"type": "image", "url": "x"}]}]},
    ],
)
def test_rejects_noncanonical_responses(raw_response: dict[str, object]) -> None:
    """空输出、围栏、解释文字和多个对象不能被静默猜测。"""
    with pytest.raises(WorkflowOutputError):
        parse_attribute_response(raw_response)
