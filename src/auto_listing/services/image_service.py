"""构造 Coze 图片参数，并按字符串计数或逐图类别标签切分三类图片。"""

from __future__ import annotations

import json
from urllib.parse import urlparse

from auto_listing.domain.ai_workflows import ImageGroups, ImageWorkflowInput
from auto_listing.domain.errors import WorkflowOutputError

# 每张图片的类别标签前缀；标签形如“详情图6”“主图1”“SKU图2”，前缀互不重叠，匹配顺序无影响。
_LABEL_PREFIXES: tuple[tuple[str, str], ...] = (
    ("详情图", "detail"),
    ("主图", "main"),
    ("SKU图", "sku"),
)


def build_coze_parameters(value: ImageWorkflowInput) -> dict[str, object]:
    """按 Coze 正式开始节点字段名输出尚未上传文件的参数字典。"""
    return value.model_dump(by_alias=True, mode="json")


def parse_image_groups(output: object) -> ImageGroups:
    """解析正式 Coze 输出包装，兼容三元素计数与逐图类别标签两种 image_urls_id 格式。"""
    value = _decode_json_layers(output)
    if not isinstance(value, dict):
        raise WorkflowOutputError("Coze 图片输出必须是 JSON 对象")
    urls = value.get("image_urls")
    counts = value.get("image_urls_id")
    if not isinstance(urls, list) or not all(isinstance(item, str) for item in urls):
        raise WorkflowOutputError("image_urls 必须是字符串数组")
    if not isinstance(counts, list):
        raise WorkflowOutputError(
            "image_urls_id 必须包含三个字符串计数，或与 image_urls 一一对应的类别标签"
        )
    if not all(isinstance(item, str) for item in counts):
        raise WorkflowOutputError("image_urls_id 的每个元素必须是字符串")
    for url in urls:
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise WorkflowOutputError("image_urls 中存在无效 HTTP(S) URL")

    if _is_label_format(counts):
        main_images, detail_images, sku_images = _split_by_labels(urls, counts)
    else:
        if len(counts) != 3:
            raise WorkflowOutputError(
                "image_urls_id 必须包含三个字符串计数，或与 image_urls 一一对应的类别标签"
            )
        if not all(item.isdigit() for item in counts):
            raise WorkflowOutputError("image_urls_id 的每项必须是非负整数字符串")
        main_images, detail_images, sku_images = _split_by_counts(urls, counts)

    if not main_images:
        raise WorkflowOutputError("image_urls_id 中缺少主图，主图至少需要 1 张")

    return ImageGroups(
        image_urls=urls,
        image_urls_id=counts,
        main_images=main_images,
        detail_images=detail_images,
        sku_images=sku_images,
    )


def _is_label_format(counts: list[str]) -> bool:
    """判断计数数组是否为逐图类别标签：只要出现一个已知中文前缀即可判定。"""
    return any(item.startswith(prefix) for item in counts for prefix, _ in _LABEL_PREFIXES)


def _split_by_counts(
    urls: list[str], counts: list[str]
) -> tuple[list[str], list[str], list[str]]:
    """按旧格式三元素字符串计数（顺序为详情图、主图、SKU 图），从连续 image_urls 中切分三类图片。"""
    detail_count, main_count, sku_count = (int(item) for item in counts)
    if detail_count + main_count + sku_count != len(urls):
        raise WorkflowOutputError("image_urls_id 总和必须等于 image_urls 数量")
    main_start = detail_count
    sku_start = main_start + main_count
    return urls[main_start:sku_start], urls[:main_start], urls[sku_start:]


def _split_by_labels(
    urls: list[str], labels: list[str]
) -> tuple[list[str], list[str], list[str]]:
    """按新格式与 image_urls 一一对应的类别标签，把每张图片归入对应分组。"""
    if len(labels) != len(urls):
        raise WorkflowOutputError(
            "image_urls_id 必须包含三个字符串计数，或与 image_urls 一一对应的类别标签"
        )
    groups: dict[str, list[str]] = {"main": [], "detail": [], "sku": []}
    for url, label in zip(urls, labels):
        category = next(
            (key for prefix, key in _LABEL_PREFIXES if label.startswith(prefix)), None
        )
        if category is None:
            raise WorkflowOutputError(f"image_urls_id 存在无法识别的图片类别标签：{label}")
        groups[category].append(url)
    return groups["main"], groups["detail"], groups["sku"]


def _decode_json_layers(output: object) -> object:
    """解码 Coze JSON 字符串及其正式历史记录中的 Output 包装字段。"""
    value = output
    for _ in range(4):
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except json.JSONDecodeError as exc:
                raise WorkflowOutputError(f"Coze 图片输出不是有效 JSON：{exc}") from exc
            continue
        # 正式 Coze 历史记录把结束节点结果放入外层 Output 字段，字段本身仍是 JSON 字符串。
        if isinstance(value, dict) and "image_urls" not in value and "Output" in value:
            value = value["Output"]
            continue
        break
    return value
