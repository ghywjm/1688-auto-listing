"""验证百炼标题工作流输入构造和输出标准化行为。"""

import json

from auto_listing.domain.ai_workflows import TitleWorkflowInput
from auto_listing.services.title_service import (
    build_bailian_biz_params,
    extract_bailian_output_text,
    parse_title_candidates,
)


def _title_input() -> TitleWorkflowInput:
    """创建覆盖正式开始节点全部八个字段的标题输入。"""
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
    """验证正式百炼开始节点的全部字段均原样进入 biz_params。"""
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
    """验证 Responses API 的多消息多段文本会按返回顺序合并。"""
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


def test_parse_title_candidates_accepts_json_array_and_keeps_raw_text() -> None:
    """验证 JSON 标题数组可标准化且原始文本不会丢失。"""
    raw_text = json.dumps(
        {"titles": [" 304不锈钢保温杯 ", "大容量便携保温杯"]},
        ensure_ascii=False,
    )

    result = parse_title_candidates(raw_text)

    assert result.raw_text == raw_text
    assert result.candidates == ["304不锈钢保温杯", "大容量便携保温杯"]


def test_parse_title_candidates_accepts_plain_lines_and_deduplicates() -> None:
    """验证纯文本逐行标题可以去序号、去空白并稳定去重。"""
    result = parse_title_candidates("1. 标题甲\n2、标题乙\n标题甲")

    assert result.candidates == ["标题甲", "标题乙"]

