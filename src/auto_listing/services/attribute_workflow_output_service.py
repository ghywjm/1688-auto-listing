"""严格解析百炼 Responses API 中的属性工作流 JSON 文本。"""

from __future__ import annotations

from collections.abc import Mapping

from pydantic import ValidationError

from auto_listing.domain.attribute_workflows import AttributeWorkflowOutputV2
from auto_listing.domain.errors import WorkflowOutputError


def parse_attribute_response(
    raw_response: Mapping[str, object],
) -> AttributeWorkflowOutputV2:
    """拼接 output_text 并要求内容是单一 V2 JSON 对象。"""
    output = raw_response.get("output")
    if not isinstance(output, list):
        raise WorkflowOutputError("百炼属性响应缺少 output 数组")
    texts: list[str] = []
    for item in output:
        if not isinstance(item, Mapping) or item.get("type") != "message":
            continue
        content = item.get("content")
        if not isinstance(content, list):
            continue
        for part in content:
            if not isinstance(part, Mapping) or part.get("type") != "output_text":
                continue
            text = part.get("text")
            if isinstance(text, str):
                texts.append(text)
    joined = "".join(texts).strip()
    if not joined or not joined.startswith("{") or not joined.endswith("}"):
        raise WorkflowOutputError("属性工作流必须只输出一个 JSON 对象")
    try:
        return AttributeWorkflowOutputV2.model_validate_json(joined)
    except (ValueError, ValidationError) as exc:
        raise WorkflowOutputError(f"属性工作流 V2 输出非法：{exc}") from exc
