"""验证本地目录工作流提交契约的严格字段边界。"""

import pytest
from pydantic import ValidationError

from auto_listing.domain.directory_workflows import (
    DirectoryImageWorkflowInput,
    DirectoryTitleWorkflowInput,
    DirectoryWorkflowReference,
)


def test_directory_reference_rejects_business_fields() -> None:
    """目录请求只能包含 input_ref，业务字段必须来自参数文件。"""
    with pytest.raises(ValidationError, match="extra_forbidden"):
        DirectoryWorkflowReference(
            input_ref="TEST-001-images",
            product_info="按动橡皮擦",
        )


def test_directory_title_input_uses_workflow_defaults() -> None:
    """参数文件可省略非必填标题字段并使用界面默认值。"""
    value = DirectoryTitleWorkflowInput(
        input_ref="TEST-001-images",
        product_info="按动橡皮擦",
    )

    assert value.current_title == ""
    assert value.task_type == ""
    assert value.max_results == 10
    assert value.top_k == 10
    assert value.candidate_count == 5
    assert value.brand_name == ""


def test_directory_title_input_requires_reference_and_product_info() -> None:
    """解析后的标题快照必须包含输入引用和商品信息。"""
    with pytest.raises(ValidationError) as exc_info:
        DirectoryTitleWorkflowInput()

    missing_fields = {
        error["loc"][0] for error in exc_info.value.errors() if error["type"] == "missing"
    }
    assert missing_fields == {"input_ref", "product_info"}


def test_directory_image_input_accepts_product_name_alias() -> None:
    """图片目录请求继续接受既有 Coze 的 Product_Name 字段名。"""
    value = DirectoryImageWorkflowInput(
        input_ref="TEST-001-images",
        category="文具",
        Product_Name="按动橡皮擦",
    )

    assert value.product_name == "按动橡皮擦"
    assert value.filename == ""
    assert value.model_dump(by_alias=True)["Product_Name"] == "按动橡皮擦"


def test_directory_image_input_rejects_remote_image_fields() -> None:
    """目录接口不能混入显式图片路径，避免双重输入来源。"""
    with pytest.raises(ValidationError, match="extra_forbidden"):
        DirectoryImageWorkflowInput(
            input_ref="TEST-001-images",
            category="文具",
            Product_Name="按动橡皮擦",
            filename="REAL-AI-001",
            main_image=["/tmp/main.jpg"],
        )
