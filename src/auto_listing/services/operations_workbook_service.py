"""严格读取、校验并确定性匹配运营 Excel profile。"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from openpyxl import load_workbook
from pydantic import ValidationError

from auto_listing.domain.errors import WorkflowInputError
from auto_listing.domain.operations import (
    CommonDefaults,
    EffectiveOperationsProfile,
    LogisticsProfile,
    QuantityPriceRange,
    QuantityPricingRule,
)

PRICING_COLUMNS = (
    "rule_id",
    "enabled",
    "priority",
    "category_id",
    "style_code",
    "begin_amount",
    "unit_price",
    "currency",
    "rule_version",
)
LOGISTICS_COLUMNS = (
    "profile_id",
    "category_id",
    "style_code",
    "send_address_id",
    "freight_type",
    "freight_template_id",
    "freight_template_name",
    "enabled",
)
COMMON_COLUMNS = (
    "profile_id",
    "cbu_unit",
    "minimum_order",
    "online_trade",
    "inventory_reduce",
    "supply_type",
    "upshelf_time",
)
SHEET_COLUMNS = {
    "pricing_rules": PRICING_COLUMNS,
    "logistics_profiles": LOGISTICS_COLUMNS,
    "common_defaults": COMMON_COLUMNS,
}


class OperationsProfileResolver:
    """从固定三表工作簿中解析并选择唯一有效 profile。"""

    def resolve(
        self,
        workbook_path: Path,
        *,
        category_id: int,
        style_codes: set[str],
        explicit_profile_id: str | None,
    ) -> EffectiveOperationsProfile:
        """按显式 profile 或类目与单一款式编码确定性匹配配置。"""
        path = workbook_path.resolve()
        if not path.is_file():
            raise WorkflowInputError(f"运营工作簿不存在：{workbook_path}")
        rows = self._read_rows(path)
        logistics = self._select_logistics(
            rows["logistics_profiles"],
            category_id=category_id,
            style_codes={value.strip() for value in style_codes if value.strip()},
            explicit_profile_id=(explicit_profile_id or "").strip() or None,
        )
        pricing = self._select_pricing(
            rows["pricing_rules"],
            category_id=logistics.category_id,
            style_code=logistics.style_code,
        )
        common = self._select_common(rows["common_defaults"], logistics.profile_id)
        return EffectiveOperationsProfile(
            profile_id=logistics.profile_id,
            pricing=pricing,
            logistics=logistics,
            common=common,
            source_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        )

    def _read_rows(self, path: Path) -> dict[str, list[dict[str, Any]]]:
        """读取固定工作表并拒绝未知表、未知列、缺列和公式。"""
        try:
            workbook = load_workbook(path, read_only=True, data_only=False)
        except Exception as exc:
            raise WorkflowInputError("运营工作簿不是可读取的 xlsx 文件") from exc
        try:
            if set(workbook.sheetnames) != set(SHEET_COLUMNS):
                raise WorkflowInputError(
                    "运营工作簿必须且只能包含 pricing_rules、logistics_profiles、common_defaults"
                )
            result: dict[str, list[dict[str, Any]]] = {}
            for sheet_name, expected_columns in SHEET_COLUMNS.items():
                worksheet = workbook[sheet_name]
                iterator = worksheet.iter_rows(values_only=True)
                try:
                    header = tuple(next(iterator))
                except StopIteration as exc:
                    raise WorkflowInputError(f"运营工作表 {sheet_name} 缺少表头") from exc
                if header != expected_columns:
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
        category_id: int,
        style_codes: set[str],
        explicit_profile_id: str | None,
    ) -> LogisticsProfile:
        """选择唯一启用的物流 profile。"""
        enabled = [row for row in rows if self._require_bool(row, "enabled")]
        if explicit_profile_id is not None:
            matches = [
                row for row in enabled if self._text(row, "profile_id") == explicit_profile_id
            ]
        else:
            if len(style_codes) != 1:
                raise WorkflowInputError("SKU 存在多个或缺少 style_code，必须显式指定运营 profile")
            style_code = next(iter(style_codes))
            matches = [
                row
                for row in enabled
                if row.get("category_id") == category_id
                and self._text(row, "style_code") == style_code
            ]
        if len(matches) != 1:
            raise WorkflowInputError("运营物流 profile 无匹配或存在多个匹配")
        try:
            profile = LogisticsProfile.model_validate(
                {key: value for key, value in matches[0].items() if key != "enabled"}
            )
        except ValidationError as exc:
            raise WorkflowInputError(f"运营物流 profile 不合法：{exc}") from exc
        if profile.category_id != category_id:
            raise WorkflowInputError("显式运营 profile 与商品类目不一致")
        return profile

    def _select_pricing(
        self,
        rows: list[dict[str, Any]],
        *,
        category_id: int,
        style_code: str,
    ) -> QuantityPricingRule:
        """按优先级选择唯一数量报价规则并校验阶梯单调性。"""
        candidates = [
            row
            for row in rows
            if self._require_bool(row, "enabled")
            and row.get("category_id") == category_id
            and self._text(row, "style_code") == style_code
        ]
        if not candidates:
            raise WorkflowInputError("运营数量报价规则无匹配")
        grouped: dict[str, list[dict[str, Any]]] = {}
        for row in candidates:
            grouped.setdefault(self._text(row, "rule_id"), []).append(row)
        priorities: dict[str, int] = {}
        for rule_id, group in grouped.items():
            values = {self._require_int(row, "priority") for row in group}
            if len(values) != 1:
                raise WorkflowInputError(f"数量报价规则 {rule_id} 的 priority 不一致")
            priorities[rule_id] = next(iter(values))
        best_priority = min(priorities.values())
        best_rule_ids = [
            rule_id for rule_id, priority in priorities.items() if priority == best_priority
        ]
        if len(best_rule_ids) != 1:
            raise WorkflowInputError("同优先级存在多个数量报价规则")
        rule_id = best_rule_ids[0]
        group = grouped[rule_id]
        self._require_same(group, ("category_id", "style_code", "currency", "rule_version"))
        try:
            ranges = sorted(
                (
                    QuantityPriceRange.model_validate(
                        {
                            "begin_amount": row.get("begin_amount"),
                            "unit_price": row.get("unit_price"),
                        }
                    )
                    for row in group
                ),
                key=lambda item: item.begin_amount,
            )
        except (ValidationError, TypeError) as exc:
            raise WorkflowInputError(f"数量报价区间不合法：{exc}") from exc
        begin_amounts = [item.begin_amount for item in ranges]
        if len(set(begin_amounts)) != len(begin_amounts):
            raise WorkflowInputError("数量报价 begin_amount 不能重复")
        if any(
            current.unit_price > previous.unit_price
            for previous, current in zip(ranges, ranges[1:], strict=False)
        ):
            raise WorkflowInputError("数量增加时单价不能上升")
        first = group[0]
        try:
            return QuantityPricingRule.model_validate(
                {
                    "rule_id": rule_id,
                    "priority": best_priority,
                    "category_id": category_id,
                    "style_code": style_code,
                    "currency": first.get("currency"),
                    "rule_version": first.get("rule_version"),
                    "ranges": ranges,
                }
            )
        except ValidationError as exc:
            raise WorkflowInputError(f"数量报价规则不合法：{exc}") from exc

    def _select_common(
        self,
        rows: list[dict[str, Any]],
        profile_id: str,
    ) -> CommonDefaults:
        """选择与物流 profile 一一对应的通用默认值。"""
        matches = [row for row in rows if self._text(row, "profile_id") == profile_id]
        if len(matches) != 1:
            raise WorkflowInputError("通用默认值无匹配或存在多个匹配")
        try:
            return CommonDefaults.model_validate(matches[0])
        except ValidationError as exc:
            raise WorkflowInputError(f"通用默认值不合法：{exc}") from exc

    @staticmethod
    def _text(row: dict[str, Any], key: str) -> str:
        """读取并清理必需文本字段。"""
        value = row.get(key)
        return value.strip() if isinstance(value, str) else ""

    @staticmethod
    def _require_bool(row: dict[str, Any], key: str) -> bool:
        """读取严格布尔字段并拒绝数字或文本替代。"""
        value = row.get(key)
        if not isinstance(value, bool):
            raise WorkflowInputError(f"运营字段 {key} 必须是布尔值")
        return value

    @staticmethod
    def _require_int(row: dict[str, Any], key: str) -> int:
        """读取严格整数字段并排除布尔值。"""
        value = row.get(key)
        if not isinstance(value, int) or isinstance(value, bool):
            raise WorkflowInputError(f"运营字段 {key} 必须是整数")
        return value

    @staticmethod
    def _require_same(
        rows: Iterable[dict[str, Any]],
        keys: tuple[str, ...],
    ) -> None:
        """校验同一规则的共享元数据完全一致。"""
        values = list(rows)
        for key in keys:
            if len({row.get(key) for row in values}) != 1:
                raise WorkflowInputError(f"同一数量报价规则的 {key} 必须一致")
