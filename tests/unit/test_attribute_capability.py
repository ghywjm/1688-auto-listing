"""测试 Attribute Capability 模型和质量检查逻辑。"""


from auto_listing.domain.attribute_capability import (
    AttributeCapabilityResult,
    BusinessStatus,
    ExecutionStatus,
    check_attribute_quality,
    evaluate_attribute_result,
)


def test_check_attribute_quality_valid():
    """测试合格的属性。"""
    attributes = {
        "categoryId": "1234",
        "品牌": "测试品牌",
        "材质": "纯棉",
        "尺码": ["S", "M", "L"],
    }
    result = check_attribute_quality(attributes)
    assert result.is_valid is True
    assert result.reason is None


def test_check_attribute_quality_missing_required():
    """测试缺少必填字段。"""
    attributes = {
        "品牌": "测试品牌",
    }
    required_keys = {"categoryId", "品牌", "材质"}
    result = check_attribute_quality(attributes, required_keys)
    assert result.is_valid is False
    assert "材质" in result.reason


def test_check_attribute_quality_empty_string():
    """测试空字符串值。"""
    attributes = {
        "categoryId": "1234",
        "品牌": "",
    }
    result = check_attribute_quality(attributes)
    assert result.is_valid is False
    assert "空字符串" in result.reason


def test_check_attribute_quality_empty_list():
    """测试空列表值。"""
    attributes = {
        "categoryId": "1234",
        "尺码": [],
    }
    result = check_attribute_quality(attributes)
    assert result.is_valid is False
    assert "空列表" in result.reason


def test_check_attribute_quality_none_value():
    """测试 None 值。"""
    attributes = {
        "categoryId": "1234",
        "品牌": None,
    }
    result = check_attribute_quality(attributes)
    assert result.is_valid is False
    assert "None" in result.reason


def test_check_attribute_quality_error_pattern():
    """测试包含错误提示的值。"""
    attributes = {
        "categoryId": "1234",
        "品牌": "暂无",
    }
    result = check_attribute_quality(attributes)
    assert result.is_valid is False
    assert "错误提示" in result.reason or "占位符" in result.reason


def test_check_attribute_quality_placeholder():
    """测试包含占位符的值。"""
    attributes = {
        "categoryId": "1234",
        "品牌": "xxx品牌",
    }
    result = check_attribute_quality(attributes)
    assert result.is_valid is False
    assert "占位符" in result.reason


def test_evaluate_attribute_result_success():
    """测试成功生成合格属性。"""
    candidates = [
        {"categoryId": "1234", "品牌": "品牌A", "材质": "纯棉"},
        {"categoryId": "1234", "品牌": "品牌B", "材质": "涤纶"},
    ]

    result = evaluate_attribute_result(
        candidates=candidates,
        execution_completed=True,
        schema_iterations=2,
        schema_stable=True,
    )

    assert result.execution_status == ExecutionStatus.COMPLETED
    assert result.business_status == BusinessStatus.SUCCESS
    assert result.publishable is True
    assert result.selected_attributes == candidates[0]
    assert result.valid_count == 2
    assert result.final_schema_stable is True


def test_evaluate_attribute_result_all_invalid():
    """测试所有候选都不合格。"""
    candidates = [
        {"categoryId": "1234", "品牌": "暂无"},
        {"categoryId": "1234", "品牌": ""},
        {"categoryId": "1234", "品牌": None},
    ]

    result = evaluate_attribute_result(
        candidates=candidates,
        execution_completed=True,
        schema_iterations=2,
    )

    assert result.execution_status == ExecutionStatus.COMPLETED
    assert result.business_status == BusinessStatus.FAILED
    assert result.publishable is False
    assert result.selected_attributes is None
    assert result.best_available_attributes == candidates[0]
    assert result.valid_count == 0
    assert "质量检查" in result.failure_reason


def test_evaluate_attribute_result_schema_not_stable():
    """测试 Schema 未收敛（部分成功）。"""
    candidates = [
        {"categoryId": "1234", "品牌": "品牌A", "材质": "纯棉"},
    ]

    result = evaluate_attribute_result(
        candidates=candidates,
        execution_completed=True,
        schema_iterations=5,
        schema_stable=False,  # 未收敛
    )

    assert result.execution_status == ExecutionStatus.COMPLETED
    assert result.business_status == BusinessStatus.PARTIAL_SUCCESS
    assert result.publishable is True
    assert result.selected_attributes is not None
    assert result.final_schema_stable is False


def test_evaluate_attribute_result_execution_failed():
    """测试执行失败。"""
    result = evaluate_attribute_result(
        candidates=[],
        execution_completed=False,
        execution_error="百炼工作流超时",
    )

    assert result.execution_status == ExecutionStatus.FAILED
    assert result.business_status == BusinessStatus.FAILED
    assert result.publishable is False
    assert result.selected_attributes is None
    assert "超时" in result.failure_reason


def test_evaluate_attribute_result_required_keys():
    """测试必填字段检查。"""
    candidates = [
        {"categoryId": "1234", "品牌": "品牌A"},  # 缺少材质
        {"categoryId": "1234", "品牌": "品牌B", "材质": "纯棉"},  # 完整
    ]

    required_keys = {"categoryId", "品牌", "材质"}

    result = evaluate_attribute_result(
        candidates=candidates,
        execution_completed=True,
        required_keys=required_keys,
    )

    # 第一个候选不合格，第二个合格
    assert result.valid_count == 1
    assert result.publishable is True
    assert result.selected_attributes == candidates[1]


def test_attribute_capability_result_repr():
    """测试 AttributeCapabilityResult 的字符串表示。"""
    result = AttributeCapabilityResult(
        execution_status=ExecutionStatus.COMPLETED,
        business_status=BusinessStatus.SUCCESS,
        publishable=True,
        selected_attributes={"categoryId": "1234"},
        all_candidates=[{"categoryId": "1234"}, {"categoryId": "5678"}],
        valid_count=2,
        schema_iterations=3,
    )

    repr_str = repr(result)
    assert "execution=COMPLETED" in repr_str
    assert "business=SUCCESS" in repr_str
    assert "publishable=True" in repr_str
    assert "valid_count=2/2" in repr_str
    assert "schema_iterations=3" in repr_str


def test_publishable_gate():
    """测试 publishable 门禁的正确性。

    只有 publishable=True 时才能有 selected_attributes。
    """
    # 不可发布的情况
    result_unpublishable = evaluate_attribute_result(
        candidates=[{"categoryId": "1234", "品牌": "暂无"}],
        execution_completed=True,
    )

    assert result_unpublishable.publishable is False
    assert result_unpublishable.selected_attributes is None
    assert result_unpublishable.best_available_attributes is not None

    # 可发布的情况
    result_publishable = evaluate_attribute_result(
        candidates=[{"categoryId": "1234", "品牌": "品牌A"}],
        execution_completed=True,
    )

    assert result_publishable.publishable is True
    assert result_publishable.selected_attributes is not None
