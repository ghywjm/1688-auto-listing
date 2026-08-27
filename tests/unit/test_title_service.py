"""验证百炼标题工作流输入构造和输出标准化行为。"""

import json

import pytest

from auto_listing.domain.ai_workflows import TitleResult, TitleWorkflowInput
from auto_listing.domain.errors import WorkflowOutputError
from auto_listing.services.title_service import (
    build_bailian_biz_params,
    extract_bailian_output_text,
    parse_title_candidates,
)


def _title_input() -> TitleWorkflowInput:
    """创建覆盖正式字段的标题输入。"""
    return TitleWorkflowInput(
        image_url=["https://example.com/main.jpg"],
        product_info="不锈钢保温杯",
        current_title="旧标题",
        task_type="generate",
        max_results=10,
        top_k=8,
        candidate_count=6,
        brand_name="示例品牌",
    )


def test_build_bailian_biz_params_keeps_all_formal_fields() -> None:
    """全部正式字段必须进入百炼 biz_params。"""
    payload = build_bailian_biz_params(_title_input())

    assert payload == {
        "image_url": {"url": ["https://example.com/main.jpg"]},
        "product_info": "不锈钢保温杯",
        "current_title": "旧标题",
        "task_type": "generate",
        "max_results": 10,
        "top_k": 8,
        "candidate_count": 6,
        "brand_name": "示例品牌",
    }


def test_extract_bailian_output_text_joins_all_output_text_parts() -> None:
    """多消息中的 output_text 必须按顺序合并。"""
    response = {
        "output": [
            {
                "type": "message",
                "content": [
                    {"type": "output_text", "text": "标题一\n"},
                    {"type": "reasoning", "text": "不应纳入"},
                ],
            },
            {
                "type": "message",
                "content": [{"type": "output_text", "text": "标题二"}],
            },
        ]
    }

    assert extract_bailian_output_text(response) == "标题一\n标题二"


def test_parse_title_candidates_accepts_json_and_plain_text() -> None:
    """JSON 和纯文本标题都应稳定解析并去重。"""
    raw_text = json.dumps(
        {"titles": [" 304不锈钢保温杯 ", "大容量便携保温杯"]},
        ensure_ascii=False,
    )

    assert parse_title_candidates(raw_text).candidates == [
        "304不锈钢保温杯",
        "大容量便携保温杯",
    ]
    assert parse_title_candidates("1. 标题甲\n2、标题乙\n标题甲").candidates == [
        "标题甲",
        "标题乙",
    ]


def test_parse_title_candidates_rejects_empty_output() -> None:
    """空标题结果必须阻止后续草稿生成。"""
    with pytest.raises(WorkflowOutputError, match="没有可用候选"):
        parse_title_candidates("\n")


def test_title_result_can_record_completed_workflow_without_candidates() -> None:
    """远程完成但无标题时保留空结果，交给部分草稿人工补全。"""
    result = TitleResult(raw_text="", candidates=[])

    assert result.candidates == []
