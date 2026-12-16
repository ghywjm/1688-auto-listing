"""验证运营 Excel 的简化契约、匹配逻辑和数量报价不变量。"""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook
from openpyxl.worksheet.worksheet import Worksheet

from auto_listing.domain.errors import WorkflowInputError
from auto_listing.services.operations_workbook_service import (
    LOGISTICS_COLUMNS,
    PRICING_COLUMNS,
    OperationsProfileResolver,
)

FREIGHT_TEMPLATES: list[dict[str, object]] = [
    {"id": 11864709, "name": "义乌小件模板"},
    {"id": 99999, "name": "其他模板"},
]


def test_new_shop_pricing_without_saved_workbook(tmp_path: Path) -> None:
    """验证新店无配置时的默认报价。"""
    path = tmp_path / "operations.xlsx"
    resolver = OperationsProfileResolver()
    args = dict(category_id=3, style_code="新款", quantity_cost=Decimal("10"))
    rule = resolver.resolve_pricing(path, **args)
    assert rule.rule_id == "AUTO-COST-1"
    assert len(rule.ranges) == 3
    assert not path.exists()
    path.write_bytes(b"invalid")
    with pytest.raises(WorkflowInputError, match="不是可读取"):
        resolver.resolve_pricing(path, **args)


def _build_workbook(
    path: Path,
    mutate: Callable[[dict[str, Worksheet]], None] | None = None,
) -> None:
    """创建两张固定表及一份可匹配的运营配置（数量报价产品）。"""
    workbook = Workbook()
    logistics = workbook.active
    logistics.title = "logistics_profiles"
    pricing = workbook.create_sheet("pricing_rules")
    logistics.append(LOGISTICS_COLUMNS)
    logistics.append(("按动橡皮擦", "义乌小件模板"))
    pricing.append(PRICING_COLUMNS)
    pricing.append(("按动橡皮擦", 1, 2.5))
    pricing.append(("按动橡皮擦", 100, 2.2))
    sheets = {"logistics_profiles": logistics, "pricing_rules": pricing}
    if mutate is not None:
        mutate(sheets)
    workbook.save(path)
    workbook.close()


def _resolve(
    path: Path,
    *,
    style_codes: set[str] | None = None,
    freight_templates: list[dict[str, object]] | None = None,
):
    """用默认类目和款式解析测试工作簿。"""
    return OperationsProfileResolver().resolve(
        path,
        category_id=1033061,
        style_codes=style_codes or {"按动橡皮擦"},
        freight_templates=freight_templates if freight_templates is not None else FREIGHT_TEMPLATES,
    )


def test_manual_three_steps_take_priority_only_for_matching_style(tmp_path: Path) -> None:
    """验证手动三档价只覆盖相同款式。"""
    path = tmp_path / "operations.xlsx"
    _build_workbook(path, lambda sheets: sheets["pricing_rules"].append(("按动橡皮擦", 800, 2)))
    resolver = OperationsProfileResolver()
    manual = resolver.resolve_pricing(
        path, category_id=3, style_code="按动橡皮擦", quantity_cost=Decimal("1")
    )
    assert [(r.begin_amount, r.unit_price) for r in manual.ranges] == [
        (1, Decimal("2.5")), (100, Decimal("2.2")), (800, Decimal("2"))
    ]
    automatic = resolver.resolve_pricing(
        path, category_id=3, style_code="新款", quantity_cost=Decimal("1")
    )
    assert [(r.begin_amount, r.unit_price) for r in automatic.ranges] == [
        (1, Decimal("1.38")), (500, Decimal("1.18")), (2000, Decimal("1.14"))
    ]


def test_resolve_effective_operations_profile(tmp_path: Path) -> None:
    """合法工作簿应返回完整 profile 和源文件摘要。"""
    path = tmp_path / "operations.xlsx"
    _build_workbook(path)

    profile = _resolve(path)

    assert profile.logistics.freight_template_id == 11864709
    assert profile.logistics.freight_template_name == "义乌小件模板"
    assert profile.logistics.style_code == "按动橡皮擦"
    assert profile.pricing is not None
    assert profile.pricing.ranges[0].begin_amount == 1
    assert profile.pricing.ranges[1].unit_price == Decimal("2.2")
    assert profile.pricing.rule_id.startswith("AUTO-")
    assert profile.pricing.category_id == 1033061
    assert profile.pricing.currency == "CNY"
    assert len(profile.source_sha256) == 64


def test_resolve_returns_none_pricing_for_empty_pricing_sheet(tmp_path: Path) -> None:
    """pricing_rules 为空时应返回 pricing=None（规格报价产品）。"""
    path = tmp_path / "operations.xlsx"

    def clear_pricing(sheets: dict[str, Worksheet]) -> None:
        """清空数量报价表的全部数据行。"""
        sheets["pricing_rules"].delete_rows(2, 10)

    _build_workbook(path, clear_pricing)

    profile = _resolve(path)

    assert profile.pricing is None
    assert profile.logistics.freight_template_id == 11864709


def test_rejects_missing_logistics_match(tmp_path: Path) -> None:
    """款式编码无物流匹配时必须阻断。"""
    path = tmp_path / "operations.xlsx"
    _build_workbook(path)

    with pytest.raises(WorkflowInputError, match="无款式"):
        _resolve(path, style_codes={"不存在款式"})


def test_rejects_multiple_logistics_profile_matches(tmp_path: Path) -> None:
    """多个物流行同时匹配时必须阻断。"""
    path = tmp_path / "operations.xlsx"

    def duplicate(sheets: dict[str, Worksheet]) -> None:
        """为同一款式追加第二条物流配置行，制造重复匹配。"""
        sheets["logistics_profiles"].append(("按动橡皮擦", "其他模板"))

    _build_workbook(path, duplicate)

    with pytest.raises(WorkflowInputError, match="多个"):
        _resolve(path)


def test_rejects_unknown_freight_template_name(tmp_path: Path) -> None:
    """运费模板名称在账号中找不到时必须阻断。"""
    path = tmp_path / "operations.xlsx"

    def bad_template(sheets: dict[str, Worksheet]) -> None:
        """把物流配置的运费模板名称替换为账号中不存在的名称。"""
        sheets["logistics_profiles"]["B2"] = "不存在的模板"

    _build_workbook(path, bad_template)

    with pytest.raises(WorkflowInputError, match="未在账号中找到"):
        _resolve(path)


def test_freight_id_is_stable_across_rename_and_never_falls_back_to_name(tmp_path: Path) -> None:
    """验证运费模板改名后仅按稳定编号匹配。"""
    path = tmp_path / "operations.xlsx"
    _build_workbook(path)
    same_name = [{"id": 12, "name": "义乌小件模板"}, {"id": 34, "name": "义乌小件模板"}]
    with pytest.raises(WorkflowInputError, match="重名"):
        _resolve(path, freight_templates=same_name)
    _build_workbook(path, lambda sheets: sheets["logistics_profiles"].cell(2, 3, 34))
    assert _resolve(path, freight_templates=same_name).logistics.freight_template_id == 34
    with pytest.raises(WorkflowInputError, match="不可用"):
        _resolve(path, freight_templates=same_name[:1])
    assert _resolve(path, freight_templates=[{"id": "34", "name": "改名后"}]).logistics.freight_template_name == "改名后"


def test_rejects_increasing_unit_price(tmp_path: Path) -> None:
    """数量增加后单价上升的阶梯必须被拒绝。"""
    path = tmp_path / "operations.xlsx"

    def increase_price(sheets: dict[str, Worksheet]) -> None:
        """把数量报价第三行单价改高，制造单价随数量上升的非法阶梯。"""
        sheets["pricing_rules"]["C3"] = 2.8

    _build_workbook(path, increase_price)

    with pytest.raises(WorkflowInputError, match="单价不能上升"):
        _resolve(path)


def test_rejects_duplicate_begin_amount(tmp_path: Path) -> None:
    """重复起订量会造成区间歧义，必须阻断。"""
    path = tmp_path / "operations.xlsx"

    def duplicate_begin(sheets: dict[str, Worksheet]) -> None:
        """把第三行起订量改成与第二行相同，制造重复起订量。"""
        sheets["pricing_rules"]["B3"] = 1

    _build_workbook(path, duplicate_begin)

    with pytest.raises(WorkflowInputError, match="不能重复"):
        _resolve(path)


def test_rejects_multiple_style_codes(tmp_path: Path) -> None:
    """SKU 存在多个款式编码时必须阻断。"""
    path = tmp_path / "operations.xlsx"
    _build_workbook(path)

    with pytest.raises(WorkflowInputError, match="多个或缺少"):
        _resolve(path, style_codes={"按动橡皮擦", "另一款"})


def test_rejects_unknown_workbook_column(tmp_path: Path) -> None:
    """未知列应阻断，避免运营表偷偷覆盖业务字段。"""
    path = tmp_path / "operations.xlsx"

    def add_unknown_column(sheets: dict[str, Worksheet]) -> None:
        """在物流配置表追加一个未定义的额外列。"""
        sheets["logistics_profiles"]["C1"] = "extra_col"
        sheets["logistics_profiles"]["C2"] = "some_value"

    _build_workbook(path, add_unknown_column)

    with pytest.raises(WorkflowInputError, match="列名"):
        _resolve(path)


def test_rule_id_is_deterministic(tmp_path: Path) -> None:
    """相同输入产生相同 rule_id。"""
    path = tmp_path / "operations.xlsx"
    _build_workbook(path)

    profile1 = _resolve(path)
    profile2 = _resolve(path)

    assert profile1.pricing is not None
    assert profile1.pricing.rule_id == profile2.pricing.rule_id


def test_repository_operations_template_matches_parser_contract() -> None:
    """仓库交付的运营模板必须能被正式解析器直接读取。"""
    template = Path(__file__).parents[2] / "config/operations.xlsx"
    workbook = load_workbook(template, read_only=True, data_only=False)
    try:
        configured_template = next(
            row[1]
            for row in workbook["logistics_profiles"].iter_rows(
                min_row=2, values_only=True
            )
            if row[0] == "贝雷帽"
        )
    finally:
        workbook.close()

    profile = OperationsProfileResolver().resolve(
        template,
        category_id=1033061,
        style_codes={"贝雷帽"},
        freight_templates=[{"id": 11864709, "name": configured_template}],
    )

    assert profile.logistics.freight_template_id == 11864709
    assert profile.pricing is not None
    assert profile.pricing.rule_id.startswith("AUTO-")
