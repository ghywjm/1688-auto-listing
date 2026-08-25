"""严格读取、校验并确定性匹配运营 Excel profile。"""

from __future__ import annotations

import hashlib
import json
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from openpyxl import load_workbook
from pydantic import ValidationError

from auto_listing.domain.errors import WorkflowInputError
from auto_listing.domain.operations import (
    EffectiveOperationsProfile,
    LogisticsProfile,
    QuantityPriceRange,
    QuantityPricingRule,
)

LOGISTICS_COLUMNS = ("款式编码", "运费模板名称")
SHOP_LOGISTICS_COLUMNS = ("店铺ID", "款式编码", "运费模板名称")
PRICING_COLUMNS = ("款式编码", "起订量", "单价")
SHEET_COLUMNS = {
    "logistics_profiles": LOGISTICS_COLUMNS,
    "pricing_rules": PRICING_COLUMNS,
}


class OperationsProfileResolver:
    """从两表工作簿中解析并选择唯一有效 profile。"""

    def resolve(
        self,
        workbook_path: Path,
        *,
        category_id: int,
        style_codes: set[str],
        shop_id: str | None = None,
        explicit_profile_id: str | None = None,
        freight_templates: list[dict[str, object]],
    ) -> EffectiveOperationsProfile:
        """按款式编码匹配物流和数量报价配置。"""
        path = workbook_path.resolve()
        if not path.is_file():
            raise WorkflowInputError(f"运营工作簿不存在：{workbook_path}")
        cleaned = {s.strip() for s in style_codes if s.strip()}
        if len(cleaned) != 1:
            raise WorkflowInputError("SKU 存在多个或缺少 style_code，无法自动匹配运营配置")
        style_code = next(iter(cleaned))
        rows = self._read_rows(path)
        logistics = self._select_logistics(
            rows["logistics_profiles"],
            style_code=style_code,
            shop_id=shop_id,
            freight_templates=freight_templates,
        )
        pricing = self._select_pricing(
            rows["pricing_rules"],
            style_code=style_code,
            category_id=category_id,
        )
        return EffectiveOperationsProfile(
            pricing=pricing,
            logistics=logistics,
            source_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        )

    def _read_rows(self, path: Path) -> dict[str, list[dict[str, Any]]]:
        """读取两张固定工作表并拒绝未知表、列不符或公式。"""
        try:
            workbook = load_workbook(path, read_only=True, data_only=False)
        except Exception as exc:
            raise WorkflowInputError("运营工作簿不是可读取的 xlsx 文件") from exc
        try:
            if set(workbook.sheetnames) != set(SHEET_COLUMNS):
                raise WorkflowInputError(
                    "运营工作簿必须且只能包含 pricing_rules、logistics_profiles"
                )
            result: dict[str, list[dict[str, Any]]] = {}
            for sheet_name, expected_columns in SHEET_COLUMNS.items():
                worksheet = workbook[sheet_name]
                iterator = worksheet.iter_rows(values_only=True)
                try:
                    header = tuple(next(iterator))
                except StopIteration as exc:
                    raise WorkflowInputError(f"运营工作表 {sheet_name} 缺少表头") from exc
                valid_headers = {expected_columns}
                if sheet_name == "logistics_profiles":
                    valid_headers.add(SHOP_LOGISTICS_COLUMNS)
                if header not in valid_headers:
                    raise WorkflowInputError(
                        f"运营工作表 {sheet_name} 列名或顺序不符合契约"
                    )
                records: list[dict[str, Any]] = []
                for row_number, values in enumerate(iterator, start=2):
                    if all(value is None or value == "" for value in values):
                        continue
                    if len(values) != len(header):
                        raise WorkflowInputError(
                            f"运营工作表 {sheet_name} 第 {row_number} 行列数不正确"
                        )
                    if any(
                        isinstance(value, str) and value.startswith("=")
                        for value in values
                    ):
                        raise WorkflowInputError(
                            f"运营工作表 {sheet_name} 第 {row_number} 行不允许公式"
                        )
                    records.append(dict(zip(header, values, strict=True)))
                result[sheet_name] = records
            return result
        finally:
            workbook.close()

    def _select_logistics(
        self,
        rows: list[dict[str, Any]],
        *,
        style_code: str,
        shop_id: str | None,
        freight_templates: list[dict[str, object]],
    ) -> LogisticsProfile:
        """按款式编码匹配物流行并解析运费模板 ID。"""
        style_matches = [
            row for row in rows if self._text(row, "款式编码") == style_code
        ]
        has_shop_column = any("店铺ID" in row for row in rows)
        if has_shop_column:
            if not shop_id:
                raise WorkflowInputError("多店铺运营配置需要任务 shop_id")
            exact = [row for row in style_matches if self._text(row, "店铺ID") == shop_id]
            matches = exact or [
                row for row in style_matches if self._text(row, "店铺ID") == "*"
            ]
        else:
            matches = style_matches
        if len(matches) == 0:
            raise WorkflowInputError(f'运营物流配置无款式“{style_code}”的匹配行')
        if len(matches) > 1:
            raise WorkflowInputError(f'运营物流配置存在多个款式“{style_code}”的匹配行')
        template_name = self._text(matches[0], "运费模板名称")
        if not template_name:
            raise WorkflowInputError("运营物流配置的运费模板名称不能为空")
        template_id = next(
            (
                int(str(t["id"]))
                for t in freight_templates
                if str(t.get("name", "")).strip() == template_name
            ),
            None,
        )
        if template_id is None:
            available = [str(t.get("name", "")) for t in freight_templates]
            raise WorkflowInputError(
                f'运费模板"{template_name}"未在账号中找到，'
                f"可用模板：{', '.join(available) or '（无）'}"
            )
        try:
            return LogisticsProfile(
                style_code=style_code,
                shop_id=shop_id,
                freight_template_name=template_name,
                freight_template_id=template_id,
            )
        except ValidationError as exc:
            raise WorkflowInputError(f"运营物流配置不合法：{exc}") from exc

    def _select_pricing(
        self,
        rows: list[dict[str, Any]],
        *,
        style_code: str,
        category_id: int,
    ) -> QuantityPricingRule | None:
        """按款式编码匹配数量报价阶梯；无匹配行时返回 None（规格报价）。"""
        candidates = [
            row for row in rows if self._text(row, "款式编码") == style_code
        ]
        if not candidates:
            return None
        try:
            ranges = sorted(
                (
                    QuantityPriceRange(
                        begin_amount=int(row["起订量"]),
                        unit_price=Decimal(str(row["单价"])),
                    )
                    for row in candidates
                ),
                key=lambda r: r.begin_amount,
            )
        except (ValidationError, TypeError, InvalidOperation, ValueError) as exc:
            raise WorkflowInputError(f"数量报价区间不合法：{exc}") from exc
        begin_amounts = [r.begin_amount for r in ranges]
        if len(set(begin_amounts)) != len(begin_amounts):
            raise WorkflowInputError("数量报价 起订量 不能重复")
        if any(
            cur.unit_price > prev.unit_price
            for prev, cur in zip(ranges, ranges[1:], strict=False)
        ):
            raise WorkflowInputError("数量增加时单价不能上升")
        canonical = json.dumps(
            [(r.begin_amount, str(r.unit_price)) for r in ranges], sort_keys=True
        )
        rule_id = "AUTO-" + hashlib.sha256(style_code.encode()).hexdigest()[:8].upper()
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
