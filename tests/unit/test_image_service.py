"""验证 Coze 图片工作流正式输入和三类图片结果解析。"""

import json

import pytest

from auto_listing.domain.ai_workflows import ImageWorkflowInput
from auto_listing.domain.errors import WorkflowOutputError
from auto_listing.services.image_service import (
    build_coze_parameters,
    parse_image_groups,
)


def _image_input() -> ImageWorkflowInput:
    """创建覆盖正式 Coze 开始节点字段的图片输入。"""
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
    """验证 Coze 正式工作流字段名大小写和输入值保持不变。"""
    parameters = build_coze_parameters(_image_input())

    assert parameters == {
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


def test_parse_image_groups_splits_three_contiguous_groups() -> None:
    """验证字符串计数数组按主图、详情图、SKU 图顺序连续切分。"""
    urls = [f"https://example.com/{index}.jpg" for index in range(1, 7)]
    output = {"image_urls": urls, "image_urls_id": ["2", "3", "1"]}

    result = parse_image_groups(output)

    assert result.image_urls_id == ["2", "3", "1"]
    assert result.main_images == urls[:2]
    assert result.detail_images == urls[2:5]
    assert result.sku_images == urls[5:]


def test_parse_image_groups_accepts_double_encoded_coze_json() -> None:
    """验证 Coze 历史记录中可能出现的双层 JSON 字符串可以解析。"""
    value = {"image_urls": ["https://example.com/1.jpg"], "image_urls_id": ["1", "0", "0"]}
    result = parse_image_groups(json.dumps(json.dumps(value)))

    assert result.main_images == ["https://example.com/1.jpg"]


@pytest.mark.parametrize(
    ("counts", "message"),
    [
        (["1", "0"], "必须包含三个"),
        ([1, "0", "0"], "必须是字符串"),
        (["1", "-1", "1"], "非负整数"),
        (["1", "1", "0"], "总和"),
    ],
)
def test_parse_image_groups_rejects_invalid_counts(
    counts: list[object],
    message: str,
) -> None:
    """验证图片计数结构错误时停止流程而不是猜测图片用途。"""
    output = {
        "image_urls": ["https://example.com/1.jpg"],
        "image_urls_id": counts,
    }

    with pytest.raises(WorkflowOutputError, match=message):
        parse_image_groups(output)


def test_parse_image_groups_rejects_non_http_url() -> None:
    """验证非 HTTP 图片地址不能进入后续 1688 图片上传阶段。"""
    output = {"image_urls": ["C:/local.jpg"], "image_urls_id": ["1", "0", "0"]}

    with pytest.raises(WorkflowOutputError, match="HTTP"):
        parse_image_groups(output)
