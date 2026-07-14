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
    """验证字符串计数数组按详情图、主图、SKU 图顺序连续切分。"""
    urls = [f"https://example.com/{index}.jpg" for index in range(1, 7)]
    output = {"image_urls": urls, "image_urls_id": ["2", "3", "1"]}

    result = parse_image_groups(output)

    assert result.image_urls_id == ["2", "3", "1"]
    assert result.detail_images == urls[:2]
    assert result.main_images == urls[2:5]
    assert result.sku_images == urls[5:]


def test_parse_image_groups_accepts_double_encoded_coze_json() -> None:
    """验证 Coze 历史记录中可能出现的双层 JSON 字符串可以解析。"""
    value = {"image_urls": ["https://example.com/1.jpg"], "image_urls_id": ["0", "1", "0"]}
    result = parse_image_groups(json.dumps(json.dumps(value)))

    assert result.main_images == ["https://example.com/1.jpg"]


def test_parse_image_groups_accepts_formal_coze_output_wrapper() -> None:
    """验证正式 Coze 历史记录的 Output 字符串包装会继续解码为图片结果。"""
    inner = {
        "image_urls": [
            "https://example.com/detail-1.png",
            "https://example.com/main-1.png",
            "https://example.com/main-2.png",
        ],
        "image_urls_id": ["1", "2", "0"],
    }
    output = json.dumps({"node_status": "{}", "Output": json.dumps(inner)})

    result = parse_image_groups(output)

    assert result.detail_images == inner["image_urls"][:1]
    assert result.main_images == inner["image_urls"][1:]


def test_parse_image_groups_splits_by_per_image_labels() -> None:
    """验证逐图类别标签格式（与 image_urls 一一对应）按前缀分组，不要求固定三元素计数。"""
    urls = [f"https://example.com/{index}.jpg" for index in range(1, 6)]
    labels = ["详情图6", "详情图7", "主图1", "详情图11", "SKU图2"]
    output = {"image_urls": urls, "image_urls_id": labels}

    result = parse_image_groups(output)

    assert result.image_urls_id == labels
    assert result.detail_images == [urls[0], urls[1], urls[3]]
    assert result.main_images == [urls[2]]
    assert result.sku_images == [urls[4]]


def test_parse_image_groups_rejects_missing_main_label() -> None:
    """验证逐图标签里一张主图都没有时报错，而不是把主图当作可选分组。"""
    output = {
        "image_urls": ["https://example.com/1.jpg", "https://example.com/2.jpg"],
        "image_urls_id": ["详情图1", "详情图2"],
    }

    with pytest.raises(WorkflowOutputError, match="主图"):
        parse_image_groups(output)


def test_parse_image_groups_rejects_unknown_label() -> None:
    """验证逐图标签出现无法识别的类别前缀时报错，而不是猜测归属。"""
    output = {
        "image_urls": ["https://example.com/1.jpg", "https://example.com/2.jpg"],
        "image_urls_id": ["主图1", "营销图1"],
    }

    with pytest.raises(WorkflowOutputError, match="无法识别"):
        parse_image_groups(output)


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
