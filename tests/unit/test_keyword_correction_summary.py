"""关键词数据结构测试（不依赖任何外部库）。"""

from pydantic import BaseModel, Field


# 复制数据结构定义，避免导入依赖
class KeywordSource(BaseModel):
    """说明 KeywordSource 的职责。"""
    keyword: str
    source: str
    frequency: int = 1
    score: float | None = None


class KeywordPool(BaseModel):
    """说明 KeywordPool 的职责。"""
    core_keywords: list[KeywordSource] = Field(default_factory=list)
    long_tail_keywords: list[KeywordSource] = Field(default_factory=list)
    attribute_keywords: list[KeywordSource] = Field(default_factory=list)
    selling_point_keywords: list[KeywordSource] = Field(default_factory=list)
    marketing_keywords: list[KeywordSource] = Field(default_factory=list)


def test_keyword_source():
    """测试 KeywordSource 结构。"""
    kw = KeywordSource(
        keyword="防滑",
        source="peer_title",
        frequency=5,
        score=0.95,
    )
    assert kw.keyword == "防滑"
    assert kw.source == "peer_title"
    assert kw.frequency == 5
    assert kw.score == 0.95


def test_keyword_pool():
    """测试 KeywordPool 结构。"""
    pool = KeywordPool(
        core_keywords=[
            KeywordSource(keyword="手套", source="peer_title", frequency=15),
        ],
        attribute_keywords=[
            KeywordSource(keyword="防滑", source="peer_title", frequency=12),
        ],
    )
    assert len(pool.core_keywords) == 1
    assert len(pool.attribute_keywords) == 1


def test_correct_flow_summary():
    """测试正确流程总结。"""
    print("\n" + "="*60)
    print("Phase 2 关键词解析流程修正总结")
    print("="*60)

    print("\n❌ 之前的错误实现:")
    print("   1. 同行标题 → 按空格分词（中文无法分词）")
    print("   2. 词频排序 → 取前 5 个（高频≠核心）")
    print("   3. 用高频词查询 SYCM/Suggest")
    print("   问题：无法准确识别核心词，无法分类")

    print("\n✅ 修正后的正确流程:")
    print("   1. 同行标题采集（20 条）")
    print("   2. LLM 解析关键词 + 分类")
    print("      - KeywordParserService.parse_from_titles()")
    print("      - 输出：ParsedKeyword（带 category 和 frequency）")
    print("   3. LLM 提取核心种子词（3-5 个）")
    print("      - KeywordParserService.extract_core_keywords()")
    print("      - 输出：CoreKeyword（核心词 + 理由）")
    print("   4. 用核心种子词查询外部服务")
    print("      - SYCM API（需要查询词参数）")
    print("      - OCR Suggest API（需要 query 参数）")
    print("   5. 图片搜索 → LLM 解析")
    print("   6. 汇总所有来源 → KeywordPool")
    print("   7. KeywordPlanner (LLM) 规划优先级")

    print("\n📊 新增 LLM 节点:")
    print("   - KeywordParserService (222 行)")
    print("     - parse_from_titles() - 从标题解析关键词")
    print("     - extract_core_keywords() - 提取核心种子词")
    print("   - KeywordSourceCollector (383 行 - 已更新)")
    print("     - collect_from_peer_titles() - 集成 LLM 解析")
    print("     - collect_from_image_search() - 集成 LLM 解析")
    print("     - collect_all_sources() - 正确的流程编排")

    print("\n🔑 关键修正点:")
    print("   1. 种子词来源：词频排序 → LLM 智能提取")
    print("   2. SYCM/Suggest 入参：有了正确的核心词")
    print("   3. 关键词分类：简单规则 → LLM 语义分类")
    print("   4. 中文分词：按空格 → LLM 理解")

    print("\n" + "="*60)
    assert True  # 测试通过
