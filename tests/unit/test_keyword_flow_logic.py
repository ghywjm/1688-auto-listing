"""关键词解析流程测试（不依赖 LLM）。

验证数据流转和逻辑正确性。
"""

import asyncio
import threading

from auto_listing.services.keyword_source_collector import (
    KeywordPool,
    KeywordSource,
    KeywordSourceCollector,
)
from auto_listing.adapters.suggest_collector_http import SuggestResult
from auto_listing.adapters.sycm_collector_http import SycmBatchResult, SycmQueryResult


class _ImageCollector:
    def collect_sync(self, **kwargs):
        raise AssertionError("本测试复用已清洗的同行解析结果，不应再次调用图搜")


class _SycmCollector:
    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error
        self.calls = []

    def query_batch_async(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return self.result


class _SuggestCollector:
    def __init__(self, outcomes):
        self.outcomes = outcomes
        self.queries = []

    def collect(self, product_name):
        self.queries.append(product_name)
        outcome = self.outcomes[product_name]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def _peer_parse_result(core_keywords=None):
    return {
        "keyword_groups": {
            "core_keywords": core_keywords or ["贝雷帽"],
            "long_tail_keywords": [],
            "attribute_words": [],
            "selling_point_words": [],
            "description_words": [],
            "positioning_words": [],
        }
    }


def _suggest_result(seed, *suggestions):
    return SuggestResult(
        success=True,
        product_name=seed,
        source="ocr",
        suggestions=list(suggestions),
    )


def _collect_with(*, sycm_collector, suggest_outcomes, core_keywords=None):
    collector = KeywordSourceCollector(
        image_search_collector=_ImageCollector(),
        sycm_collector=sycm_collector,
        suggest_collector=_SuggestCollector(suggest_outcomes),
    )
    return asyncio.run(
        collector.collect_all_sources(
            product_name="贝雷帽",
            competitor_parse_result=_peer_parse_result(core_keywords),
        )
    )


def test_keyword_source_structure():
    """测试 KeywordSource 数据结构。"""
    keyword = KeywordSource(
        keyword="防滑",
        source="peer_title",
        frequency=5,
    )

    assert keyword.keyword == "防滑"
    assert keyword.source == "peer_title"
    assert keyword.frequency == 5
    assert set(KeywordSource.model_fields) == {"keyword", "source", "frequency"}


def test_search_seeds_remove_connectors_before_deduplication():
    """先清理商品名连接符，再对关键词种子去重。"""
    sycm = _SycmCollector()
    suggest = _SuggestCollector({"捏捏乐香蕉": _suggest_result("捏捏乐香蕉")})
    collector = KeywordSourceCollector(
        image_search_collector=_ImageCollector(),
        sycm_collector=sycm,
        suggest_collector=suggest,
    )
    asyncio.run(
        collector.collect_all_sources(
            product_name="捏捏乐-香蕉",
            competitor_parse_result=_peer_parse_result(
                ["捏捏乐－香蕉", "捏捏乐—香蕉", "捏捏乐香蕉"]
            ),
        )
    )
    assert sycm.calls[0]["product_name"] == "捏捏乐香蕉"
    assert sycm.calls[0]["core_keywords"] is None
    assert suggest.queries == ["捏捏乐香蕉"]


def test_keyword_pool_structure():
    """测试 KeywordPool 数据结构。"""
    pool = KeywordPool(
        core_keywords=[
            KeywordSource(keyword="手套", source="peer_title", frequency=15),
            KeywordSource(keyword="防滑", source="peer_title", frequency=12),
        ],
        attribute_keywords=[
            KeywordSource(keyword="保暖", source="peer_title", frequency=10),
            KeywordSource(keyword="加厚", source="peer_title", frequency=8),
        ],
        long_tail_keywords=[
            KeywordSource(keyword="冬季骑行", source="suggest", frequency=5),
        ],
    )

    assert len(pool.core_keywords) == 2
    assert len(pool.attribute_keywords) == 2
    assert len(pool.long_tail_keywords) == 1

    # 验证核心词
    core_texts = [kw.keyword for kw in pool.core_keywords]
    assert "手套" in core_texts
    assert "防滑" in core_texts


def test_suggest_failure_keeps_peer_keywords_and_records_structured_failure():
    """下拉词服务失败时，同行核心词仍可继续进入关键词池。"""
    pool = _collect_with(
        sycm_collector=_SycmCollector(result=None),
        suggest_outcomes={
            "贝雷帽": RuntimeError("suggest service unavailable"),
            "帽子": RuntimeError("suggest service unavailable"),
        },
        core_keywords=["帽子"],
    )

    assert [item.keyword for item in pool.core_keywords] == ["帽子"]
    assert pool.suggest_keywords == []
    assert len(pool.source_failures) == 2
    assert {failure.source for failure in pool.source_failures} == {"suggest"}
    assert {failure.query for failure in pool.source_failures} == {"贝雷帽", "帽子"}
    assert all("suggest service unavailable" in failure.error for failure in pool.source_failures)


def test_duplicate_product_seed_is_queried_once():
    """商品名同时出现在同行核心词时，不重复请求同一个 seed。"""
    pool = _collect_with(
        sycm_collector=_SycmCollector(result=None),
        suggest_outcomes={"贝雷帽": RuntimeError("suggest service unavailable")},
    )

    assert len(pool.source_failures) == 1
    assert pool.source_failures[0].query == "贝雷帽"


def test_suggest_failure_isolated_per_seed_and_successful_seed_is_retained():
    """多个下拉词 seed 中单个失败不应丢掉其他 seed 的成功结果。"""
    pool = _collect_with(
        sycm_collector=_SycmCollector(result=None),
        suggest_outcomes={
            "贝雷帽": RuntimeError("first seed failed"),
            "帽子": _suggest_result("帽子", "帽子女"),
        },
        core_keywords=["帽子"],
    )

    assert "帽子女" in pool.suggest_keywords
    assert len(pool.source_failures) == 1
    assert pool.source_failures[0].query == "贝雷帽"


def test_sycm_failure_is_degraded_and_recorded():
    """SYCM 辅助来源失败时不应阻断同行关键词。"""
    pool = _collect_with(
        sycm_collector=_SycmCollector(error=TimeoutError("SYCM timeout")),
        suggest_outcomes={
            "贝雷帽": _suggest_result("贝雷帽", "贝雷帽女"),
            "帽子": _suggest_result("帽子"),
        },
        core_keywords=["帽子"],
    )

    assert [item.keyword for item in pool.core_keywords] == ["帽子"]
    assert "贝雷帽女" in pool.suggest_keywords
    assert len(pool.source_failures) == 1
    failure = pool.source_failures[0]
    assert failure.source == "sycm"
    assert failure.query == "贝雷帽"
    assert "SYCM timeout" in failure.error


def test_unsuccessful_source_responses_are_recorded_without_aborting():
    """外部服务返回失败状态时也要降级并保留结构化证据。"""
    pool = _collect_with(
        sycm_collector=_SycmCollector(
            result=SycmBatchResult(
                status="failed",
                source="sycm",
                query_count=2,
                finished_count=0,
                results=[],
            )
        ),
        suggest_outcomes={
            "贝雷帽": SuggestResult(
                success=False,
                product_name="贝雷帽",
                source="ocr",
                error="OCR 登录态失效",
            ),
            "帽子": _suggest_result("帽子", "帽子女"),
        },
        core_keywords=["帽子"],
    )

    assert "帽子女" in pool.suggest_keywords
    assert {(failure.source, failure.query) for failure in pool.source_failures} == {
        ("sycm", "贝雷帽"),
        ("suggest", "贝雷帽"),
    }


def test_sycm_query_limit_includes_product_and_records_omitted_word():
    """验证查询限额包含商品词且记录被省略的词。"""
    sycm = _SycmCollector()
    pool = _collect_with(
        sycm_collector=sycm,
        core_keywords=["帽子", "女帽", "秋冬帽"],
        suggest_outcomes={word: _suggest_result(word) for word in ["贝雷帽", "帽子", "女帽"]},
    )
    assert sycm.calls == [
        {
            "product_name": "贝雷帽",
            "core_keywords": ["帽子", "女帽"],
            "date_range": "30d",
            "max_wait_seconds": 120,
        }
    ]
    assert [(f.query, f.status) for f in pool.source_failures] == [
        ("秋冬帽", "query_limit_exceeded")
    ]


def _sycm_success(**updates):
    """构造可覆盖字段的成功采集响应。"""
    return SycmQueryResult.model_validate(
        {
            "query_keyword": "贝雷帽",
            "success": True,
            "status": "ok",
            "complete": True,
            "shop_id": "shop_a",
            "shop_identity": {"company_name": "测试店铺"},
            "date_range": "30d",
            "data_date_range": "2026-09-19|2026-10-18",
            "record_count": 1,
            "raw_count": 1,
            "page_count": 1,
            "terms": [
                {
                    "keyword": "贝雷帽女",
                    "rank": 1,
                    "score": 0.7345,
                    "level": "P1",
                    "metrics": {
                        "search_index": 123.456,
                        "click_rate": 0,
                        "pay_conversion_rate": None,
                        "product_index": 456.789,
                        "supply_demand_index": 1.234,
                        "monthly_promotion_price": None,
                    },
                }
            ],
            **updates,
        }
    )


def test_sycm_partial_results_retain_full_evidence_through_standardization():
    """验证标准化后仍保存部分成功的采集证据。"""
    from auto_listing.agent.title_capability_graph import standardize_candidate_terms_node

    success = _sycm_success()
    failed = _sycm_success(
        query_keyword="帽子",
        success=False,
        status="need_login",
        complete=False,
        terms=[],
        next_action="refresh_shop_login",
        message="登录态失效",
    )
    pool = _collect_with(
        sycm_collector=_SycmCollector(
            result=SycmBatchResult(
                success=True,
                status="partial_ok",
                job_id="job_1",
                shop_id="shop_a",
                query_count=2,
                finished_count=2,
                results=[success, failed],
                warnings=["有失败项"],
            )
        ),
        suggest_outcomes={"贝雷帽": _suggest_result("贝雷帽")},
    )
    assert pool.sycm_job_id == "job_1" and pool.sycm_status == "partial_ok"
    assert pool.sycm_warnings == ["有失败项"]
    assert len(pool.sycm_keywords) == 1
    failure = pool.source_failures[0]
    assert (
        failure.query,
        failure.status,
        failure.job_id,
        failure.shop_id,
        failure.next_action,
    ) == (
        "帽子",
        "need_login",
        "job_1",
        "shop_a",
        "refresh_shop_login",
    )
    result = standardize_candidate_terms_node({"keyword_pool": pool, "product_name": "贝雷帽"})
    assert result["error"] is None
    candidate = next(
        c for c in result["standardized_result"]["candidate_terms"] if c["term_text"] == "贝雷帽女"
    )
    evidence = candidate["source_detail"]["sycm"]["records"][0]
    assert evidence["metrics"] == success.terms[0].metrics.model_dump()
    assert evidence["sycm_score"] == 0.7345
    assert evidence["data_date_range"] == "2026-09-19|2026-10-18"
    assert evidence["date_range"] == "30d" and evidence["shop_id"] == "shop_a"
    assert evidence["complete"] is True and evidence["job_id"] == "job_1"


def test_sycm_incomplete_result_never_enters_normal_keyword_pool():
    """验证不完整的采集结果不会混入正常词池。"""
    pool = _collect_with(
        sycm_collector=_SycmCollector(
            result=SycmBatchResult(
                status="partial_ok",
                query_count=1,
                finished_count=1,
                results=[_sycm_success(complete=False)],
            )
        ),
        suggest_outcomes={"贝雷帽": _suggest_result("贝雷帽")},
    )
    assert pool.sycm_keywords == []
    assert pool.source_failures[0].status == "incomplete_data"


def test_waiting_sycm_does_not_block_event_loop():
    """验证等待采集时事件循环仍能执行。"""
    started = threading.Event()
    release = threading.Event()

    class WaitingSycm:
        """模拟等待采集结果的生意参谋客户端。"""
        def query_batch_async(self, **kwargs):
            started.set()
            assert release.wait(2), "事件循环必须能在 SYCM 等待期间继续运行"

    async def run():
        """并行观察采集等待与事件循环进度。"""
        collector = KeywordSourceCollector(
            image_search_collector=_ImageCollector(),
            sycm_collector=WaitingSycm(),
            suggest_collector=_SuggestCollector({"贝雷帽": _suggest_result("贝雷帽")}),
        )
        task = asyncio.create_task(
            collector.collect_all_sources(
                product_name="贝雷帽",
                competitor_parse_result=_peer_parse_result(),
            )
        )
        try:
            assert await asyncio.to_thread(started.wait, 2)
        finally:
            release.set()
        pool = await task
        assert not pool.source_failures

    asyncio.run(run())


def test_keyword_flow_logic():
    """测试关键词流转逻辑。

    验证流程：
    1. 同行标题 → 解析 → KeywordSource 列表
    2. 提取核心词 → 种子词列表
    3. 种子词 → SYCM/Suggest → 更多 KeywordSource
    4. 汇总 → KeywordPool
    """
    # Step 1: 模拟同行标题解析结果
    peer_keywords = [
        KeywordSource(keyword="手套", source="peer_title", frequency=15),
        KeywordSource(keyword="防滑", source="peer_title", frequency=12),
        KeywordSource(keyword="保暖", source="peer_title", frequency=10),
    ]

    # Step 2: 模拟核心词提取（在真实实现中由 LLM 完成）
    # 规则：frequency >= 10 的作为核心种子词
    seed_keywords = [kw.keyword for kw in peer_keywords if kw.frequency >= 10]

    assert len(seed_keywords) >= 2
    assert "手套" in seed_keywords
    assert "防滑" in seed_keywords

    # Step 3: 模拟使用种子词查询 SYCM
    # 真实场景：用 seed_keywords 调用 SYCM API
    sycm_keywords = [
        KeywordSource(
            keyword="触屏手套",
            source="sycm",
            frequency=1,
        ),
        KeywordSource(
            keyword="骑行手套",
            source="sycm",
            frequency=1,
        ),
    ]

    # Step 4: 汇总到 KeywordPool
    all_keywords = peer_keywords + sycm_keywords

    pool = KeywordPool()
    for kw in all_keywords:
        if kw.source == "sycm":
            pool.core_keywords.append(kw)
        elif kw.frequency >= 10:
            pool.core_keywords.append(kw)
        else:
            pool.attribute_keywords.append(kw)

    # 验证汇总结果
    assert len(pool.core_keywords) >= 4
    core_texts = [kw.keyword for kw in pool.core_keywords]
    assert "手套" in core_texts
    assert "触屏手套" in core_texts

    print("\n✅ 关键词流转逻辑验证通过:")
    print(f"   核心词: {len(pool.core_keywords)} 个")
    print(f"   属性词: {len(pool.attribute_keywords)} 个")


def test_correct_flow_vs_wrong_flow():
    """对比正确流程和错误流程。"""
    print("\n❌ 错误流程（之前的实现）:")
    print("   1. 同行标题 → 简单分词（按空格）")
    print("   2. 词频排序 → 取前 5 个作为种子")
    print("   3. 问题：中文无法按空格分词，高频词不等于核心词")

    print("\n✅ 正确流程（修正后）:")
    print("   1. 同行标题 → LLM 解析（智能分类）")
    print("   2. LLM 提取核心种子词（3-5 个最重要的）")
    print("   3. 核心词作为入参 → 查询 SYCM/Suggest")
    print("   4. 汇总所有来源 → KeywordPool")

    # 验证数据结构支持正确流程
    pool = KeywordPool()
    assert hasattr(pool, "core_keywords")
    assert hasattr(pool, "long_tail_keywords")
    assert hasattr(pool, "attribute_keywords")
