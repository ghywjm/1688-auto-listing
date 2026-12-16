"""将聚水潭原始 SKU 查询转换为属性工作流 typed facts。"""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal, InvalidOperation

from auto_listing.domain.attribute_facts import (
    JushuitanProductFacts,
    JushuitanSkuFact,
)


class JushuitanFactService:
    """解析聚水潭商品查询结果，不改变远程客户端职责。"""

    def parse_product_facts(
        self,
        product_name: str,
        raw_result: Mapping[str, object],
    ) -> JushuitanProductFacts:
        """把 ``data.datas`` 解析为严格的商品事实。"""
        normalized_name = product_name.strip()
        if not normalized_name:
            raise ValueError("商品名称不能为空")
        raw_datas = raw_result.get("datas")
        if not isinstance(raw_datas, list):
            raise ValueError("聚水潭结果缺少 datas 数组")

        skus: list[JushuitanSkuFact] = []
        for index, raw_item in enumerate(raw_datas):
            if not isinstance(raw_item, Mapping):
                raise ValueError(f"聚水潭第 {index + 1} 条 SKU 不是对象")
            skus.append(self._parse_sku(raw_item, index))
        if not skus:
            raise ValueError("聚水潭未返回任何真实 SKU")

        raw_category = raw_result.get("category_id") or raw_result.get("categoryId")
        category_id = self._positive_int(raw_category)
        codes = {sku.product_code for sku in skus if sku.product_code}
        if len(codes) > 1:
            raise ValueError("聚水潭查询返回多个商品货号，不能混合生成 SKU")
        raw_product_code = (
            raw_result.get("product_code") or raw_result.get("i_id") or next(iter(codes), "")
        )
        product_code = str(raw_product_code).strip() if raw_product_code else ""
        return JushuitanProductFacts(
            product_name=normalized_name,
            product_code=product_code,
            category_id=category_id,
            skus=skus,
            attributes=self._product_attributes(raw_result, raw_datas),
        )

    def _parse_sku(
        self,
        raw_item: Mapping[str, object],
        index: int,
    ) -> JushuitanSkuFact:
        """解析一条 SKU，并对数值字段执行显式收窄。"""
        sku_id = self._required_text(raw_item, ("sku_id", "skuId"), index, "sku_id")
        sku_code = self._required_text(
            raw_item,
            ("sku_code", "skuCode", "sku_id", "skuId"),
            index,
            "sku_code",
        )
        attributes = self._parse_attributes(raw_item.get("attributes"))
        return JushuitanSkuFact(
            sku_id=sku_id,
            sku_code=sku_code,
            barcode=self._text(raw_item, "sku_codes", "barcode").split(",")[0].strip(),
            properties_value=self._text(raw_item, "properties_value", "propertiesValue"),
            cost_price=self._decimal(raw_item, "cost_price", "costPrice", "cost"),
            purchase_price=self._decimal(raw_item, "purchase_price"),
            sale_price=self._decimal(
                raw_item, "sale_price", "salePrice", "base_price", "basic_sale_price", "price"
            ),
            stock=self._non_negative_int(raw_item.get("stock", raw_item.get("qty"))),
            weight_g=self._decimal(raw_item, "weight_g", "weight"),
            length_cm=self._decimal(raw_item, "length_cm", "l", "length"),
            width_cm=self._decimal(raw_item, "width_cm", "w", "width"),
            height_cm=self._decimal(raw_item, "height_cm", "h", "height"),
            volume=self._decimal(raw_item, "volume"),
            product_code=self._text(raw_item, "i_id", "product_code"),
            source_pic=self._text(raw_item, "source_pic", "pic", "image_url"),
            attributes=attributes,
        )

    @staticmethod
    def _required_text(
        raw_item: Mapping[str, object],
        keys: tuple[str, ...],
        index: int,
        field_name: str,
    ) -> str:
        """从多个兼容键读取必填文本。"""
        for key in keys:
            value = raw_item.get(key)
            if value is not None and str(value).strip():
                return str(value).strip()
        raise ValueError(f"聚水潭第 {index + 1} 条 SKU 缺少 {field_name}")

    @staticmethod
    def _text(raw_item: Mapping[str, object], *keys: str) -> str:
        """读取可选文本字段。"""
        for key in keys:
            value = raw_item.get(key)
            if value is not None and str(value).strip():
                return str(value).strip()
        return ""

    @staticmethod
    def _decimal(raw_item: Mapping[str, object], *keys: str) -> Decimal | None:
        """读取可选非负 Decimal 字段。"""
        for key in keys:
            value = raw_item.get(key)
            if value in (None, ""):
                continue
            try:
                parsed = Decimal(str(value))
            except (InvalidOperation, ValueError):
                raise ValueError(f"聚水潭字段 {key} 不是合法数字") from None
            if not parsed.is_finite() or parsed < 0:
                raise ValueError(f"聚水潭字段 {key} 不能为负数")
            return parsed
        return None

    @staticmethod
    def _product_attributes(raw, rows) -> dict[str, str]:
        aliases = {
            "计量单位": ("unit",),
            "箱装数量": ("box_qty", "box_quantity", "packing_qty", "carton_qty"),
            "贸易属性": ("trade_type", "trade_attribute", "trade_attr"),
            "产品上市时间": ("launch_time", "launch_date", "market_time"),
        }
        result = {}
        for label, keys in aliases.items():
            values = {
                str(obj[key]).strip()
                for obj in [raw, *rows]
                for key in keys
                if obj.get(key) not in (None, "")
            }
            if len(values) == 1:
                result[label] = values.pop()
        return result

    @staticmethod
    def _non_negative_int(value: object) -> int:
        """把库存值转换为非负整数，缺省值为零。"""
        if value in (None, ""):
            return 0
        try:
            parsed = int(str(value))
        except (TypeError, ValueError):
            raise ValueError("聚水潭库存不是合法整数") from None
        if parsed < 0:
            raise ValueError("聚水潭库存不能为负数")
        return parsed

    @staticmethod
    def _positive_int(value: object) -> int | None:
        """把可选类目 ID 转换为正整数。"""
        if value in (None, ""):
            return None
        try:
            parsed = int(str(value))
        except (TypeError, ValueError):
            return None
        return parsed if parsed > 0 else None

    @staticmethod
    def _parse_attributes(value: object) -> dict[str, str]:
        """解析可选的属性映射，拒绝嵌套对象污染 canonical facts。"""
        if value is None:
            return {}
        if not isinstance(value, Mapping):
            raise ValueError("聚水潭 attributes 必须是对象")
        return {
            str(key).strip(): str(item).strip()
            for key, item in value.items()
            if str(key).strip() and item not in (None, "")
        }
