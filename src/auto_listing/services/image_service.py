"""构造 Coze 图片参数，并按字符串计数严格切分三类图片。"""

from __future__ import annotations

import json
from urllib.parse import urlparse

from auto_listing.domain.ai_workflows import ImageGroups, ImageWorkflowInput
from auto_listing.domain.errors import WorkflowOutputError


def build_coze_parameters(value: ImageWorkflowInput) -> dict[str, object]:
    """按 Coze 正式开始节点字段名输出尚未上传文件的参数字典。"""
    return value.model_dump(by_alias=True, mode="json")


def parse_image_groups(output: object) -> ImageGroups:
    """解析最多双层 JSON，并按主图、详情图、SKU 图顺序严格切分。"""
    value = _decode_json_layers(output)
    if not isinstance(value, dict):
        raise WorkflowOutputError("Coze 图片输出必须是 JSON 对象")
    urls = value.get("image_urls")
    counts = value.get("image_urls_id")
    if not isinstance(urls, list) or not all(isinstance(item, str) for item in urls):
        raise WorkflowOutputError("image_urls 必须是字符串数组")
    if not isinstance(counts, list) or len(counts) != 3:
        raise WorkflowOutputError("image_urls_id 必须包含三个字符串计数")
    if not all(isinstance(item, str) for item in counts):
        raise WorkflowOutputError("image_urls_id 的每个元素必须是字符串")
    if not all(item.isdigit() for item in counts):
        raise WorkflowOutputError("image_urls_id 的每项必须是非负整数字符串")

    integer_counts = [int(item) for item in counts]
    if sum(integer_counts) != len(urls):
        raise WorkflowOutputError("image_urls_id 总和必须等于 image_urls 数量")
    for url in urls:
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise WorkflowOutputError("image_urls 中存在无效 HTTP(S) URL")

    main_end = integer_counts[0]
    detail_end = main_end + integer_counts[1]
    return ImageGroups(
        image_urls=urls,
        image_urls_id=counts,
        main_images=urls[:main_end],
        detail_images=urls[main_end:detail_end],
        sku_images=urls[detail_end:],
    )


def _decode_json_layers(output: object) -> object:
    """最多解码两层 Coze JSON 字符串，超过后交由结构校验拒绝。"""
    value = output
    for _ in range(2):
        if not isinstance(value, str):
            break
        try:
            value = json.loads(value)
        except json.JSONDecodeError as exc:
            raise WorkflowOutputError(f"Coze 图片输出不是有效 JSON：{exc}") from exc
    return value
