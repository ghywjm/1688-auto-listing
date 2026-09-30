"""验证买家保障服务选择：多选/独立服务自动全选，单选歧义必须显式指定。"""

import pytest

from auto_listing.domain.buyer_protection import PtsTagModel, PtsTagQueryResult
from auto_listing.domain.errors import PayloadValidationError
from auto_listing.services.buyer_protection_service import (
    select_buyer_protection_service_codes,
)


def _query_result(**overrides: object) -> PtsTagQueryResult:
    """构造贴近真实账号探测结果的最小查询响应。"""
    base = {
        "ptsTagModels": [],
        "ptsTagGroups": [
            {
                "groupServiceCode": "FHBZ",
                "groupName": "发货服务",
                "required": True,
                "isMulti": False,
                "tagMode": "step",
                "tagModels": [
                    {"serviceCode": "essxsfh", "serviceName": "24小时发货", "status": "OPEN"},
                    {"serviceCode": "ssbxsfh", "serviceName": "48小时发货", "status": "OPEN"},
                ],
            },
            {
                "groupServiceCode": "HHBZ",
                "groupName": "包换服务",
                "required": False,
                "isMulti": False,
                "tagMode": "single",
                "tagModels": [
                    {"serviceCode": "qtbh", "serviceName": "7天包换", "status": "OPEN"},
                ],
            },
            {
                "groupServiceCode": "ZLBZ",
                "groupName": "品质服务",
                "required": False,
                "isMulti": True,
                "tagMode": "multi",
                "tagModels": [
                    {"serviceCode": "czbz", "serviceName": "材质保障", "status": "OPEN"},
                    {"serviceCode": "psbj", "serviceName": "破损包赔", "status": "OPEN"},
                    {"serviceCode": "shbp", "serviceName": "少货必赔", "status": "CLOSE"},
                ],
            },
        ],
    }
    base.update(overrides)
    return PtsTagQueryResult.model_validate(base)


def test_multi_group_selects_all_open_services() -> None:
    """多选分组账号已开通的服务全部自动选中，未开通的排除。"""
    result = select_buyer_protection_service_codes(
        _query_result(), required_group_service_codes={"FHBZ": "ssbxsfh"}
    )

    assert "czbz" in result
    assert "psbj" in result
    assert "shbp" not in result


def test_single_group_with_one_open_candidate_auto_selected() -> None:
    """单选分组只有一个已开通候选时不需要显式策略，直接选上。"""
    result = select_buyer_protection_service_codes(
        _query_result(), required_group_service_codes={"FHBZ": "ssbxsfh"}
    )

    assert "qtbh" in result


def test_ambiguous_single_group_requires_explicit_policy() -> None:
    """单选分组有多个已开通候选（如阶梯发货）且未显式选择时必须报错。"""
    with pytest.raises(PayloadValidationError):
        select_buyer_protection_service_codes(_query_result(), required_group_service_codes={})


def test_ambiguous_single_group_uses_explicit_policy() -> None:
    """阶梯发货分组按显式策略选中对应服务码。"""
    result = select_buyer_protection_service_codes(
        _query_result(), required_group_service_codes={"FHBZ": "ssbxsfh"}
    )

    assert "ssbxsfh" in result
    assert "essxsfh" not in result


def test_explicit_fhbz_policy_does_not_submit_other_open_delivery_tiers() -> None:
    """账号开放 45 天等候选时，只能提交显式选择的发货服务码。"""
    query = _query_result()
    query.pts_tag_groups[0].tag_models.append(
        PtsTagModel(
            serviceCode="sswtfh",
            serviceName="45天发货",
            status="OPEN",
        )
    )

    result = select_buyer_protection_service_codes(
        query, required_group_service_codes={"FHBZ": "ssbxsfh"}
    )

    assert "ssbxsfh" in result
    assert "sswtfh" not in result


def test_explicit_policy_rejects_service_not_open() -> None:
    """显式策略选了账号未开通的服务码时必须报错，而不是静默提交。"""
    with pytest.raises(PayloadValidationError):
        select_buyer_protection_service_codes(
            _query_result(), required_group_service_codes={"FHBZ": "stfh"}
        )


def test_independent_services_auto_selected() -> None:
    """扁平独立服务（ptsTagModels）已开通的自动选中。"""
    result = select_buyer_protection_service_codes(
        _query_result(
            ptsTagModels=[
                {"serviceCode": "whbp", "serviceName": "无货必赔", "status": "OPEN"},
                {"serviceCode": "unused", "serviceName": "未开通示例", "status": "CLOSE"},
            ]
        ),
        required_group_service_codes={"FHBZ": "ssbxsfh"},
    )

    assert "whbp" in result
    assert "unused" not in result


def test_required_group_with_zero_open_candidates_raises() -> None:
    """必填分组一个已开通服务都没有时必须报错，不能悄悄跳过。"""
    with pytest.raises(PayloadValidationError):
        select_buyer_protection_service_codes(
            _query_result(
                ptsTagGroups=[
                    {
                        "groupServiceCode": "FHBZ",
                        "groupName": "发货服务",
                        "required": True,
                        "isMulti": False,
                        "tagMode": "step",
                        "tagModels": [
                            {"serviceCode": "essxsfh", "serviceName": "24小时发货", "status": "CLOSE"},
                        ],
                    }
                ]
            ),
            required_group_service_codes={},
        )
