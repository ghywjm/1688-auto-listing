"""验证 1688 cbushelftime 的真实枚举提交契约。"""

import pytest

from auto_listing.services.scheduled_sale_contract import (
    ScheduledSaleContractError,
    normalize_cbu_shelf_time,
)


def _fields():
    """构造成人帽实时上架时间 Schema 的最小测试字段。"""
    return {
        "uiType": "cbushelftime",
        "value": {"value": 1, "extValue": None, "subText": None},
        "dataSource": [
            {"value": 1, "text": "立即上架"},
            {"value": 2, "text": "定时开售"},
        ],
    }


def test_scheduled_sale_uses_only_platform_proven_value() -> None:
    """实时 Schema 未声明时间字段时只提交已验证的枚举值。"""
    assert normalize_cbu_shelf_time("定时开售", _fields()) == {"value": 2}


def test_immediate_sale_keeps_schema_default_optional_keys() -> None:
    """立即上架保留 Schema 默认的可选占位字段，兼容旧发布结构。"""
    assert normalize_cbu_shelf_time("立即上架", _fields()) == {
        "value": 1,
        "extValue": None,
        "subText": None,
    }


def test_platform_returned_non_null_extension_is_transparent() -> None:
    """未来平台返回非空扩展字段时只透传真实响应，不自行编码时间。"""
    selected = {"value": 2, "extValue": "platform-value", "subText": "platform-text"}
    assert normalize_cbu_shelf_time(selected, _fields()) == selected


def test_unknown_scheduled_sale_value_is_rejected() -> None:
    """不在实时 Schema dataSource 中的值不能进入请求。"""
    with pytest.raises(ScheduledSaleContractError):
        normalize_cbu_shelf_time({"value": 99}, _fields())
