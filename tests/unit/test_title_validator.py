"""测试标题验证器。"""


from auto_listing.services.title_validator import (
    calculate_char_units,
    validate_title_hard_rules,
)


def test_calculate_char_units_chinese():
    """测试中文字符单位计算。"""
    # 纯中文：每个字 2 单位
    assert calculate_char_units("手套") == 4
    assert calculate_char_units("优质防滑保暖手套") == 16


def test_calculate_char_units_english():
    """测试英文字符单位计算。"""
    # 纯英文：每个字符 1 单位
    assert calculate_char_units("ABC") == 3
    assert calculate_char_units("Gloves") == 6


def test_calculate_char_units_mixed():
    """测试混合字符单位计算。"""
    # 中英混合
    assert calculate_char_units("手套 Gloves") == 4 + 1 + 6  # 11
    assert calculate_char_units("优质手套2024") == 8 + 4  # 12


def test_calculate_char_units_numbers():
    """测试数字字符单位计算。"""
    assert calculate_char_units("12345") == 5
    assert calculate_char_units("2024年") == 4 + 2  # 6


def test_validate_title_empty():
    """测试空标题。"""
    result = validate_title_hard_rules("")
    assert result.is_valid is False
    assert "空" in result.violation_reason


def test_validate_title_too_long():
    """测试标题过长。"""
    # 31 个中文字符 = 62 单位 > 60
    long_title = "优质防滑保暖手套冬季骑行手套加厚触屏手套防风防滑骑行手套保暖手套"
    result = validate_title_hard_rules(long_title)
    assert result.is_valid is False
    assert result.char_units > 60
    assert "正好为 60" in result.violation_reason


def test_validate_title_max_length():
    """测试标题刚好 60 单位。"""
    # 30 个中文字符 = 60 单位（边界值）
    title = "优质防滑保暖手套冬季骑行手套加厚触屏手套防风防滑骑行手套四季"
    result = validate_title_hard_rules(title)
    assert result.is_valid is True
    assert result.char_units == 60


def test_validate_title_error_pattern():
    """测试包含错误提示的标题。"""
    result = validate_title_hard_rules("暂无合格标题")
    assert result.is_valid is False
    assert "错误提示" in result.violation_reason


def test_validate_title_forbidden_word():
    """测试包含违禁词的标题。"""
    result = validate_title_hard_rules("优质手套 高仿品牌")
    assert result.is_valid is False
    assert "违禁词" in result.violation_reason


def test_validate_title_valid():
    """测试合格的标题。"""
    title = "手套" + "保" * 28
    result = validate_title_hard_rules(title)
    assert result.is_valid is True
    assert result.char_units == 60
    assert result.violation_reason is None


def test_validate_title_valid_mixed():
    """测试中英混合的合格标题。"""
    title = "iPhone15手机壳" + "透" * 23
    result = validate_title_hard_rules(title)
    assert result.is_valid is True
    assert result.char_units == 60


def test_validate_title_requires_exactly_60_units():
    """验证 test_validate_title_requires_exactly_60_units 对应的业务约束。"""
    result = validate_title_hard_rules("面罩针织帽" + "保" * 24)

    assert result.is_valid is False
    assert result.char_units == 58
    assert "CHAR_UNITS_NOT_60" in result.failure_codes


def test_validate_title_rejects_whitespace():
    """验证 test_validate_title_rejects_whitespace 对应的业务约束。"""
    result = validate_title_hard_rules("面罩针织帽" + "保" * 12 + " " + "暖" * 13)

    assert result.char_units == 61
    assert result.is_valid is False
    assert "WHITESPACE_NOT_ALLOWED" in result.failure_codes


def test_validate_title_requires_product_name_when_provided():
    """验证 test_validate_title_requires_product_name_when_provided 对应的业务约束。"""
    result = validate_title_hard_rules("针织帽" + "保" * 27, required_product_name="面罩针织帽")

    assert result.char_units == 60
    assert result.is_valid is False
    assert "PRODUCT_NAME_MISSING" in result.failure_codes
