"""标题硬规则验证器。

实现 1688 平台的标题硬性规则检查，包括字符单位、空白和商品名校验。
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class TitleValidationResult(BaseModel):
    """标题验证结果。"""

    is_valid: bool
    title: str
    char_units: int
    violation_reason: str | None = None
    failure_codes: list[str] = Field(default_factory=list)
    failure_reasons: list[str] = Field(default_factory=list)


def calculate_char_units(text: str) -> int:
    """计算字符单位。

    1688 平台规则：
    - 中文字符：2 个单位
    - 英文字母、数字、标点：1 个单位
    """
    units = 0
    for char in text:
        # 判断是否为中文字符（使用 Unicode 范围）
        # 中文字符主要在 0x4E00-0x9FFF 范围
        if 0x4E00 <= ord(char) <= 0x9FFF:
            units += 2
        else:
            units += 1
    return units


def validate_title_hard_rules(
    title: str,
    required_product_name: str | None = None,
) -> TitleValidationResult:
    """验证标题硬规则。

    1688 平台硬性规则：
    1. 标题不能为空
    2. 字符单位必须正好为 60
    3. 不能包含任何空白字符
    4. 指定商品名时必须完整包含商品名
    5. 不能包含错误提示文本
    """
    raw_title = title
    title = raw_title.strip()

    # 规则 1: 不能为空
    if not title:
        return TitleValidationResult(
            is_valid=False,
            title=title,
            char_units=0,
            violation_reason="标题为空",
            failure_codes=["TITLE_EMPTY"],
            failure_reasons=["标题为空"],
        )

    char_units = calculate_char_units(raw_title)
    failure_codes: list[str] = []
    failure_reasons: list[str] = []

    if char_units != 60:
        failure_codes.append("CHAR_UNITS_NOT_60")
        failure_reasons.append(f"字符单位必须正好为 60（当前：{char_units}）")

    if any(char.isspace() for char in raw_title):
        failure_codes.append("WHITESPACE_NOT_ALLOWED")
        failure_reasons.append("标题不得包含空格、换行或其他空白字符")

    product_name = (required_product_name or "").strip()
    if product_name and product_name not in title:
        failure_codes.append("PRODUCT_NAME_MISSING")
        failure_reasons.append(f"标题必须包含完整商品名：{product_name}")

    # 规则 3: 不能包含错误提示文本
    ERROR_PATTERNS = [
        "暂无合格标题",
        "无合格标题",
        "标题生成失败",
        "未能生成",
        "生成失败",
    ]
    for pattern in ERROR_PATTERNS:
        if pattern in title:
            failure_codes.append("ERROR_TEXT_PRESENT")
            failure_reasons.append(f"包含错误提示文本：{pattern}")

    # 规则 4: 不能包含明显违禁词（简化版，实际应该有完整违禁词库）
    FORBIDDEN_WORDS = [
        "假货",
        "盗版",
        "高仿",
        "A货",
        "原单",
    ]
    for word in FORBIDDEN_WORDS:
        if word in title:
            failure_codes.append("FORBIDDEN_WORD_PRESENT")
            failure_reasons.append(f"包含违禁词：{word}")

    for pattern in ("xxx", "待定", "TODO", "placeholder", "示例"):
        if pattern.lower() in title.lower():
            failure_codes.append("PLACEHOLDER_PRESENT")
            failure_reasons.append(f"包含占位符：{pattern}")

    return TitleValidationResult(
        is_valid=not failure_codes,
        title=title,
        char_units=char_units,
        violation_reason="；".join(failure_reasons) if failure_reasons else None,
        failure_codes=failure_codes,
        failure_reasons=failure_reasons,
    )


def batch_validate_titles(titles: list[str]) -> list[TitleValidationResult]:
    """批量验证标题。"""
    return [validate_title_hard_rules(title) for title in titles]
