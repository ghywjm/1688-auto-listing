"""标题证据标准化服务。

将多模态证据（同行标题、图搜、SYCM、Suggest）标准化为统一格式。
"""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field


class EvidenceSource(str, Enum):
    """证据来源类型。"""

    PEER_TITLE = "peer_title"  # 同行标题
    IMAGE_SEARCH = "image_search"  # 图片搜索
    SYCM = "sycm"  # 生意参谋
    SUGGEST = "suggest"  # OCR 搜索建议
    USER_INPUT = "user_input"  # 用户输入


class EvidenceProvenance(str, Enum):
    """证据溯源类型（对照 AgentSession）。"""

    USER_CONFIRMED = "USER_CONFIRMED"  # 用户确认
    SYSTEM_OF_RECORD = "SYSTEM_OF_RECORD"  # 系统记录（如 JST）
    DETERMINISTIC_DERIVATION = "DETERMINISTIC_DERIVATION"  # 确定性派生
    LLM_INFERENCE = "LLM_INFERENCE"  # LLM 推断


class TitleEvidence(BaseModel):
    """单条标题证据。"""

    evidence_id: str = Field(description="证据唯一 ID")
    source: EvidenceSource = Field(description="证据来源")
    provenance: EvidenceProvenance = Field(description="证据溯源类型")
    title_text: str = Field(description="标题文本")
    score: float | None = Field(default=None, description="质量评分 0-1")
    metadata: dict[str, object] = Field(
        default_factory=dict, description="元数据（如排名、热度）"
    )


class NormalizedTitleEvidenceSet(BaseModel):
    """标准化后的标题证据集。"""

    evidences: list[TitleEvidence] = Field(description="标准化的证据列表")
    total_count: int = Field(description="总证据数")
    sources_summary: dict[str, int] = Field(
        description="各来源的证据数量统计"
    )


class TitleEvidenceNormalizer:
    """标题证据标准化器。

    将多模态来源的标题证据标准化为统一格式。
    """

    def normalize_peer_titles(
        self, peer_titles: list[dict]
    ) -> list[TitleEvidence]:
        """标准化同行标题证据。

        Args:
            peer_titles: 同行标题列表
                [{"title": "标题文本", "rank": 1, ...}, ...]

        Returns:
            TitleEvidence 列表
        """
        evidences = []

        for i, peer in enumerate(peer_titles):
            title_text = peer.get("title", "")
            if not title_text:
                continue

            # 计算质量评分（基于排名）
            rank = peer.get("rank", i + 1)
            score = max(0.3, 1.0 - (rank - 1) * 0.05)  # 排名越高分数越高

            evidence = TitleEvidence(
                evidence_id=f"peer_{i:03d}",
                source=EvidenceSource.PEER_TITLE,
                provenance=EvidenceProvenance.SYSTEM_OF_RECORD,
                title_text=title_text,
                score=score,
                metadata={
                    "rank": rank,
                    "source_type": "1688_peer",
                },
            )
            evidences.append(evidence)

        return evidences

    def normalize_image_search_titles(
        self, image_titles: list[str]
    ) -> list[TitleEvidence]:
        """标准化图片搜索标题证据。

        Args:
            image_titles: 图搜返回的标题列表

        Returns:
            TitleEvidence 列表
        """
        evidences = []

        for i, title_text in enumerate(image_titles):
            if not title_text:
                continue

            # 图搜的质量评分略低（因为是视觉匹配，不一定语义完全一致）
            score = 0.7

            evidence = TitleEvidence(
                evidence_id=f"img_{i:03d}",
                source=EvidenceSource.IMAGE_SEARCH,
                provenance=EvidenceProvenance.DETERMINISTIC_DERIVATION,
                title_text=title_text,
                score=score,
                metadata={
                    "source_type": "image_search",
                    "index": i,
                },
            )
            evidences.append(evidence)

        return evidences

    def normalize_sycm_keywords(
        self, sycm_results: list[dict]
    ) -> list[TitleEvidence]:
        """标准化 SYCM 关键词证据。

        Args:
            sycm_results: SYCM 返回的关键词列表
                [{"term": "关键词", "search_popularity": 5000, ...}, ...]

        Returns:
            TitleEvidence 列表（每个关键词作为一条证据）
        """
        evidences = []

        for i, result in enumerate(sycm_results):
            term = result.get("term", "")
            if not term:
                continue

            # SYCM 的评分基于搜索热度
            popularity = result.get("search_popularity", 0)
            # 归一化：假设 10000 为满分
            score = min(1.0, popularity / 10000.0)

            evidence = TitleEvidence(
                evidence_id=f"sycm_{i:03d}",
                source=EvidenceSource.SYCM,
                provenance=EvidenceProvenance.SYSTEM_OF_RECORD,
                title_text=term,  # SYCM 返回的是关键词，不是完整标题
                score=score,
                metadata={
                    "search_popularity": popularity,
                    "category": result.get("category"),
                },
            )
            evidences.append(evidence)

        return evidences

    def normalize_suggest_keywords(
        self, suggestions: list[str]
    ) -> list[TitleEvidence]:
        """标准化 OCR Suggest 关键词证据。

        Args:
            suggestions: 搜索建议列表

        Returns:
            TitleEvidence 列表
        """
        evidences = []

        for i, suggestion in enumerate(suggestions):
            if not suggestion:
                continue

            # Suggest 的评分基于顺序（越靠前越相关）
            score = max(0.5, 1.0 - i * 0.05)

            evidence = TitleEvidence(
                evidence_id=f"suggest_{i:03d}",
                source=EvidenceSource.SUGGEST,
                provenance=EvidenceProvenance.DETERMINISTIC_DERIVATION,
                title_text=suggestion,
                score=score,
                metadata={
                    "rank": i + 1,
                    "source_type": "ocr_suggest",
                },
            )
            evidences.append(evidence)

        return evidences

    def normalize_all(
        self,
        peer_titles: list[dict] | None = None,
        image_titles: list[str] | None = None,
        sycm_results: list[dict] | None = None,
        suggestions: list[str] | None = None,
    ) -> NormalizedTitleEvidenceSet:
        """标准化所有来源的证据。

        Args:
            peer_titles: 同行标题
            image_titles: 图搜标题
            sycm_results: SYCM 关键词
            suggestions: OCR 建议

        Returns:
            NormalizedTitleEvidenceSet: 标准化证据集
        """
        all_evidences: list[TitleEvidence] = []

        # 标准化各来源
        if peer_titles:
            all_evidences.extend(self.normalize_peer_titles(peer_titles))

        if image_titles:
            all_evidences.extend(self.normalize_image_search_titles(image_titles))

        if sycm_results:
            all_evidences.extend(self.normalize_sycm_keywords(sycm_results))

        if suggestions:
            all_evidences.extend(self.normalize_suggest_keywords(suggestions))

        # 统计各来源数量
        sources_summary: dict[str, int] = {}
        for evidence in all_evidences:
            source_key = evidence.source.value
            sources_summary[source_key] = sources_summary.get(source_key, 0) + 1

        return NormalizedTitleEvidenceSet(
            evidences=all_evidences,
            total_count=len(all_evidences),
            sources_summary=sources_summary,
        )
