"""构造百炼标题参数，并从 Responses API 结果中提取标题候选。"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence

from auto_listing.domain.ai_workflows import TitleResult, TitleWorkflowInput
from auto_listing.domain.errors import WorkflowOutputError

_ORDINAL_PREFIX_RE = re.compile(r"^\s*\d+\s*[.、)]\s*")
_MAIN_TITLE_HEADERS = frozenset(("主推标题：", "主推标题:"))
_CANDIDATE_TITLE_HEADERS = frozenset(("候选标题：", "候选标题:"))


def build_bailian_biz_params(value: TitleWorkflowInput) -> dict[str, object]:
    """按百炼开始节点契约生成完整 biz_params。"""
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
    """按 Responses API 顺序合并全部 output_text。"""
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
    """兼容 JSON 和纯文本输出，稳定提取并去重标题候选。"""
    parsed_candidates = _extract_json_candidates(raw_text)
    if parsed_candidates is not None:
        candidates: Sequence[object] = parsed_candidates
    else:
        structured = _extract_structured_candidates(raw_text)
        candidates = structured if structured else list(raw_text.splitlines())

    normalized: list[str] = []
    seen: set[str] = set()
    for candidate in candidates:
        cleaned = _ORDINAL_PREFIX_RE.sub("", str(candidate)).strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            normalized.append(cleaned)
    if not normalized:
        raise WorkflowOutputError("百炼标题结果中没有可用候选")
    return TitleResult(raw_text=raw_text, candidates=normalized)


def _extract_structured_candidates(raw_text: str) -> list[str] | None:
    """从百炼标题报告中提取主推标题和候选标题行。"""
    lines = raw_text.splitlines()
    main_title: str | None = None
    extras: list[str] = []
    seen: set[str] = set()

    i = 0
    while i < len(lines):
        line = lines[i].strip()
        if line in _MAIN_TITLE_HEADERS:
            i += 1
            while i < len(lines) and not lines[i].strip():
                i += 1
            if i < len(lines):
                title = lines[i].strip()
                if title and title not in seen:
                    seen.add(title)
                    main_title = title
        elif line in _CANDIDATE_TITLE_HEADERS:
            i += 1
            while i < len(lines):
                cline = lines[i].strip()
                if not cline:
                    i += 1
                    continue
                if cline.endswith(("：", ":")) or cline.startswith("【"):
                    break
                cleaned = _ORDINAL_PREFIX_RE.sub("", cline).strip()
                if cleaned and cleaned not in seen:
                    seen.add(cleaned)
                    extras.append(cleaned)
                i += 1
            continue
        i += 1

    if main_title is None and not extras:
        return None
    return ([main_title] if main_title else []) + extras


def _extract_json_candidates(raw_text: str) -> list[object] | None:
    """尝试从 JSON 数组或常见标题字段中读取候选。"""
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
