"""关键词来源采集服务。

从多个外部数据源采集原始标题和关键词数据。

设计原则：
1. 信任 LLM 的分类结果，LLM 说放哪就放哪
2. 不做额外的重新分类、打分等处理
3. 直接将 LLM 解析结果填充到 KeywordPool 对应字段
4. SYCM 和 Suggest 使用简单规则分类

流程：
1. 图片搜索 → LLM 解析 → 按 LLM 分类直接填充
2. 提取核心种子词（商品名 + LLM 解析的核心词）
3. 用种子词查询 SYCM → P1 级别作为核心词，其他作为属性词
4. 用种子词查询 Suggest → 全部作为长尾词
5. 去重后返回 KeywordPool
"""

from __future__ import annotations

import asyncio
import re

from pydantic import BaseModel, Field

from auto_listing.application.ports import (
    ImageSearchCollectorPort,
    SuggestCollectorPort,
    SycmCollectorPort,
)
from auto_listing.services.keyword_parser_service import KeywordParserService


class KeywordSource(BaseModel):
    """单个关键词来源。

    简化版本：移除 score 字段，因为：
    1. LLM 的分类位置本身就代表优先级
    2. 不同来源的 score 含义不统一，容易混淆
    """

    keyword: str = Field(description="关键词文本")
    source: str = Field(description="来源：peer_title/image_search/sycm/suggest")
    frequency: int = Field(default=1, description="出现频次")


class KeywordSourceFailure(BaseModel):
    """辅助关键词来源失败的可审计记录。"""

    source: str = Field(description="失败来源，例如 sycm 或 suggest")
    query: str = Field(description="触发失败的查询词")
    error: str = Field(description="外部来源返回或抛出的错误信息")
    status: str | None = None
    job_id: str | None = None
    shop_id: str | None = None
    next_action: str | None = None


class KeywordPool(BaseModel):
    """关键词候选池。

    按类型分类的关键词，直接来自 LLM 解析结果 + 简单规则。
    """

    competitor_parse_result: dict | None = None
    competitor_cleaning_result: dict | None = None
    keyword_parse_raw: str | None = None

    # 按类型分类（用于兼容旧调用者；标准化使用分来源结果）
    core_keywords: list[KeywordSource] = Field(default_factory=list, description="核心关键词")
    long_tail_keywords: list[KeywordSource] = Field(default_factory=list, description="长尾关键词")
    attribute_keywords: list[KeywordSource] = Field(default_factory=list, description="属性关键词")
    selling_point_keywords: list[KeywordSource] = Field(
        default_factory=list, description="卖点关键词"
    )
    marketing_keywords: list[KeywordSource] = Field(default_factory=list, description="营销关键词")

    # 按来源保存原始数据（用于证据标准化节点）
    peer_titles: list[str] = Field(default_factory=list, description="同行标题列表")
    image_search_titles: list[str] = Field(default_factory=list, description="图搜标题列表")
    sycm_keywords: list[dict] = Field(default_factory=list, description="生意参谋关键词")
    sycm_job_id: str | None = None
    sycm_status: str | None = None
    sycm_warnings: list[str] = Field(default_factory=list)
    suggest_keywords: list[str] = Field(default_factory=list, description="搜索下拉词")
    source_failures: list[KeywordSourceFailure] = Field(
        default_factory=list,
        description="辅助来源失败记录；不代表同行核心证据失败",
    )


class KeywordSourceCollector:
    """关键词来源采集器。

    整合多个外部服务，采集和解析关键词。

    核心原则：信任 LLM，不做额外处理。
    """

    def __init__(
        self,
        image_search_collector: ImageSearchCollectorPort,
        sycm_collector: SycmCollectorPort,
        suggest_collector: SuggestCollectorPort,
        keyword_parser: KeywordParserService | None = None,
    ):
        """初始化采集器。

        Args:
            image_search_collector: 图片搜索采集器
            sycm_collector: 生意参谋采集器
            suggest_collector: OCR 搜索建议采集器
            keyword_parser: 关键词解析服务（LLM）
        """
        self.image_search_collector = image_search_collector
        self.sycm_collector = sycm_collector
        self.suggest_collector = suggest_collector
        self.keyword_parser = keyword_parser or KeywordParserService()

    async def collect_all_sources(
        self,
        product_name: str,
        image_url: str | None = None,
        local_image_path: str | None = None,
        product_info: str = "",
        competitor_parse_result: dict | None = None,
    ) -> KeywordPool:
        """汇总所有来源的关键词。

        流程：
        1. 图片搜索 → LLM 解析 → 直接按 LLM 分类填充
        2. 提取种子词（商品名 + 核心词）
        3. SYCM 查询 → P1 作为核心词，其他作为属性词
        4. Suggest 查询 → 全部作为长尾词
        5. 去重返回

        Args:
            product_name: 产品名称
            image_url: 图片 URL（可选）
            local_image_path: 本地图片路径（可选）

        Returns:
            KeywordPool: 关键词候选池
        """
        # 直接创建 KeywordPool，不使用中间列表
        pool = KeywordPool()
        pool.competitor_parse_result = competitor_parse_result
        if competitor_parse_result:
            pool.core_keywords = [
                KeywordSource(keyword=x, source="image_search")
                for x in competitor_parse_result["keyword_groups"]["core_keywords"]
            ]

        # === Step 1: 图片搜索 + LLM 解析 ===
        if (image_url or local_image_path) and competitor_parse_result is None:
            image_result = self.image_search_collector.collect_sync(
                image_url=image_url,
                local_image_path=local_image_path,
            )

            if image_result and image_result.items:
                # 保存原始标题（供后续证据标准化节点使用）
                pool.image_search_titles = [item.title for item in image_result.items]

                from auto_listing.services.competitor_result_cleaner import clean_competitor_result
                from auto_listing.services.keyword_parser_service import parse_keyword_response

                cleaned = clean_competitor_result(image_result.model_dump())
                pool.competitor_cleaning_result = cleaned
                pool.keyword_parse_raw = self.keyword_parser.generate_raw(
                    {
                        "product_info": product_info or product_name,
                        "current_title": "",
                        "task_type": "new_listing",
                        "clean_titles": cleaned["clean_titles_text"],
                    }
                )
                parse_result = parse_keyword_response(pool.keyword_parse_raw)
                pool.competitor_parse_result = parse_result.model_dump()

                # ✅ 核心原则：LLM 说放哪就放哪，不做额外处理

                # 核心关键词
                for kw in parse_result.keyword_groups.core_keywords:
                    pool.core_keywords.append(
                        KeywordSource(
                            keyword=kw,
                            source="image_search",
                            frequency=1,
                        )
                    )

                # 长尾关键词
                for kw in parse_result.keyword_groups.long_tail_keywords:
                    pool.long_tail_keywords.append(
                        KeywordSource(
                            keyword=kw,
                            source="image_search",
                            frequency=1,
                        )
                    )

                # 属性词
                for kw in parse_result.keyword_groups.attribute_words:
                    pool.attribute_keywords.append(
                        KeywordSource(
                            keyword=kw,
                            source="image_search",
                            frequency=1,
                        )
                    )

                # 卖点词
                for kw in parse_result.keyword_groups.selling_point_words:
                    pool.selling_point_keywords.append(
                        KeywordSource(
                            keyword=kw,
                            source="image_search",
                            frequency=1,
                        )
                    )

                # 描述词 → 归入营销词
                for kw in parse_result.keyword_groups.description_words:
                    pool.marketing_keywords.append(
                        KeywordSource(
                            keyword=kw,
                            source="image_search",
                            frequency=1,
                        )
                    )

                # 定位词 → 归入营销词
                for kw in parse_result.keyword_groups.positioning_words:
                    pool.marketing_keywords.append(
                        KeywordSource(
                            keyword=kw,
                            source="image_search",
                            frequency=1,
                        )
                    )

        # === Step 2: 提取核心种子词 ===
        # 用于查询 SYCM 和 Suggest
        seed_keywords = [product_name]

        # 添加 LLM 解析出的核心词作为种子（最多取3个）
        if pool.core_keywords:
            core_kw_texts = [kw.keyword for kw in pool.core_keywords[:3]]
            seed_keywords.extend(core_kw_texts)
        # 商品名可能同时被模型识别为核心词，避免重复请求同一个外部查询。
        seed_keywords = [
            re.sub(r"[-‐‑‒–—﹣－_/／|｜·•]+", "", word).strip() for word in seed_keywords
        ]
        seed_keywords = list(dict.fromkeys(word for word in seed_keywords if word))

        # === Step 3: SYCM 查询 ===
        if seed_keywords:
            sycm_query = seed_keywords[0]
            for keyword in seed_keywords[3:]:
                pool.source_failures.append(
                    KeywordSourceFailure(
                        source="sycm",
                        query=keyword,
                        status="query_limit_exceeded",
                        error="SYCM 每次最多查询 3 个唯一词，已优先查询商品词及前两个核心词",
                    )
                )
            try:
                sycm_result = await asyncio.to_thread(
                    self.sycm_collector.query_batch_async,
                    product_name=sycm_query,
                    core_keywords=seed_keywords[1:3] or None,
                    date_range="30d",
                    max_wait_seconds=120,
                )
            except Exception as exc:
                pool.source_failures.append(
                    KeywordSourceFailure(
                        source="sycm",
                        query=sycm_query,
                        error=str(exc),
                    )
                )
            else:
                if sycm_result:
                    pool.sycm_job_id = sycm_result.job_id
                    pool.sycm_status = sycm_result.status
                    pool.sycm_warnings = sycm_result.warnings
                    for skipped in sycm_result.skipped_queries:
                        pool.source_failures.append(
                            KeywordSourceFailure(
                                source="sycm",
                                query=skipped.product_name,
                                status="skipped",
                                error=skipped.reason,
                                job_id=sycm_result.job_id,
                                shop_id=sycm_result.shop_id,
                            )
                        )
                if sycm_result and not sycm_result.results:
                    pool.source_failures.append(
                        KeywordSourceFailure(
                            source="sycm",
                            query=sycm_query,
                            error=sycm_result.message
                            or f"批量查询未返回逐项结果（{sycm_result.status}）",
                            status=sycm_result.status,
                            job_id=sycm_result.job_id,
                            shop_id=sycm_result.shop_id,
                        )
                    )
                elif sycm_result and sycm_result.results:
                    for query_result in sycm_result.results:
                        incomplete = query_result.success and not query_result.complete
                        if (
                            not query_result.success
                            or query_result.status != "ok"
                            or not query_result.complete
                        ):
                            pool.source_failures.append(
                                KeywordSourceFailure(
                                    source="sycm",
                                    query=query_result.query_keyword,
                                    error=(
                                        "采集结果未通过完整性检查"
                                        if incomplete
                                        else query_result.message
                                        or query_result.status
                                        or "查询失败"
                                    ),
                                    status="incomplete_data" if incomplete else query_result.status,
                                    job_id=sycm_result.job_id,
                                    shop_id=query_result.shop_id,
                                    next_action=query_result.next_action,
                                )
                            )
                            continue
                        if query_result.terms:
                            for term in query_result.terms:
                                # 保存原始 SYCM 数据（供后续使用）
                                pool.sycm_keywords.append(
                                    {
                                        "keyword": term.keyword,
                                        "rank": term.rank,
                                        "score": term.score,
                                        "level": term.level,
                                        "metrics": term.metrics.model_dump(),
                                        "job_id": sycm_result.job_id,
                                        "query_keyword": query_result.query_keyword,
                                        "query_source": query_result.source,
                                        "shop_id": query_result.shop_id,
                                        "shop_identity": query_result.shop_identity,
                                        "date_range": query_result.date_range,
                                        "data_date_range": query_result.data_date_range,
                                        "record_count": query_result.record_count,
                                        "raw_count": query_result.raw_count,
                                        "page_count": query_result.page_count,
                                        "complete": query_result.complete,
                                        "from_cache": query_result.from_cache,
                                    }
                                )

                                # ✅ 简单规则：P1 级别是核心词，其他是属性词
                                source_keyword = KeywordSource(
                                    keyword=term.keyword,
                                    source="sycm",
                                    frequency=1,
                                )

                                if term.level == "P1":
                                    pool.core_keywords.append(source_keyword)
                                else:
                                    pool.attribute_keywords.append(source_keyword)

        # === Step 4: Suggest 查询 ===
        # 用前3个种子词查询搜索下拉
        for seed in seed_keywords[:3]:
            try:
                suggest_result = self.suggest_collector.collect(product_name=seed)
            except Exception as exc:
                pool.source_failures.append(
                    KeywordSourceFailure(
                        source="suggest",
                        query=seed,
                        error=str(exc),
                    )
                )
                continue

            if suggest_result is None:
                pool.source_failures.append(
                    KeywordSourceFailure(
                        source="suggest",
                        query=seed,
                        error="查询未返回结果",
                    )
                )
                continue

            if not suggest_result.success:
                pool.source_failures.append(
                    KeywordSourceFailure(
                        source="suggest",
                        query=seed,
                        error=suggest_result.error or "查询失败",
                    )
                )
                continue

            if suggest_result and suggest_result.suggestions:
                # 保存原始下拉词
                pool.suggest_keywords.extend(suggest_result.suggestions)

                # ✅ 简单规则：搜索下拉词全部是长尾词
                for suggestion in suggest_result.suggestions:
                    pool.long_tail_keywords.append(
                        KeywordSource(
                            keyword=suggestion,
                            source="suggest",
                            frequency=1,
                        )
                    )

        # === Step 5: 去重 ===
        # 去重下拉词列表
        pool.suggest_keywords = list(set(pool.suggest_keywords))

        # 去重各分类的关键词（合并同词，累加频次）
        pool.core_keywords = self._dedup_keywords(pool.core_keywords)
        pool.long_tail_keywords = self._dedup_keywords(pool.long_tail_keywords)
        pool.attribute_keywords = self._dedup_keywords(pool.attribute_keywords)
        pool.selling_point_keywords = self._dedup_keywords(pool.selling_point_keywords)
        pool.marketing_keywords = self._dedup_keywords(pool.marketing_keywords)

        return pool

    def _dedup_keywords(self, keywords: list[KeywordSource]) -> list[KeywordSource]:
        """去重关键词（合并同词，累加频次）。

        Args:
            keywords: 关键词列表

        Returns:
            去重后的关键词列表
        """
        keyword_map: dict[str, KeywordSource] = {}

        for kw in keywords:
            if kw.keyword in keyword_map:
                # 累加频次
                existing = keyword_map[kw.keyword]
                existing.frequency += kw.frequency
            else:
                keyword_map[kw.keyword] = kw

        return list(keyword_map.values())
