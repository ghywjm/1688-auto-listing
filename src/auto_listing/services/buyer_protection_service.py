"""按账号真实开通的买家保障服务，构造发布提交所需的服务码列表。"""

from __future__ import annotations

from auto_listing.domain.buyer_protection import PtsTagQueryResult
from auto_listing.domain.errors import PayloadValidationError

_OPEN_STATUS = "OPEN"


def select_buyer_protection_service_codes(
    query_result: PtsTagQueryResult,
    *,
    required_group_service_codes: dict[str, str],
) -> list[str]:
    """已开通服务能确定性选出的自动选上，存在歧义时按显式策略选定。

    - 独立服务（`ptsTagModels`）和多选分组（`isMulti`）：全选账号已开通（`OPEN`）
      的服务码，选项之间互不排斥，不存在歧义。
    - 单选/阶梯分组（`isMulti=False`）：若账号已开通的服务码只有一个，直接选上；
      若有多个候选（如按天数分档的发货服务），必须由 `required_group_service_codes`
      按 `groupServiceCode` 显式指定选哪一个——这类分组代表带履约责任的承诺，
      不能由程序自动挑选。
    """
    selected: list[str] = list(
        model.service_code
        for model in query_result.pts_tag_models
        if model.status == _OPEN_STATUS
    )
    issues: list[str] = []
    for group in query_result.pts_tag_groups:
        open_codes = {model.service_code for model in group.tag_models if model.status == _OPEN_STATUS}
        if group.is_multi:
            selected.extend(sorted(open_codes))
            continue
        if len(open_codes) == 1:
            selected.append(next(iter(open_codes)))
            continue
        if not open_codes:
            if group.required:
                issues.append(f"必填买家保障分组“{group.group_name or group.group_service_code}”账号未开通任何服务")
            continue
        group_key = group.group_service_code or ""
        chosen = required_group_service_codes.get(group_key)
        if chosen is None:
            issues.append(
                f"买家保障分组“{group.group_name or group_key}”有多个已开通服务候选，缺少显式选择"
            )
            continue
        if chosen not in open_codes:
            issues.append(
                f"买家保障分组“{group.group_name or group_key}”选定的服务码“{chosen}”账号未开通或不可用"
            )
            continue
        selected.append(chosen)
    if issues:
        raise PayloadValidationError(issues)
    return selected
