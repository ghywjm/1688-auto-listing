"""验证百炼 Responses 输出只接受单一严格 JSON 对象。"""

from __future__ import annotations

from pathlib import Path

import pytest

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
