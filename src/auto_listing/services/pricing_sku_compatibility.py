"""统一校验草稿报价模式、数量阶梯和真实 SKU 的兼容关系。"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

from auto_listing.domain.draft import DraftPricingMode, ProductDraft
from auto_listing.domain.errors import DraftValidationError


class PricingSkuCompatibilityProtocol:
    """在 DraftAssembly 与 PayloadWorkflow 之间共享同一价格契约。"""

    def validate(self, draft: ProductDraft, *, require_skus: bool = False) -> None:
        """校验报价模式、SKU 数量和价格字段，失败时阻止生成发布参数。"""
        issues: list[str] = []
        if require_skus and not draft.skus:
            issues.append("报价协议要求至少一个真实 SKU")

        if draft.pricing.mode is DraftPricingMode.QUANTITY:
            self._validate_quantity(draft, issues)
        else:
            self._validate_specification(draft, issues)

        if issues:
            raise DraftValidationError(issues)

    @staticmethod
    def _validate_quantity(draft: ProductDraft, issues: list[str]) -> None:
        """校验数量报价的非空阶梯、递增起订量和不升价规则。"""
        ranges = draft.pricing.quantity_ranges
        if not ranges:
            issues.append("数量报价必须包含至少一档价格")
            return
        previous_amount = 0
        previous_price: Decimal | None = None
        for item in ranges:
            if item.begin_amount <= previous_amount:
                issues.append("数量报价起订量必须严格递增")
            if previous_price is not None and item.unit_price > previous_price:
                issues.append("数量增加时单价不能上升")
            previous_amount = item.begin_amount
            previous_price = item.unit_price
        if any(sku.stock is None for sku in draft.skus):
            issues.append("数量报价 SKU 必须包含库存")

    @staticmethod
    def _validate_specification(draft: ProductDraft, issues: list[str]) -> None:
        """校验规格报价下每个真实 SKU 都有正数价格。"""
        for sku in draft.skus:
            if sku.price in (None, ""):
                issues.append(f"规格报价 SKU {sku.sku_code or sku.sku_id} 缺少价格")
                continue
            try:
                price = Decimal(str(sku.price))
            except (InvalidOperation, ValueError):
                issues.append(f"规格报价 SKU {sku.sku_code or sku.sku_id} 价格不合法")
                continue
            if not price.is_finite() or price <= 0:
                issues.append(f"规格报价 SKU {sku.sku_code or sku.sku_id} 价格必须大于零")
