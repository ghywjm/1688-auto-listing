"""严格解析百炼 Responses API 中的属性工作流 JSON 文本。"""

from __future__ import annotations

import json
from collections.abc import Mapping

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from auto_listing.domain.attribute_workflows import AttributeWorkflowOutputV2
from auto_listing.domain.errors import WorkflowOutputError


class AttributeWorkflowBusinessFailure(BaseModel):
    """保存百炼工作流已明确返回的业务失败事实。"""

    model_config = ConfigDict(extra="forbid")

    retryable: bool
    error_code: str = Field(min_length=1)
    message: str = Field(min_length=1)


def parse_attribute_response(
    raw_response: Mapping[str, object],
) -> AttributeWorkflowOutputV2:
    """解析成功属性结果；业务失败则转换为稳定输出异常。"""
    outcome = parse_attribute_outcome(raw_response)
    if isinstance(outcome, AttributeWorkflowBusinessFailure):
        raise WorkflowOutputError(f"{outcome.error_code}: {outcome.message}")
    return outcome


def parse_attribute_outcome(
    raw_response: Mapping[str, object],
) -> AttributeWorkflowOutputV2 | AttributeWorkflowBusinessFailure:
    """解析直接 V2 结果或带显式成功、失败语义的业务信封。"""
    payload = _extract_payload(raw_response)
    success = payload.get("success")
    if isinstance(success, bool):
        if not success:
            try:
                return AttributeWorkflowBusinessFailure.model_validate(
                    {
                        "retryable": payload.get("retryable"),
                        "error_code": payload.get("error_code"),
                        "message": payload.get("message"),
                    }
                )
            except ValidationError as exc:
                raise WorkflowOutputError(f"属性工作流失败信封非法：{exc}") from exc
        result = payload.get("result")
        if not isinstance(result, Mapping):
            raise WorkflowOutputError("属性工作流成功信封缺少 result 对象")
        payload = dict(result)
    try:
        return AttributeWorkflowOutputV2.model_validate(payload)
    except ValidationError as exc:
        raise WorkflowOutputError(f"属性工作流 V2 输出非法：{exc}") from exc


def _extract_payload(raw_response: Mapping[str, object]) -> dict[str, object]:
    """拼接 output_text 并严格读取唯一 JSON 对象。"""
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
        payload = json.loads(joined)
    except ValueError as exc:
        raise WorkflowOutputError(f"属性工作流输出不是有效 JSON：{exc}") from exc
    if not isinstance(payload, dict):
        raise WorkflowOutputError("属性工作流必须只输出一个 JSON 对象")
    return payload
