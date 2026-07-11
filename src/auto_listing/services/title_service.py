"""构造百炼标题参数，并从 Responses API 结果中提取标题候选。"""

from __future__ import annotations

import json
import re

from auto_listing.domain.ai_workflows import TitleResult, TitleWorkflowInput
from auto_listing.domain.errors import WorkflowOutputError


def build_bailian_biz_params(value: TitleWorkflowInput) -> dict[str, object]:
    """按百炼开始节点契约生成完整 biz_params，包含文件 URL 包装层。"""
    return {
        "image_url": {"url": list(value.image_url)},
        "product_info": value.product_info,
        "current_title": value.current_title,
        "task_type": value.task_type,
        "max_results": value.max_results,
        "top_k": value.top_k,
        "candidate_count": value.candidate_count,
        "brand_name": value.brand_name,
    }


def extract_bailian_output_text(response: dict[str, object]) -> str:
    """按 Responses API 顺序合并全部 output_text，忽略推理等非结果段。"""
    output = response.get("output")
    if not isinstance(output, list):
        raise WorkflowOutputError("百炼完成响应的 output 必须是数组")

    parts: list[str] = []
    for message in output:
        if not isinstance(message, dict):
            continue
        content = message.get("content")
        if not isinstance(content, list):
            continue
        for item in content:
            if not isinstance(item, dict) or item.get("type") != "output_text":
                continue
            text = item.get("text")
            if isinstance(text, str):
                parts.append(text)
    combined = "".join(parts)
    if not combined.strip():
        raise WorkflowOutputError("百炼完成响应中没有 output_text")
    return combined


def parse_title_candidates(raw_text: str) -> TitleResult:
    """兼容 JSON 和纯文本输出，稳定提取标题且完整保留原始文本。"""
    candidates = _extract_json_candidates(raw_text)
    if candidates is None:
        candidates = raw_text.splitlines()

    normalized: list[str] = []
    seen: set[str] = set()
    for candidate in candidates:
        # 纯文本模式可能带有列表序号，标题本身不应保留这些展示符号。
        cleaned = re.sub(r"^\s*\d+\s*[.、)]\s*", "", str(candidate)).strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            normalized.append(cleaned)
    if not normalized:
        raise WorkflowOutputError("百炼标题结果中没有可用候选")
    return TitleResult(raw_text=raw_text, candidates=normalized)


def _extract_json_candidates(raw_text: str) -> list[object] | None:
    """尝试从 JSON 数组或常见标题字段中读取候选，非 JSON 时返回空标记。"""
    try:
        value = json.loads(raw_text)
    except json.JSONDecodeError:
        return None
    if isinstance(value, list):
        return value
    if isinstance(value, dict):
        for field in ("titles", "candidates", "results"):
            candidate_value = value.get(field)
            if isinstance(candidate_value, list):
                return candidate_value
    raise WorkflowOutputError("百炼标题 JSON 缺少 titles、candidates 或 results 数组")
