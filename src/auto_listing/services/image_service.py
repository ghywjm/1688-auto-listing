"""构造 Coze 图片参数，并按计数或逐图类别标签切分图片。"""

from __future__ import annotations

import json
from urllib.parse import urlparse

from auto_listing.domain.ai_workflows import ImageGroups, ImageWorkflowInput
from auto_listing.domain.errors import WorkflowOutputError

_LABEL_PREFIXES: tuple[tuple[str, str], ...] = (
    ("详情图", "detail"),
    ("主图", "main"),
    ("SKU图", "sku"),
)


def build_coze_parameters(value: ImageWorkflowInput) -> dict[str, object]:
    """按 Coze 正式工作流字段名输出尚未上传文件的参数。"""
    return value.model_dump(by_alias=True, mode="json", exclude_unset=True)


def parse_image_groups(output: object) -> ImageGroups:
    """解析 Coze 输出，兼容三元素计数与逐图类别标签。"""
    value = _decode_json_layers(output)
    if not isinstance(value, dict):
        raise WorkflowOutputError("Coze 图片输出必须是 JSON 对象")
    urls = value.get("image_urls")
    labels = value.get("image_urls_id")
    if not isinstance(urls, list) or not all(isinstance(item, str) for item in urls):
        raise WorkflowOutputError("image_urls 必须是字符串数组")
    if not isinstance(labels, list):
        raise WorkflowOutputError(
            "image_urls_id 必须包含三个字符串计数，或与 image_urls 一一对应的类别标签"
        )
    if not all(isinstance(item, str) for item in labels):
        raise WorkflowOutputError("image_urls_id 的每个元素必须是字符串")
    for url in urls:
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise WorkflowOutputError("image_urls 中存在无效 HTTP(S) URL")

    skuid = value.get("skuid")
    valid_skuid = (
        skuid
        if isinstance(skuid, list) and all(isinstance(s, str) for s in skuid)
        else None
    )

    if _is_label_format(labels):
        main_images, detail_images, sku_images = _split_by_labels(urls, labels)
        sku_image_bindings = _extract_sku_bindings(urls, labels, skuid=valid_skuid)
    else:
        if len(labels) != 3:
            raise WorkflowOutputError(
                "image_urls_id 必须包含三个字符串计数，或与 image_urls 一一对应的类别标签"
            )
        if not all(item.isdigit() for item in labels):
            raise WorkflowOutputError("image_urls_id 的每项必须是非负整数字符串")
        main_images, detail_images, sku_images = _split_by_counts(urls, labels)
        sku_image_bindings = {}

    if not main_images:
        raise WorkflowOutputError("image_urls_id 中缺少主图，主图至少需要 1 张")
    return ImageGroups(
        image_urls=urls,
        image_urls_id=labels,
        main_images=main_images,
        detail_images=detail_images,
        sku_images=sku_images,
        sku_image_bindings=sku_image_bindings,
    )


def _is_label_format(labels: list[str]) -> bool:
    """判断 image_urls_id 是否采用逐图语义标签格式。"""
    return any(item.startswith(prefix) for item in labels for prefix, _ in _LABEL_PREFIXES)


def _split_by_counts(
    urls: list[str],
    counts: list[str],
) -> tuple[list[str], list[str], list[str]]:
    """按详情、主图、SKU 三段计数切分连续 URL。"""
    detail_count, main_count, sku_count = (int(item) for item in counts)
    if detail_count + main_count + sku_count != len(urls):
        raise WorkflowOutputError("image_urls_id 总和必须等于 image_urls 数量")
    main_start = detail_count
    sku_start = main_start + main_count
    return urls[main_start:sku_start], urls[:main_start], urls[sku_start:]


def _split_by_labels(
    urls: list[str],
    labels: list[str],
) -> tuple[list[str], list[str], list[str]]:
    """按每张图片的中文标签切分三类 URL。"""
    if len(labels) != len(urls):
        raise WorkflowOutputError(
            "image_urls_id 必须包含三个字符串计数，或与 image_urls 一一对应的类别标签"
        )
    groups: dict[str, list[str]] = {"main": [], "detail": [], "sku": []}
    for url, label in zip(urls, labels, strict=True):
        category = next(
            (key for prefix, key in _LABEL_PREFIXES if label.startswith(prefix)),
            None,
        )
        if category is None:
            raise WorkflowOutputError(f"image_urls_id 存在无法识别的图片类别标签：{label}")
        groups[category].append(url)
    return groups["main"], groups["detail"], groups["sku"]


def _extract_sku_bindings(
    urls: list[str],
    labels: list[str],
    *,
    skuid: list[str] | None = None,
) -> dict[str, str]:
    """从 SKU图:<key> 或 SKU图N+skuid 数组提取唯一且非空的精确绑定。"""
    bindings: dict[str, str] = {}
    for url, label in zip(urls, labels, strict=True):
        if label.startswith("SKU图:"):
            key = label.removeprefix("SKU图:").strip()
        elif label.startswith("SKU图") and skuid is not None:
            suffix = label.removeprefix("SKU图").strip()
            if not suffix.isdigit():
                continue
            idx = int(suffix) - 1
            if idx < 0 or idx >= len(skuid):
                continue
            key = skuid[idx].strip()
        else:
            continue
        if not key:
            raise WorkflowOutputError("SKU 图绑定键不能为空")
        if key in bindings:
            raise WorkflowOutputError(f"SKU 图绑定键重复：{key}")
        bindings[key] = url
    return bindings


def _decode_json_layers(output: object) -> object:
    """解码 Coze 历史记录中最多四层 JSON 与 Output 包装。"""
    value = output
    for _ in range(4):
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except json.JSONDecodeError as exc:
                raise WorkflowOutputError(f"Coze 图片输出不是有效 JSON：{exc}") from exc
            continue
        if isinstance(value, dict) and "image_urls" not in value and "Output" in value:
            value = value["Output"]
            continue
        break
    return value
