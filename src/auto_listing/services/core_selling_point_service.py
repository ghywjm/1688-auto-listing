"""把标题流程已有卖点用于商品自定义属性，不重复推理。"""

from auto_listing.domain.draft import CustomProductAttribute


def with_core_selling_point(
    attributes: list[CustomProductAttribute], selling_points: list[str]
) -> list[CustomProductAttribute]:
    """保留已有属性，以完整词组组合一项不超过 50 字的核心卖点。"""
    if any(item.propName == "核心卖点" for item in attributes) or len(attributes) >= 3:
        return list(attributes)
    selected = []
    for point in selling_points:
        point = point.strip()
        if point and point not in selected and len("、".join([*selected, point])) <= 50:
            selected.append(point)
    if not selected:
        return list(attributes)
    return [*attributes, CustomProductAttribute(propName="核心卖点", text="、".join(selected))]
