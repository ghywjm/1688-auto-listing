"""测试 TitleCapabilityResult 模型和质量检查逻辑。"""


from auto_listing.domain.title_capability import (
    BusinessStatus,
    ExecutionStatus,
    TitleCapabilityResult,
    check_title_quality,
    evaluate_title_result,
)


def test_check_title_quality_valid():
    """测试合格的标题。"""
    result = check_title_quality("手套" + "保" * 28)
    assert result.is_valid is True
    assert result.reason is None


def test_check_title_quality_error_pattern():
    """测试包含错误提示的标题。"""
    result = check_title_quality("暂无合格标题")
    assert result.is_valid is False
    assert "错误提示" in result.reason


def test_check_title_quality_too_short():
    """测试过短的标题。"""
    result = check_title_quality("手套")
    assert result.is_valid is False
    assert "正好为 60" in result.reason


def test_check_title_quality_too_long():
    """测试过长的标题。"""
    long_title = "A" * 130
    result = check_title_quality(long_title)
    assert result.is_valid is False
    assert "正好为 60" in result.reason


def test_check_title_quality_placeholder():
    """测试包含占位符的标题。"""
    result = check_title_quality("xxx1" + "保" * 28)
    assert result.is_valid is False
    assert "占位符" in result.reason


def test_evaluate_title_result_success():
    """测试成功生成合格标题。"""
    candidates = [
        "手套" + "保" * 28,
        "手套" + "暖" * 28,
        "手套" + "防" * 28,
    ]

    result = evaluate_title_result(
        candidates=candidates,
        execution_completed=True,
        iterations=2,
    )

    assert result.execution_status == ExecutionStatus.COMPLETED
    assert result.business_status == BusinessStatus.SUCCESS
    assert result.publishable is True
    assert result.selected_title == "手套" + "保" * 28
    assert result.valid_count == 3


def test_evaluate_title_result_all_invalid():
    """测试所有候选都不合格（T-001 漏洞场景）。"""
    candidates = [
        "暂无合格标题",
        "标题生成失败",
        "xxx",
    ]

    result = evaluate_title_result(
        candidates=candidates,
        execution_completed=True,
        iterations=4,
    )

    assert result.execution_status == ExecutionStatus.COMPLETED
    assert result.business_status == BusinessStatus.FAILED
    assert result.publishable is False
    assert result.selected_title is None
    assert result.best_available_title == "暂无合格标题"  # 给用户看，但不能发布
    assert result.valid_count == 0
    assert "质量检查" in result.failure_reason


def test_evaluate_title_result_partial_success():
    """测试部分成功（有合格标题但合格率低）。"""
    candidates = [
        "手套" + "保" * 28,
        "暂无合格标题",
        "xxx",
        "标题生成失败",
    ]

    result = evaluate_title_result(
        candidates=candidates,
        execution_completed=True,
        iterations=3,
    )

    assert result.execution_status == ExecutionStatus.COMPLETED
    assert result.business_status == BusinessStatus.PARTIAL_SUCCESS
    assert result.publishable is True  # 有合格标题，可以发布
    assert result.selected_title == "手套" + "保" * 28
    assert result.valid_count == 1


def test_evaluate_title_result_execution_failed():
    """测试执行失败。"""
    result = evaluate_title_result(
        candidates=[],
        execution_completed=False,
        execution_error="百炼工作流超时",
        iterations=1,
    )

    assert result.execution_status == ExecutionStatus.FAILED
    assert result.business_status == BusinessStatus.FAILED
    assert result.publishable is False
    assert result.selected_title is None
    assert "超时" in result.failure_reason


def test_title_capability_result_repr():
    """测试 TitleCapabilityResult 的字符串表示。"""
    result = TitleCapabilityResult(
        execution_status=ExecutionStatus.COMPLETED,
        business_status=BusinessStatus.SUCCESS,
        publishable=True,
        selected_title="测试标题",
        all_candidates=["测试标题", "另一个标题"],
        valid_count=2,
        iterations=1,
    )

    repr_str = repr(result)
    assert "execution=COMPLETED" in repr_str
    assert "business=SUCCESS" in repr_str
    assert "publishable=True" in repr_str
    assert "valid_count=2/2" in repr_str


def test_execution_vs_business_status_independence():
    """测试执行状态和业务状态的独立性。

    执行完成不等于业务成功。
    """
    # 执行完成，业务失败
    result = evaluate_title_result(
        candidates=["暂无合格标题"],
        execution_completed=True,
    )

    assert result.execution_status == ExecutionStatus.COMPLETED
    assert result.business_status == BusinessStatus.FAILED
    assert result.execution_status != result.business_status


def test_publishable_gate():
    """测试 publishable 门禁的正确性。

    只有 publishable=True 时才能有 selected_title。
    """
    # 不可发布的情况
    result_unpublishable = evaluate_title_result(
        candidates=["暂无合格标题"],
        execution_completed=True,
    )

    assert result_unpublishable.publishable is False
    assert result_unpublishable.selected_title is None
    assert result_unpublishable.best_available_title is not None  # 但有 best_available

    # 可发布的情况
    result_publishable = evaluate_title_result(
        candidates=["手套" + "保" * 28],
        execution_completed=True,
    )

    assert result_publishable.publishable is True
    assert result_publishable.selected_title is not None
    assert result_publishable.selected_title == result_publishable.best_available_title
