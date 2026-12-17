"""严格读取、校验并确定性匹配运营 Excel profile。"""

from __future__ import annotations

import hashlib
import json
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from io import BytesIO
from pathlib import Path
from typing import Annotated, Any, Literal

from openpyxl import load_workbook
from pydantic import AfterValidator, Field, TypeAdapter, ValidationError

from auto_listing.domain.errors import WorkflowInputError
from auto_listing.domain.operations import (
    EffectiveOperationsProfile,
    LogisticsProfile,
    QuantityPriceRange,
    QuantityPricingRule,
    SpecificationPricingRule,
)

LOGISTICS_COLUMNS = ("款式编码", "运费模板名称", "运费模板ID")
PRICING_COLUMNS = ("款式编码", "起订量", "单价")
SKU_PRICING_COLUMNS = ("商品编码", "起订量", "单价")
SETTINGS_COLUMNS = ("默认起订量",) + tuple(
    f"{minimum}件起订第{tier}档利润率(%)" for minimum in (1, 2) for tier in (1, 2, 3)
)
SHEET_COLUMNS = {
    "logistics_profiles": LOGISTICS_COLUMNS,
    "pricing_rules": SKU_PRICING_COLUMNS,
}
AUTO_TIERS = {
    1: ((1, Decimal("0.25")), (500, Decimal("0.125")), (2000, Decimal("0.10"))),
    2: ((2, Decimal("0.225")), (500, Decimal("0.125")), (5000, Decimal("0.10"))),
}


Margin = Annotated[float, Field(ge=0, lt=97.5, strict=True)]


def _descending(values: tuple[float, float, float]) -> tuple[float, float, float]:
    """校验三档利润率不随起订量增加而上升。"""
    if not values[0] >= values[1] >= values[2]:
        raise ValueError("起订量增加时利润率不能上升")
    return values


ProfitMargins = dict[Literal["1", "2"], Annotated[
    tuple[Margin, Margin, Margin], AfterValidator(_descending)
]]


def calculate_quantity_ranges(
    cost: Decimal, minimum_order: int, profit_margins: ProfitMargins | None = None
) -> list[QuantityPriceRange]:
    """按销售额利润率反推单价，运费由模板独立处理，最终四舍五入到分。"""
    ranges = []
    custom = (profit_margins or {}).get(str(minimum_order))
    for index, (amount, default) in enumerate(AUTO_TIERS[minimum_order]):
        margin = Decimal(str(custom[index])) / 100 if custom else default
        price = (cost / (1 - Decimal("0.025") - margin)).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        if price <= 0:
            raise WorkflowInputError("成本过低，自动报价不足一分钱，请核对成本或手动报价")
        ranges.append(QuantityPriceRange(begin_amount=amount, unit_price=price))
    return ranges


def operations_workbook_for_shop(default_path: Path, shop_id: str) -> Path:
    """巨妙沿用原运营表，其他店铺使用以固定店铺编号命名的独立目录。"""
    if shop_id == "jumiao":
        return default_path
    return default_path.parent / "shops" / shop_id / default_path.name


def match_freight_template(
    templates: list[dict[str, object]], *, style_code: str, name: str, template_id: object
) -> LogisticsProfile:
    """只在调用方提供的本店候选中匹配。旧表没有 ID 时要求名称唯一。"""
    if template_id not in (None, ""):
        matches = [t for t in templates if str(t["id"]) == str(template_id)]
        if not matches:
            raise WorkflowInputError(
                f'款式“{style_code}”的运费模板“{name}”（ID {template_id}）在本店不可用，请重新选择'
            )
    else:
        if not name:
            raise WorkflowInputError(f"款式“{style_code}”的运费模板名称不能为空")
        matches = [t for t in templates if str(t.get("name", "")).strip() == name]
        if not matches:
            raise WorkflowInputError(f'款式“{style_code}”的运费模板"{name}"未在账号中找到')
        if len(matches) > 1:
            raise WorkflowInputError(f'款式“{style_code}”的运费模板“{name}”有重名，请指定模板 ID')
    selected = matches[0]
    try:
        return LogisticsProfile(
            style_code=style_code,
            freight_template_name=str(selected.get("name") or "").strip(),
            freight_template_id=int(str(selected["id"])),
        )
    except ValueError as exc:
        raise WorkflowInputError(f"款式“{style_code}”的运费模板信息不合法") from exc


def check_price_steps(steps: list[tuple[int, Decimal]]) -> None:
    """同款报价按起订量升序检查，保存和任务组装共用规则。"""
    ordered = sorted(steps)
    for (amount, price), (next_amount, next_price) in zip(ordered, ordered[1:], strict=False):
        if amount == next_amount:
            raise WorkflowInputError("数量报价 起订量 不能重复")
        if next_price > price:
            raise WorkflowInputError("数量增加时单价不能上升")


class OperationsProfileResolver:
    """按店铺工作簿匹配物流、手动报价和默认自动报价方案。"""

    def resolve_logistics(
        self,
        workbook_path: Path,
        *,
        style_code: str,
        freight_templates: list[dict[str, object]],
    ) -> LogisticsProfile:
        """独立读取真实款式的物流映射，保留已人工设置的报价。"""
        rows = self.read_rows(workbook_path.resolve())
        return self._select_logistics(
            rows["logistics_profiles"],
            style_code=style_code.strip(),
            freight_templates=freight_templates,
        )

    def resolve_pricing(
        self,
        workbook_path: Path,
        *,
        category_id: int,
        style_code: str,
        quantity_cost: Decimal | None = None,
        sku_codes: set[str] | None = None,
    ) -> QuantityPricingRule | SpecificationPricingRule | None:
        """只读取本次选中的商品报价，旧任务仍可读取旧款式表。"""
        # 未保存过运营配置时与运营页的空配置一致，物流仍需单独匹配。
        rows = (
            self.read_rows(workbook_path.resolve())
            if workbook_path.is_file()
            else {"pricing_rules": [], "minimum_order": 1}
        )
        return self._select_pricing(
            rows, style_code=style_code.strip(), category_id=category_id, quantity_cost=quantity_cost,
            sku_codes=sku_codes,
        )

    def resolve(
        self,
        workbook_path: Path,
        *,
        category_id: int,
        style_codes: set[str],
        sku_codes: set[str] | None = None,
        explicit_profile_id: str | None = None,
        freight_templates: list[dict[str, object]],
        quantity_cost: Decimal | None = None,
    ) -> EffectiveOperationsProfile:
        """按款式编码匹配物流，按所选商品编码匹配报价。"""
        path = workbook_path.resolve()
        if not path.is_file():
            raise WorkflowInputError(f"运营工作簿不存在：{workbook_path}")
        cleaned = {s.strip() for s in style_codes if s.strip()}
        if len(cleaned) != 1:
            raise WorkflowInputError("SKU 存在多个或缺少 style_code，无法自动匹配运营配置")
        style_code = next(iter(cleaned))
        rows = self.read_rows(path)
        logistics = self._select_logistics(
            rows["logistics_profiles"],
            style_code=style_code,
            freight_templates=freight_templates,
        )
        pricing = self._select_pricing(
            rows,
            style_code=style_code,
            category_id=category_id,
            quantity_cost=quantity_cost,
            sku_codes=sku_codes,
        )
        return EffectiveOperationsProfile(
            pricing=pricing,
            logistics=logistics,
            source_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        )

    @staticmethod
    def read_rows(source: Path | BytesIO) -> dict[str, Any]:
        """统一校验已保存和上传中的工作簿，拒绝未知表、列不符或公式。"""
        try:
            workbook = load_workbook(source, read_only=True, data_only=False)
        except Exception as exc:
            raise WorkflowInputError("运营工作簿不是可读取的 xlsx 文件") from exc
        try:
            if set(workbook.sheetnames) - {"pricing_settings"} != set(SHEET_COLUMNS):
                raise WorkflowInputError(
                    "运营工作簿必须包含 pricing_rules、logistics_profiles，可选 pricing_settings"
                )
            result: dict[str, Any] = {"minimum_order": 1}
            if "pricing_settings" in workbook.sheetnames:
                settings = list(workbook["pricing_settings"].values)
                if (len(settings) != 2 or settings[0] not in (SETTINGS_COLUMNS[:1], SETTINGS_COLUMNS)
                        or type(settings[1][0]) is not int or settings[1][0] not in AUTO_TIERS):
                    raise WorkflowInputError("pricing_settings 只允许一行默认起订量，填写数字 1 或 2")
                result["minimum_order"] = settings[1][0]
                margins = {}
                for minimum, start in (("1", 1), ("2", 4)):
                    values = settings[1][start:start + 3]
                    if any(value is not None for value in values):
                        margins[minimum] = values
                if margins:
                    try:
                        result["profit_margins"] = TypeAdapter(ProfitMargins).validate_python(margins)
                    except ValidationError as exc:
                        raise WorkflowInputError("每组利润率须填完整，范围为 0 到 97.5%（不含），且不能递增") from exc
            for sheet_name, expected_columns in SHEET_COLUMNS.items():
                worksheet = workbook[sheet_name]
                iterator = worksheet.iter_rows(values_only=True)
                try:
                    header = tuple(next(iterator))
                except StopIteration as exc:
                    raise WorkflowInputError(f"运营工作表 {sheet_name} 缺少表头") from exc
                if sheet_name == "logistics_profiles" and header == LOGISTICS_COLUMNS[:2]:
                    expected_columns = header
                elif sheet_name == "pricing_rules" and header in (
                    PRICING_COLUMNS, (*SKU_PRICING_COLUMNS, "款式编码")
                ):
                    expected_columns = header
                elif header != expected_columns:
                    raise WorkflowInputError(f"运营工作表 {sheet_name} 列名或顺序不符合契约")
                records: list[dict[str, Any]] = []
                for row_number, values in enumerate(iterator, start=2):
                    if all(value is None or value == "" for value in values):
                        continue
                    if len(values) != len(expected_columns):
                        raise WorkflowInputError(
                            f"运营工作表 {sheet_name} 第 {row_number} 行列数不正确"
                        )
                    if any(isinstance(value, str) and value.startswith("=") for value in values):
                        raise WorkflowInputError(
                            f"运营工作表 {sheet_name} 第 {row_number} 行不允许公式"
                        )
                    records.append(dict(zip(expected_columns, values, strict=True)))
                result[sheet_name] = records
            return result
        finally:
            workbook.close()

    def _select_logistics(
        self,
        rows: list[dict[str, Any]],
        *,
        style_code: str,
        freight_templates: list[dict[str, object]],
    ) -> LogisticsProfile:
        """按款式编码匹配物流行并解析运费模板 ID。"""
        matches = [row for row in rows if self._text(row, "款式编码") == style_code]
        if len(matches) == 0:
            raise WorkflowInputError(f"运营物流配置无款式“{style_code}”的匹配行")
        if len(matches) > 1:
            raise WorkflowInputError(f"运营物流配置存在多个款式“{style_code}”的匹配行")
        return match_freight_template(
            freight_templates,
            style_code=style_code,
            name=self._text(matches[0], "运费模板名称"),
            template_id=matches[0].get("运费模板ID"),
        )

    def _select_pricing(
        self,
        config: dict[str, Any],
        *,
        style_code: str,
        category_id: int,
        quantity_cost: Decimal | None,
        sku_codes: set[str] | None,
    ) -> QuantityPricingRule | SpecificationPricingRule | None:
        """同一商品只能有一组数量阶梯，单价不同时按规格报价。"""
        candidates = [
            row for row in config["pricing_rules"]
            if not sku_codes and self._text(row, "款式编码") == style_code
        ]
        try:
            grouped: dict[str, list[QuantityPriceRange]] = {}
            for row in config["pricing_rules"]:
                code = self._text(row, "商品编码")
                if sku_codes and code in sku_codes:
                    grouped.setdefault(code, []).append(
                        QuantityPriceRange(begin_amount=row["起订量"], unit_price=row["单价"])
                    )
            for steps in grouped.values():
                steps.sort(key=lambda r: r.begin_amount)
            if grouped:
                first = next(iter(grouped.values()))
                if grouped.keys() != sku_codes or any(steps != first for steps in grouped.values()):
                    if any(len(steps) != 1 or steps[0].begin_amount != 1 for steps in grouped.values()):
                        raise WorkflowInputError(
                            "所选商品编码必须使用同一组数量阶梯，或按规格各填一件起单价，请核对："
                            + "、".join(sorted(sku_codes))
                        )
                    return SpecificationPricingRule(
                        sku_prices={code: steps[0].unit_price for code, steps in grouped.items()}
                    )
                ranges = first
                key = ",".join(sorted(grouped))
                rule_id = "SKU-" + hashlib.sha256(key.encode()).hexdigest()[:8].upper()
            elif candidates:
                ranges = sorted(
                    (QuantityPriceRange(begin_amount=row["起订量"], unit_price=row["单价"])
                     for row in candidates),
                    key=lambda r: r.begin_amount,
                )
                rule_id = "AUTO-" + hashlib.sha256(style_code.encode()).hexdigest()[:8].upper()
            elif quantity_cost is not None:
                ranges = calculate_quantity_ranges(
                    quantity_cost, config["minimum_order"], config.get("profit_margins")
                )
                rule_id = f"AUTO-COST-{config['minimum_order']}"
            else:
                return None
        except (ValidationError, TypeError, InvalidOperation, ValueError) as exc:
            raise WorkflowInputError(f"数量报价区间不合法：{exc}") from exc
        check_price_steps([(r.begin_amount, r.unit_price) for r in ranges])
        canonical = json.dumps(
            [(r.begin_amount, str(r.unit_price)) for r in ranges], sort_keys=True
        )
        rule_version = hashlib.sha256(canonical.encode()).hexdigest()[:8]
        try:
            return QuantityPricingRule(
                style_code=style_code,
                ranges=ranges,
                rule_id=rule_id,
                rule_version=rule_version,
                category_id=category_id,
            )
        except ValidationError as exc:
            raise WorkflowInputError(f"数量报价规则不合法：{exc}") from exc

    @staticmethod
    def _text(row: dict[str, Any], key: str) -> str:
        """读取行内字符串字段并去除首尾空白，非字符串返回空串。"""
        value = row.get(key)
        return value.strip() if isinstance(value, str) else ""
