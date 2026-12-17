"""把聚水潭客户端适配为属性本地化使用的 typed facts 端口。"""

from __future__ import annotations

from auto_listing.adapters.jushuitan_client import JushuitanClient
from auto_listing.domain.attribute_facts import JushuitanProductFacts
from auto_listing.services.jushuitan_fact_service import JushuitanFactService


class JushuitanFactsGatewayAdapter:
    """直接复用 JushuitanClient，不经过本项目 HTTP 路由。"""

    def __init__(
        self,
        client: JushuitanClient,
        fact_service: JushuitanFactService | None = None,
    ) -> None:
        """保存客户端和可替换的事实解析器。"""
        self.client = client
        self.fact_service = fact_service or JushuitanFactService()

    def query_product_facts(
        self,
        product_name: str,
        *,
        exact_match: bool = True,
        sku_colors: list[str] | None = None,
        sku_codes: list[str] | None = None,
    ) -> JushuitanProductFacts:
        """查询商品并立即转换为严格 typed facts。"""
        if sku_codes:
            return self.fact_service.parse_product_facts(
                product_name, self.client.query_skus_by_codes(sku_codes),
                sku_colors=sku_colors, sku_codes=sku_codes,
            )
        query = {"by_style": True} if sku_colors else {"exact_match": exact_match}
        raw_result = self.client.query_skus_by_name(product_name, **query)
        rows = list(raw_result.get("datas", []))
        page = 1
        seen_pages = set()
        while raw_result.get("has_next") is True or len(raw_result.get("datas", [])) == 100:
            signature = tuple(str(r.get("sku_id")) for r in raw_result["datas"])
            if signature in seen_pages or page >= 1000:
                raise ValueError("聚水潭分页重复或超出预算，拒绝使用不完整 SKU 集合")
            seen_pages.add(signature)
            page += 1
            raw_result = self.client.query_skus_by_name(
                product_name, **query, page_index=page, page_size=100
            )
            rows.extend(raw_result.get("datas", []))
        raw_result = {**raw_result, "datas": rows}
        return self.fact_service.parse_product_facts(product_name, raw_result, sku_colors=sku_colors)
