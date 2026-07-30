"""验证 Coze 图片工作流正式输入和三类图片结果解析。"""

import json

import pytest

from auto_listing.domain.ai_workflows import ImageWorkflowInput
from auto_listing.domain.errors import WorkflowOutputError
from auto_listing.services.image_service import build_coze_parameters, parse_image_groups


def _image_input() -> ImageWorkflowInput:
    """创建覆盖 Coze 正式字段的图片输入。"""
    return ImageWorkflowInput(
        category="保温杯",
        main_image=["input/main-1.jpg"],
        detail_image=["input/detail-1.jpg"],
        parameters="容量500ml，银色",
        comimage=["input/product-1.jpg"],
        sku_info=["input/sku-1.jpg"],
        platform="1688",
        Product_Name="不锈钢保温杯",
        filename="cup-001",
        moban="input/template.jpg",
    )


def test_build_coze_parameters_keeps_formal_field_names() -> None:
    """Coze 开始节点字段名必须保持完全兼容。"""
    assert build_coze_parameters(_image_input()) == {
        "category": "保温杯",
        "main_image": ["input/main-1.jpg"],
        "detail_image": ["input/detail-1.jpg"],
        "parameters": "容量500ml，银色",
        "comimage": ["input/product-1.jpg"],
        "sku_info": ["input/sku-1.jpg"],
        "platform": "1688",
        "Product_Name": "不锈钢保温杯",
        "filename": "cup-001",
        "moban": "input/template.jpg",
    }


def test_parse_image_groups_accepts_counts_labels_and_wrappers() -> None:
    """计数、逐图标签和 Output 包装均应正确解析。"""
    urls = [f"https://example.com/{index}.jpg" for index in range(1, 7)]
    counted = parse_image_groups({"image_urls": urls, "image_urls_id": ["2", "3", "1"]})
    assert counted.detail_images == urls[:2]
    assert counted.main_images == urls[2:5]
    assert counted.sku_images == urls[5:]

    labels = ["详情图6", "详情图7", "主图1", "详情图11", "SKU图2"]
    labelled = parse_image_groups({"image_urls": urls[:5], "image_urls_id": labels})
    assert labelled.detail_images == [urls[0], urls[1], urls[3]]
    assert labelled.main_images == [urls[2]]
    assert labelled.sku_images == [urls[4]]

    wrapped = json.dumps(
        {
            "Output": json.dumps(
                {
                    "image_urls": ["https://example.com/main.jpg"],
                    "image_urls_id": ["0", "1", "0"],
                }
            )
        }
    )
    assert parse_image_groups(wrapped).main_images == ["https://example.com/main.jpg"]


def test_parse_image_groups_extracts_explicit_sku_binding_keys() -> None:
    """SKU 图冒号后的文本应成为确定性绑定键。"""
    groups = parse_image_groups(
        {
            "image_urls": [
                "https://example.com/main.jpg",
                "https://example.com/sku.jpg",
            ],
            "image_urls_id": ["主图1", "SKU图:ADXPC-001"],
        }
    )

    assert groups.sku_image_bindings == {"ADXPC-001": "https://example.com/sku.jpg"}


def test_parse_image_groups_rejects_duplicate_sku_binding_key() -> None:
    """同一绑定键对应多张 SKU 图会产生歧义，必须阻断。"""
    with pytest.raises(WorkflowOutputError, match="重复"):
        parse_image_groups(
            {
                "image_urls": [
                    "https://example.com/main.jpg",
                    "https://example.com/sku-1.jpg",
                    "https://example.com/sku-2.jpg",
                ],
                "image_urls_id": [
                    "主图1",
                    "SKU图:ADXPC-001",
                    "SKU图:ADXPC-001",
                ],
            }
        )


@pytest.mark.parametrize(
    ("output", "message"),
    [
        (
            {
                "image_urls": ["https://example.com/1.jpg"],
                "image_urls_id": ["详情图1"],
            },
            "主图",
        ),
        (
            {
                "image_urls": [
                    "https://example.com/1.jpg",
                    "https://example.com/2.jpg",
                ],
                "image_urls_id": ["主图1", "营销图1"],
            },
            "无法识别",
        ),
        (
            {"image_urls": ["C:/local.jpg"], "image_urls_id": ["1", "0", "0"]},
            "HTTP",
        ),
    ],
)
def test_parse_image_groups_rejects_invalid_output(
    output: object,
    message: str,
) -> None:
    """无主图、未知标签和非 HTTP URL 必须被拒绝。"""
    with pytest.raises(WorkflowOutputError, match=message):
        parse_image_groups(output)
