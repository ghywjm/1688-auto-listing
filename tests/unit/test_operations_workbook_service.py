"""验证运营 Excel 的严格契约、匹配顺序和数量报价不变量。"""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal
from pathlib import Path

import pytest
from openpyxl import Workbook
from openpyxl.worksheet.worksheet import Worksheet

from auto_listing.domain.errors import WorkflowInputError
from auto_listing.services.operations_workbook_service import (
    COMMON_COLUMNS,
    LOGISTICS_COLUMNS,
    PRICING_COLUMNS,
    OperationsProfileResolver,
)


def _build_workbook(
    path: Path,
    mutate: Callable[[dict[str, Worksheet]], None] | None = None,
) -> None:
    """创建三张固定表及一份可匹配的运营配置。"""
    workbook = Workbook()
    pricing = workbook.active
    pricing.title = "pricing_rules"
    logistics = workbook.create_sheet("logistics_profiles")
    common = workbook.create_sheet("common_defaults")
    pricing.append(PRICING_COLUMNS)
    pricing.append(("ERASER-01", True, 10, 1033061, "按动橡皮擦", 1, 2.5, "CNY", "2026-07"))
    pricing.append(("ERASER-01", True, 10, 1033061, "按动橡皮擦", 100, 2.2, "CNY", "2026-07"))
    logistics.append(LOGISTICS_COLUMNS)
    logistics.append(
        (
            "ERASER-ZJ",
            1033061,
            "按动橡皮擦",
            90001,
            "freightTemplate",
            11864709,
            "义乌小件模板",
            True,
        )
    )
    common.append(COMMON_COLUMNS)
    common.append(
        (
            "ERASER-ZJ",
            "支",
            1,
            "online",
            "付款减库存",
            "现货",
            "立即上架",
        )
    )
    sheets = {
        "pricing_rules": pricing,
        "logistics_profiles": logistics,
        "common_defaults": common,
    }
    if mutate is not None:
        mutate(sheets)
    workbook.save(path)
    workbook.close()


def _resolve(
    path: Path,
    *,
    style_codes: set[str] | None = None,
    explicit_profile_id: str | None = None,
):
    """用默认类目和款式解析测试工作簿。"""
    return OperationsProfileResolver().resolve(
        path,
        category_id=1033061,
        style_codes=style_codes or {"按动橡皮擦"},
        explicit_profile_id=explicit_profile_id,
    )


def test_resolve_effective_operations_profile(tmp_path: Path) -> None:
    """合法工作簿应返回完整 profile 和源文件摘要。"""
    path = tmp_path / "operations.xlsx"
    _build_workbook(path)

    profile = _resolve(path)

    assert profile.profile_id == "ERASER-ZJ"
    assert profile.pricing.rule_id == "ERASER-01"
    assert profile.pricing.ranges[0].begin_amount == 1
    assert profile.pricing.ranges[1].unit_price == Decimal("2.2")
    assert profile.logistics.freight_template_id == 11864709
    assert profile.common.cbu_unit == "支"
    assert len(profile.source_sha256) == 64


def test_rejects_missing_profile_match(tmp_path: Path) -> None:
    """类目款式无精确匹配时必须阻断。"""
    path = tmp_path / "operations.xlsx"
    _build_workbook(path)

    with pytest.raises(WorkflowInputError, match="无匹配"):
        _resolve(path, style_codes={"不存在款式"})


def test_rejects_multiple_logistics_profile_matches(tmp_path: Path) -> None:
    """多个物流 profile 同时匹配时必须阻断。"""
    path = tmp_path / "operations.xlsx"

    def duplicate(sheets: dict[str, Worksheet]) -> None:
        """追加第二个同条件物流 profile。"""
        sheets["logistics_profiles"].append(
            (
                "ERASER-ZJ-2",
                1033061,
                "按动橡皮擦",
                90002,
                "freightTemplate",
                11864710,
                "重复模板",
                True,
            )
        )

    _build_workbook(path, duplicate)

    with pytest.raises(WorkflowInputError, match="多个匹配"):
        _resolve(path)


def test_rejects_increasing_unit_price(tmp_path: Path) -> None:
    """数量增加后单价上升的阶梯必须被拒绝。"""
    path = tmp_path / "operations.xlsx"

    def increase_price(sheets: dict[str, Worksheet]) -> None:
        """把第二档价格改得高于第一档。"""
        sheets["pricing_rules"]["G3"] = 2.8

    _build_workbook(path, increase_price)

    with pytest.raises(WorkflowInputError, match="单价不能上升"):
        _resolve(path)


def test_rejects_duplicate_begin_amount(tmp_path: Path) -> None:
    """重复起订量会造成区间歧义，必须阻断。"""
    path = tmp_path / "operations.xlsx"

    def duplicate_begin(sheets: dict[str, Worksheet]) -> None:
        """把第二档起订量改成与第一档相同。"""
        sheets["pricing_rules"]["F3"] = 1

    _build_workbook(path, duplicate_begin)

    with pytest.raises(WorkflowInputError, match="不能重复"):
        _resolve(path)


def test_multiple_style_codes_require_explicit_profile(tmp_path: Path) -> None:
    """多个款式编码只能通过显式 profile 消除歧义。"""
    path = tmp_path / "operations.xlsx"
    _build_workbook(path)

    with pytest.raises(WorkflowInputError, match="显式指定"):
        _resolve(path, style_codes={"按动橡皮擦", "另一款"})

    profile = _resolve(
        path,
        style_codes={"按动橡皮擦", "另一款"},
        explicit_profile_id="ERASER-ZJ",
    )
    assert profile.profile_id == "ERASER-ZJ"


def test_rejects_unknown_workbook_column(tmp_path: Path) -> None:
    """未知列应阻断，避免运营表偷偷覆盖 SKU 重尺。"""
    path = tmp_path / "operations.xlsx"

    def add_unknown_column(sheets: dict[str, Worksheet]) -> None:
        """追加不允许的重量列。"""
        sheets["common_defaults"]["H1"] = "weight"
        sheets["common_defaults"]["H2"] = 27

    _build_workbook(path, add_unknown_column)

    with pytest.raises(WorkflowInputError, match="列名"):
        _resolve(path)


def test_repository_operations_template_matches_parser_contract() -> None:
    """仓库交付的运营模板必须能被正式解析器直接读取。"""
    template = Path(__file__).parents[2] / "config/operations.template.xlsx"

    profile = OperationsProfileResolver().resolve(
        template,
        category_id=1033061,
        style_codes={"按动橡皮擦"},
        explicit_profile_id=None,
    )

    assert profile.pricing.rule_id == "ERASER-01"
    assert profile.logistics.freight_template_id == 11864709
