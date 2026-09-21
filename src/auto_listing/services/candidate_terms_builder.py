"""候选词构建服务。

从标准化的标题证据中构建统一的候选词表（candidate_terms）。
这是关键词规划的输入。
"""

from __future__ import annotations


from typing import Any

from pydantic import BaseModel, Field

from auto_listing.services.keyword_parser_service import KeywordParserService
from auto_listing.services.title_evidence_normalizer import (
    EvidenceSource,
    NormalizedTitleEvidenceSet,
    TitleEvidence,
)


class CandidateTerm(BaseModel):
    """单个候选词。"""

    term: str = Field(description="候选词文本")
    frequency: int = Field(description="出现频次")
    avg_score: float = Field(description="平均质量评分")
    sources: list[str] = Field(description="来源列表")
    evidence_ids: list[str] = Field(description="关联的证据 ID 列表")


class CandidateTermsTable(BaseModel):
    """候选词表。

    这是关键词规划的输入。
    """

    terms: list[CandidateTerm] = Field(description="候选词列表")
    total_terms: int = Field(description="总候选词数")
    source_coverage: dict[str, int] = Field(
        description="各来源覆盖的候选词数"
    )


class CandidateTermsBuilder:
    """候选词构建器。

    从标准化证据中提取候选词，去重合并，构建统一候选词表。
    """

    def __init__(self, keyword_parser: KeywordParserService | None = None):
        """初始化构建器。

        Args:
            keyword_parser: 关键词解析服务（用于从标题中提取关键词）
        """
        self.keyword_parser = keyword_parser or KeywordParserService()

    @staticmethod
    def _parse_title_terms(
        parser: KeywordParserService,
        titles: list[str],
        product_name: str | None,
    ) -> list[str]:
        """调用当前解析契约，并展开所有可用关键词分组。"""
        parsed = parser.parse_keywords(
            product_info=product_name or "",
            current_title="",
            task_type="candidate_terms",
            clean_titles=titles,
        )
        groups = parsed.keyword_groups
        terms = [
            *groups.core_keywords,
            *groups.auxiliary_category_words,
            *groups.long_tail_keywords,
            *groups.attribute_words,
            *groups.positioning_words,
            *groups.context_words.audience_words,
            *groups.context_words.season_words,
            *groups.context_words.scenario_words,
            *groups.description_words,
            *groups.selling_point_words,
        ]
        return list(dict.fromkeys(term.strip() for term in terms if term.strip()))

    def build_from_evidences(
        self,
        evidence_set: NormalizedTitleEvidenceSet,
        product_name: str | None = None,
    ) -> CandidateTermsTable:
        """从证据集构建候选词表。

        流程：
        1. 将完整标题证据按来源分组
        2. 使用 LLM 从标题中解析关键词
        3. 合并 SYCM 和 Suggest 的关键词（已经是词级别）
        4. 去重、合并、计算频次和评分
        5. 生成候选词表

        Args:
            evidence_set: 标准化证据集
            product_name: 产品名称（可选）

        Returns:
            CandidateTermsTable: 候选词表
        """
        # Step 1: 按来源分组
        peer_titles = []
        image_titles = []
        sycm_keywords = []
        suggest_keywords = []

        for evidence in evidence_set.evidences:
            if evidence.source == EvidenceSource.PEER_TITLE:
                peer_titles.append(evidence)
            elif evidence.source == EvidenceSource.IMAGE_SEARCH:
                image_titles.append(evidence)
            elif evidence.source == EvidenceSource.SYCM:
                sycm_keywords.append(evidence)
            elif evidence.source == EvidenceSource.SUGGEST:
                suggest_keywords.append(evidence)

        # Step 2: 从完整标题中解析关键词（使用 LLM）
        extracted_terms: list[tuple[str, TitleEvidence, float]] = []

        # 解析同行标题
        if peer_titles:
            peer_texts = [e.title_text for e in peer_titles]
            parsed_terms = self._parse_title_terms(
                self.keyword_parser, peer_texts, product_name
            )
            for keyword in parsed_terms:
                # 找到对应的 evidence
                for evidence in peer_titles:
                    if keyword in evidence.title_text:
                        extracted_terms.append(
                            (keyword, evidence, evidence.score or 1.0)
                        )
                        break

        # 解析图搜标题
        if image_titles:
            image_texts = [e.title_text for e in image_titles]
            parsed_terms = self._parse_title_terms(
                self.keyword_parser, image_texts, product_name
            )
            for keyword in parsed_terms:
                for evidence in image_titles:
                    if keyword in evidence.title_text:
                        extracted_terms.append(
                            (keyword, evidence, evidence.score or 1.0)
                        )
                        break

        # Step 3: SYCM 和 Suggest 已经是关键词级别，直接使用
        for evidence in sycm_keywords:
            extracted_terms.append(
                (evidence.title_text, evidence, evidence.score or 1.0)
            )

        for evidence in suggest_keywords:
            extracted_terms.append(
                (evidence.title_text, evidence, evidence.score or 1.0)
            )

        # Step 4: 去重合并
        term_data: dict[str, dict[str, Any]] = {}

        for term, evidence, confidence in extracted_terms:
            if term not in term_data:
                term_data[term] = {
                    "frequency": 0,
                    "scores": [],
                    "sources": set(),
                    "evidence_ids": [],
                }

            term_data[term]["frequency"] += 1
            term_data[term]["scores"].append(confidence)
            term_data[term]["sources"].add(evidence.source.value)
            term_data[term]["evidence_ids"].append(evidence.evidence_id)

        # Step 5: 构建候选词表
        candidate_terms = []

        for term, data in term_data.items():
            avg_score = sum(data["scores"]) / len(data["scores"])

            candidate_terms.append(
                CandidateTerm(
                    term=term,
                    frequency=data["frequency"],
                    avg_score=avg_score,
                    sources=list(data["sources"]),
                    evidence_ids=data["evidence_ids"],
                )
            )

        # 按频次和评分排序
        candidate_terms.sort(
            key=lambda x: (x.frequency, x.avg_score), reverse=True
        )

        # 统计来源覆盖
        source_coverage: dict[str, int] = {}
        for candidate_term in candidate_terms:
            for source in candidate_term.sources:
                source_coverage[source] = source_coverage.get(source, 0) + 1

        return CandidateTermsTable(
            terms=candidate_terms,
            total_terms=len(candidate_terms),
            source_coverage=source_coverage,
        )

    def filter_by_min_frequency(
        self, table: CandidateTermsTable, min_frequency: int = 2
    ) -> CandidateTermsTable:
        """过滤低频候选词。

        Args:
            table: 原始候选词表
            min_frequency: 最小频次

        Returns:
            过滤后的候选词表
        """
        filtered_terms = [
            term for term in table.terms if term.frequency >= min_frequency
        ]

        # 重新计算来源覆盖
        source_coverage: dict[str, int] = {}
        for term in filtered_terms:
            for source in term.sources:
                source_coverage[source] = source_coverage.get(source, 0) + 1

        return CandidateTermsTable(
            terms=filtered_terms,
            total_terms=len(filtered_terms),
            source_coverage=source_coverage,
        )

    def filter_by_min_score(
        self, table: CandidateTermsTable, min_score: float = 0.3
    ) -> CandidateTermsTable:
        """过滤低质量候选词。

        Args:
            table: 原始候选词表
            min_score: 最小评分

        Returns:
            过滤后的候选词表
        """
        filtered_terms = [
            term for term in table.terms if term.avg_score >= min_score
        ]

        source_coverage: dict[str, int] = {}
        for term in filtered_terms:
            for source in term.sources:
                source_coverage[source] = source_coverage.get(source, 0) + 1

        return CandidateTermsTable(
            terms=filtered_terms,
            total_terms=len(filtered_terms),
            source_coverage=source_coverage,
        )
