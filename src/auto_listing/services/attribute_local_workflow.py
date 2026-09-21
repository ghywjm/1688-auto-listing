"""AttributeSubgraph 的本地事实采集和初始 Resolver 编排。"""

from __future__ import annotations

from auto_listing.application.ports import JushuitanFactsGateway
from auto_listing.domain.attribute_facts import (
    NormalizedPeerEvidence,
    PeerAttributeCandidate,
)
from auto_listing.domain.attribute_resolution import AttributeResolution
from auto_listing.domain.dynamic_schema import DynamicSchemaResolution
from auto_listing.services.attribute_fact_resolver import InitialAttributeResolver
from auto_listing.services.category_service import CategoryService
from auto_listing.services.schema_service import parse_schema
from auto_listing.services.peer_attribute_normalizer import PeerAttributeNormalizer
from auto_listing.services.dynamic_schema_subgraph import DynamicSchemaSubgraph


class AttributeLocalWorkflow:
    """直接编排 CategoryService、JST typed facts 和初始属性 Resolver。"""

    def __init__(
        self,
        category_service: CategoryService,
        jushuitan_gateway: JushuitanFactsGateway | None = None,
        resolver: InitialAttributeResolver | None = None,
        peer_normalizer: PeerAttributeNormalizer | None = None,
        dynamic_schema_subgraph: DynamicSchemaSubgraph | None = None,
    ) -> None:
        """保存本地属性子图的确定性依赖。"""
        self.category_service = category_service
        self.jushuitan_gateway = jushuitan_gateway
        self.resolver = resolver or InitialAttributeResolver()
        self.peer_normalizer = peer_normalizer or PeerAttributeNormalizer()
        self.dynamic_schema_subgraph = dynamic_schema_subgraph or DynamicSchemaSubgraph(
            category_service
        )

    def resolve(
        self,
        product_name: str,
        category_id: int,
        *,
        peer_candidates: list[PeerAttributeCandidate] | None = None,
        peer_data: object | None = None,
        schema_data_bodies: list[dict[str, object]] | None = None,
    ) -> AttributeResolution:
        """解析类目和 Schema，并按事实优先级生成初始普通属性值。"""
        normalized_name = product_name.strip()
        if not normalized_name:
            raise ValueError("商品名称不能为空")
        category, raw_schema = self.category_service.get_schema_for_category(category_id)
        dynamic_schema: DynamicSchemaResolution | None = None
        if schema_data_bodies:
            dynamic_schema = self.dynamic_schema_subgraph.resolve(
                category.category_id,
                category.scene,
                raw_schema,
                schema_data_bodies,
            )
            schema = dynamic_schema.normalized_schema
        else:
            schema = parse_schema(
                raw_schema,
                category_id=category.category_id,
                scene=category.scene,
            )
        facts = (
            self.jushuitan_gateway.query_product_facts(normalized_name, exact_match=True)
            if self.jushuitan_gateway is not None
            else None
        )
        peer_evidence: NormalizedPeerEvidence | None = None
        if peer_data is not None:
            peer_evidence = self.peer_normalizer.normalize(peer_data)
            peer_candidates = peer_evidence.candidates
        item_values = self.resolver.resolve_item_properties(
            schema,
            facts,
            peer_candidates,
        )
        return AttributeResolution(
            product_name=normalized_name,
            category=category,
            normalized_schema=schema,
            jushuitan_facts=facts,
            peer_evidence=peer_evidence,
            item_values=item_values,
        )
