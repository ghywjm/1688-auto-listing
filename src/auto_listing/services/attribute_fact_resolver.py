"""属性初始值确定性解析器。"""

from __future__ import annotations

from collections.abc import Mapping

from auto_listing.domain.attribute_facts import (
    JushuitanProductFacts,
    PeerAttributeCandidate,
    ResolvedAttributeValue,
)
from auto_listing.domain.marketplace import NormalizedSchema, SchemaProperty


class ListingPolicyConfig:
    """保存 Phase 3 的版本化固定策略字段。"""

    def __init__(
        self,
        fixed_values: Mapping[str, str] | None = None,
        *,
        version: str = "phase3-v1",
    ) -> None:
        """保存固定策略和策略版本。"""
        self.fixed_values = {
            str(key).strip(): str(value).strip()
            for key, value in (fixed_values or {}).items()
            if str(key).strip() and str(value).strip()
        }
        self.version = version


class InitialAttributeResolver:
    """按固定策略、JST 商品事实、同行候选的优先级解析 Schema 属性。"""

    def __init__(self, policy: ListingPolicyConfig | None = None) -> None:
        """保存可替换的固定策略。"""
        self.policy = policy or ListingPolicyConfig()

    def resolve_item_properties(
        self,
        schema: NormalizedSchema,
        facts: JushuitanProductFacts | None,
        peer_candidates: list[PeerAttributeCandidate] | None = None,
    ) -> dict[str, ResolvedAttributeValue]:
        """按 Schema name/label 解析普通属性最终候选。"""
        peers = self._index_peers(peer_candidates or [])
        result: dict[str, ResolvedAttributeValue] = {}
        for prop in schema.item_properties:
            resolved = self._resolve_property(prop, facts, peers)
            if resolved is not None:
                result[prop.name] = resolved
        return result

    def _resolve_property(
        self,
        prop: SchemaProperty,
        facts: JushuitanProductFacts | None,
        peers: dict[str, list[PeerAttributeCandidate]],
    ) -> ResolvedAttributeValue | None:
        """解析单个属性并按实时 Schema 选项反查 value。"""
        keys = (prop.name, prop.label)
        fixed_text = self._first_value(self.policy.fixed_values, keys)
        if fixed_text:
            return self._build_value(prop, fixed_text, "fixed")

        jst_text = self._jst_value(facts, keys)
        if jst_text:
            return self._build_value(prop, jst_text, "jushuitan")

        peer = self._best_peer(peers, keys)
        if peer is not None:
            return self._build_value(prop, peer.value_text, "peer")
        return None

    @staticmethod
    def _index_peers(
        candidates: list[PeerAttributeCandidate],
    ) -> dict[str, list[PeerAttributeCandidate]]:
        """按属性名称和展示标签建立同行候选索引。"""
        index: dict[str, list[PeerAttributeCandidate]] = {}
        for candidate in candidates:
            index.setdefault(candidate.property_name, []).append(candidate)
        return index

    @staticmethod
    def _first_value(values: Mapping[str, str], keys: tuple[str, ...]) -> str:
        """从多个字段身份中读取第一个非空值。"""
        for key in keys:
            value = values.get(key)
            if value:
                return value
        return ""

    @staticmethod
    def _jst_value(
        facts: JushuitanProductFacts | None,
        keys: tuple[str, ...],
    ) -> str:
        """从真实 SKU 的属性映射中读取一致值。"""
        if facts is None:
            return ""
        values = {
            sku.attributes[key]
            for sku in facts.skus
            for key in keys
            if key in sku.attributes and sku.attributes[key]
        }
        return values.pop() if len(values) == 1 else ""

    @staticmethod
    def _best_peer(
        peers: dict[str, list[PeerAttributeCandidate]],
        keys: tuple[str, ...],
    ) -> PeerAttributeCandidate | None:
        """按同行数、原始行数和文本稳定顺序选出最高候选。"""
        candidates = [candidate for key in keys for candidate in peers.get(key, [])]
        if not candidates:
            return None
        return sorted(
            candidates,
            key=lambda candidate: (
                -candidate.occurrence_count,
                -candidate.attribute_row_count,
                candidate.value_text,
            ),
        )[0]

    @staticmethod
    def _build_value(
        prop: SchemaProperty,
        text: str,
        source: str,
    ) -> ResolvedAttributeValue | None:
        """将文本反查为官方选项值或允许的自定义值。"""
        normalized = text.strip()
        if not normalized:
            return None
        option = next((item for item in prop.options if item.text == normalized), None)
        if option is not None:
            value = option.value
        elif prop.customizable or not prop.options:
            value = normalized
        else:
            return None
        return ResolvedAttributeValue(
            property_name=prop.name,
            value_text=normalized,
            value=value,
            source=source,
        )
