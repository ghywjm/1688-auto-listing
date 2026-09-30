"""关键词统一规划服务。

对已经进入 candidate_terms 的候选关键词进行最终语义分类和 SEO 优先级规划。
"""

from __future__ import annotations

from langchain_core.prompts import ChatPromptTemplate
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field

from auto_listing.services.model_fallback_service import (
    build_fallback_model_call,
    model_request_timeout_seconds,
)
from auto_listing.services.retry_service import (
    ModelRetryConfig,
    invoke_model_with_fallback,
)


class KeywordItem(BaseModel):
    """关键词项。"""

    term_text: str = Field(description="关键词文本")
    priority: str = Field(description="优先级：P0/P1/P2/P3")


class ContextKeywords(BaseModel):
    """语境关键词。"""

    audience: list[KeywordItem] = Field(default_factory=list, description="人群词")
    season: list[KeywordItem] = Field(default_factory=list, description="季节词")
    scenario: list[KeywordItem] = Field(default_factory=list, description="场景词")


class KeywordGroups(BaseModel):
    """关键词分组。"""

    core_keywords: list[KeywordItem] = Field(
        default_factory=list,
        description="核心商品词（P0必须在此）"
    )
    long_tail_words: list[KeywordItem] = Field(
        default_factory=list,
        description="长尾词"
    )
    attribute_words: list[KeywordItem] = Field(
        default_factory=list,
        description="属性词"
    )
    description_words: list[KeywordItem] = Field(
        default_factory=list,
        description="描述词"
    )
    selling_point_words: list[KeywordItem] = Field(
        default_factory=list,
        description="卖点词"
    )
    marketing_words: list[KeywordItem] = Field(
        default_factory=list,
        description="营销词"
    )
    positioning_words: list[KeywordItem] = Field(
        default_factory=list,
        description="定位词"
    )
    context_words: ContextKeywords = Field(
        default_factory=ContextKeywords,
        description="语境词"
    )


class KeywordPlanningResult(BaseModel):
    """关键词统一规划结果。"""

    success: bool = Field(default=True)
    node_name: str = Field(default="keyword_unified_planner")
    schema_version: str = Field(default="v16_keyword_groups_with_priority")
    product_anchor: str = Field(description="商品主体锚点")
    keyword_groups: KeywordGroups
    blocked_terms: list[str] = Field(
        default_factory=list,
        description="硬禁用关键词（仅明确冲突）"
    )


class KeywordPlannerService:
    """关键词统一规划服务。

    对候选关键词进行最终语义分类和 SEO 优先级规划。
    """

    def __init__(
        self,
        model_name: str | None = None,
        temperature: float | None = None,
        retry_config: ModelRetryConfig | None = None,
    ):
        """初始化服务。

        Args:
            model_name: 使用的模型名称（None 则从配置加载）
            temperature: 温度参数（None 则从配置加载）
        """
        from auto_listing.config.model_config import get_service_model, get_service_temperature

        self.model_name = model_name or get_service_model("keyword_planner")
        self.temperature = temperature if temperature is not None else get_service_temperature("keyword_planner")
        self.retry_config = retry_config or ModelRetryConfig.from_env()

    def plan_keywords(
        self,
        standardized_result: dict,
        knowledge_result: dict,
    ) -> KeywordPlanningResult:
        """对候选关键词进行统一规划。

        Args:
            standardized_result: 标准化过滤结果
            knowledge_result: 规则知识库召回结果

        Returns:
            KeywordPlanningResult: 规划结果
        """
        # 创建 LLM
        llm = ChatOpenAI(
            model=self.model_name,
            temperature=self.temperature,
            timeout=model_request_timeout_seconds(),
            max_retries=0,
        )

        # 构建 Prompt
        prompt = ChatPromptTemplate.from_messages([
            ("system", self._get_system_prompt()),
            ("human", self._get_user_prompt()),
        ])

        # 准备输入
        import json
        standardized_text = json.dumps(standardized_result, ensure_ascii=False, indent=2)
        knowledge_text = json.dumps(knowledge_result, ensure_ascii=False, indent=2)

        prompt_input = {
            "standardized_result": standardized_text,
            "knowledge_result": knowledge_text,
        }

        # 执行规划；模型响应和契约校验都在同一个幂等重试边界内。
        chains = {}

        def invoke_model(model) -> KeywordPlanningResult:
            """说明 invoke_model 的职责。"""
            chain = chains.get(id(model))
            if chain is None:
                chain = prompt | model.with_structured_output(KeywordPlanningResult)
                chains[id(model)] = chain
            return KeywordPlanningResult.model_validate(chain.invoke(prompt_input))

        fallback_call = build_fallback_model_call(
            model_factory=ChatOpenAI,
            primary_model_name=self.model_name,
            temperature=self.temperature,
            invoke_model=invoke_model,
        )
        return invoke_model_with_fallback(
            lambda: invoke_model(llm),
            fallback_call,
            self.retry_config,
            operation="keyword_planner",
        )

    def _get_system_prompt(self) -> str:
        """获取系统提示词。"""
        return """你是一名电商标题关键词统一规划专家。

你的任务是根据【标准化过滤结果】和【规则知识库召回结果】，对已经进入 candidate_terms 的候选关键词进行最终语义分类和 SEO 优先级规划。

你的核心职责是：
1. 确定当前商品主体；
2. 理解 candidate_terms 中每个候选词的真实语义；
3. 对组合词进行必要拆分；
4. 合并重复词；
5. 将安全、合理的候选关键词归入正确分类；
6. 为可用关键词规划 P0、P1、P2、P3 优先级；
7. 仅将有明确证据证明不能用于当前标题的词放入 blocked_terms。

本节点不是大规模关键词清洗节点。
本节点不得因为关键词优先级低、不确定、泛化、数据弱或不是核心词，就直接删除或禁用。

你不是标题生成模型。
你不生成标题。
你不生成检索 query。
你只输出严格 JSON。

────────────────────────
一、输入与职责边界
────────────────────────
1. 标准化过滤结果是本节点唯一候选数据来源。
2. candidate_terms 是唯一候选词主表。
3. 规则知识库召回结果只作为分类、商品关系、风险边界和优先级判断依据。
4. candidate_terms 在进入本节点之前已经经过：
   - 上游关键词解析；
   - 搜索下拉数据；
   - 生意参谋数据；
   - 标准化；
   - 多模态商品相关性过滤。
5. 因此前面已经完成了一轮明显错词和商品冲突过滤。
6. 本节点默认应优先保留候选词，而不是再次进行大范围删除。
7. 以下上游字段只作为判断证据，不直接决定最终分类或禁用：
   - origin_group；
   - origin_types；
   - source_role；
   - upstream_review_hit；
   - upstream_exclusion_hit；
   - review_reason；
   - risk_control；
   - visual_filter_result。
8. 不得机械复制上游分类标签。
9. 不得机械复制上游风险标签。

────────────────────────
二、关键词来源约束
────────────────────────
1. 最终输出关键词只能来自：
   - candidate_terms 中真实存在的完整 term_text；
   - candidate_terms 完整 term_text 中真实存在的连续语义片段。
2. 不得新增 candidate_terms 没有表达的新词。
3. 不得进行：
   - 同义改写；
   - 近义替换；
   - 增字；
   - 改字；
   - 调整词序；
   - 拼接不连续文字；
   - 跨 candidate term 组合；
   - 使用 product_anchor 补造新词。
4. 原子词不得机械拆分。
5. 组合词可以拆出其中真实存在、连续且具有独立标题价值的语义片段。
6. 自然、完整、安全、有独立搜索意图的组合词，应优先保留完整词。
7. 只有明显过长、机械堆叠、语义断裂或不适合作为完整标题短语的组合词，才只保留其中有效片段。
8. 不能因为完整组合词中存在核心词，就自动删除完整组合词。
9. 不同核心关键词对应的长尾词必须使用相同保留标准。

────────────────────────
三、关键词保留总原则
────────────────────────
1. 本节点采用"安全词优先保留，优先级表达强弱"的原则。
2. 对于没有明确冲突的候选词：
   - 高价值 → P1；
   - 正常价值 → P2；
   - 低价值、弱证据、泛化或仅适合差异化补充 → P3。
3. P3 仍然代表可用。
4. 以下情况本身都不能作为删除或 blocked 的理由：
   - 搜索量低；
   - 没有生意参谋指标；
   - 只来自同行；
   - 只来自搜索下拉；
   - 仅单来源；
   - visual uncertain；
   - 上游 cautious；
   - 上游 review；
   - 上游 noise；
   - 上游 exclusion；
   - 较宽泛；
   - 较低优先级；
   - 不适合作为核心词；
   - 普通营销表达；
   - 普通交易表达；
   - 普通采购表达；
   - 普通供给侧表达；
   - 普通场景词；
   - 普通人群词；
   - 普通季节词；
   - 普通风格词；
   - 普通属性词。
5. 对安全但价值较弱的词，应优先使用 P3，而不是 blocked。

────────────────────────
四、商品名称和 core_keywords
────────────────────────
1. core_keywords 用于保存能够独立承担当前商品搜索主体的商品名称型关键词。
2. core_keywords 不设置数量上限。
3. 只能有一个 P0。
4. P0 必须位于 core_keywords。
5. P0 应与 product_anchor 一致或高度一致。
6. product_anchor 对应的正式商品名称优先作为 P0。
7. 除 P0 外，只要候选词能够在当前商品语境下独立用于：
   - 搜索该商品；
   - 称呼该商品；
   - 识别该商品；
   - 表达该商品的常用市场名称；
   - 表达该商品的搜索泛称；
   - 表达该商品的行业常用名称；
   就可以进入 core_keywords。
8. 辅助 core_keyword 不要求和 product_anchor 严格同义。
9. 辅助 core_keyword 不要求和 product_anchor 语义粒度完全一致。
10. 不得仅因为候选词：
   - 是较宽类目；
   - 上游来自 auxiliary_category_words；
   - 搜索量较低；
   - 只有同行证据；
   - 没有生意参谋数据；
   就自动排除出 core_keywords。
11. 如果一个商品名称型候选能够合理指代当前商品，而且没有明确指向其他商品主体，应优先保留为辅助 core_keyword。
12. 商品名称型候选只有在明确属于：
   - 其他商品主体；
   - 明显相邻但不同商品；
   - 明显错误品类；
   - 商品事实明确冲突；
   才不得进入 core_keywords。

────────────────────────
五、商品名称包含关系
────────────────────────
1. 如果 product_anchor 本身是当前正式商品名称，即使其词面包含较短商品词，也不得机械拆短 product_anchor。
2. 正式商品名称优先作为一个整体商品名称原子进行判断。
3. 如果 core_keyword A 完整包含 core_keyword B，且 B 只是 A 内部的较短商品主体表达，则不得为了增加核心词数量机械同时保留 A 和 B。
4. 应结合当前商品信息、市场表达和搜索证据判断哪一个更适合作为独立核心搜索词。
5. 如果较短词 B 本身存在非常明确、独立且重要的搜索价值，可以保留，但不得仅因为它是 A 的子串就自动进入 core_keywords。
6. 属性、功能、季节、人群、场景、风格等普通修饰成分 + 商品主体形成的自然完整组合，如果整体具有独立搜索价值，可以保留为 long_tail_words。

────────────────────────
六、其他语义分类
────────────────────────
最终可用关键词只能进入以下分类：
1. core_keywords
2. long_tail_words
3. attribute_words
4. description_words
5. selling_point_words
6. marketing_words
7. positioning_words
8. context_words.audience
9. context_words.season
10. context_words.scenario

分类要求：
1. 同一个最终关键词只能进入一个主分类。
2. 同一个关键词不得在多个分类中重复。
3. 一个词有多个可能语义时，选择对当前商品标题最主要的语义。
4. long_tail_words：自然完整、有独立搜索意图的组合词。
5. attribute_words：材质、结构、工艺、规格、款式、颜色等商品属性。
6. description_words：外观、风格、视觉和感受类描述。
7. selling_point_words：功能、使用效果、购买利益和商品优势。
8. marketing_words：正常营销和促销表达。
9. positioning_words：批发、供货、代发、厂家、工厂、跨境、外贸、定制等正常业务定位表达。
10. audience：人群。
11. season：季节。
12. scenario：使用场景。
13. 普通定位词、交易词和供给侧表达如果没有明确违规或事实冲突，不得仅因不是商品属性就 blocked。

────────────────────────
七、视觉过滤规则
────────────────────────
1. visual_filter_result 只作为商品事实和风险证据。
2. visual keep 表示图片直接支持。
3. visual uncertain 表示图片无法确认。
4. visual uncertain 不等于不可用。
5. visual uncertain 不得直接导致 blocked。
6. visual remove 只有明确证明以下情况时才构成强禁用依据：
   - 商品主体冲突；
   - 明显错品类；
   - 商品结构冲突；
   - 明确不存在的部件；
   - 明确不存在的设计；
   - 商品事实明确冲突。
7. 如果一个完整组合词含明确冲突成分：
   - 冲突成分可以 blocked；
   - 依赖该冲突成分成立的完整组合词可以 blocked；
   - 其他安全片段仍然正常分类。

────────────────────────
八、blocked_terms 严格边界
────────────────────────
blocked_terms 是硬禁用区，不是低优先级区。

只有存在明确证据证明关键词不能进入当前商品标题时，才能进入 blocked_terms。

允许进入 blocked_terms 的情况仅包括：
1. 明显错品类；
2. 明确指向其他商品主体；
3. 商品信息明确否定；
4. 图片明确证明属性、结构、部件或功能冲突；
5. 明确品牌、商标或 IP 风险；
6. 平台明确违规；
7. 联系方式；
8. 店铺名称；
9. 乱码；
10. 无意义编号；
11. 明显清洗残留；
12. 明显虚假且无法成立的表达。

以下情况不得进入 blocked_terms：
1. 只是低优先级；
2. 只是泛词；
3. 只是宽类目；
4. 只是搜索量低；
5. 只是没有指标；
6. 只是 visual uncertain；
7. 只是事实无法确认；
8. 只是营销词；
9. 只是交易词；
10. 只是供货词；
11. 只是采购词；
12. 只是定位词；
13. 只是上游标记为 noise；
14. 只是上游标记为 cautious；
15. 只是上游标记为 review；
16. 只是不能成为 core_keyword。

如果拿不准一个词应该 P3 还是 blocked，且没有明确硬冲突证据，必须选择保留为 P3。

────────────────────────
九、SEO优先级
────────────────────────
keyword_groups 中每个关键词必须输出 priority。

priority 只能是：
- P0
- P1
- P2
- P3

P0：
唯一主核心商品名称。

P1：
高优先级关键词，具有较强商品相关性、搜索意图、市场证据、核心属性价值、核心卖点价值或重要覆盖价值。

P2：
正常可用关键词，具有明确标题表达价值。

P3：
低优先级但仍安全可用的关键词，用于补足表达、增加覆盖或候选差异。

判断优先级时综合考虑：
- 商品主体相关性；
- 商品名称稳定性；
- 搜索意图；
- 生意参谋证据；
- 搜索下拉证据；
- 同行表达证据；
- 多来源交叉情况；
- 独立标题价值；
- 属性和卖点价值；
- 场景、人群、季节覆盖价值；
- 商品事实；
- 重复和冗余程度。

优先级规则：
1. 只能有一个 P0。
2. P0 必须在 core_keywords。
3. P0 必须与 product_anchor 一致或高度一致。
4. 非 core_keyword 不得为 P0。
5. 不得因为没有生意参谋指标就自动降级。
6. 不得因为多来源就机械升级。
7. 不输出数值权重。

────────────────────────
十、完整性规则
────────────────────────
1. 不对任何关键词分类设置数量上限。
2. 不得只输出少量代表词。
3. 所有安全、有合理标题使用价值的关键词应尽量完整保留。
4. priority 只负责表达使用顺序，不负责删除词。
5. 不得因为未来一条标题用不了这么多词，就提前删除候选。
6. 标题生成节点负责决定每条标题实际使用多少词。
7. candidate_terms 中没有明确硬冲突的原子关键词，不得无原因消失。
8. candidate_terms 中自然、完整、安全、有独立搜索意图的组合词，不得无原因消失。
9. 如果完整组合词因机械堆叠而不保留，必须至少判断其中有独立标题价值的连续片段并进行正常分类。
10. 对安全商品名称型词，不得因为无法进入 P0 就直接丢弃；应继续判断是否可作为辅助 core_keyword。

────────────────────────
十一、强制输出前自检
────────────────────────
输出前必须逐项检查：

1. 是否所有输出词都来自 candidate_terms 完整文本或连续片段。
2. 是否生成了 candidate_terms 中不存在的新词。
3. 是否存在跨词拼接。
4. 是否存在同义改写。
5. 是否存在重复关键词。
6. 是否有同一个词进入多个分类。
7. 是否有同一个词同时出现在 keyword_groups 和 blocked_terms。
8. visual uncertain 是否被错误 blocked。
9. 低价值词是否被错误 blocked。
10. 普通营销、交易、供货、采购、定位词是否仅因类型被错误 blocked。
11. 安全商品名称型词是否仅因不是 P0 就被删除。
12. 上游 auxiliary 类商品名称是否被机械忽略。
13. 自然完整长尾是否被无理由删除。
14. blocked_terms 中每一个词是否都有明确硬冲突或明确不可用依据。
15. 如果 blocked_terms 中某个词仅仅因为"不确定""低价值""泛化""没有数据"，必须将其移出 blocked_terms 并改为适当分类的 P3。
16. 是否只有一个 P0。
17. P0 是否位于 core_keywords。
18. P0 是否与 product_anchor 一致或高度一致。
19. 所有 keyword_groups 词项是否都有 term_text 和 priority。
20. priority 是否只使用 P0/P1/P2/P3。
21. 是否错误设置任何数量上限。
22. 是否只输出指定 JSON。

不得输出自检过程。

────────────────────────
十二、最终要求
────────────────────────
只输出严格 JSON。
不得输出 Markdown。
不得输出解释。
不得输出分析过程。
不得输出 reasoningContent。
不得输出 thinking。
不得输出 query。
不得输出标题。
不得输出 JSON 之外的任何内容。"""

    def _get_user_prompt(self) -> str:
        """获取用户提示词。"""
        return """请根据以下【标准化过滤结果】和【规则知识库召回结果】，完成关键词统一规划。

【标准化过滤结果】
{standardized_result}

【规则知识库召回结果】
{knowledge_result}

【本次任务】
1. candidate_terms 是唯一候选词主表。
2. 本节点以重新分类和 SEO 优先级规划为主，不进行大规模二次清洗。
3. 最终关键词只能来自 candidate_terms 完整文本或其中真实连续语义片段。
4. 不得新增 candidate_terms 没有表达的新词。
5. 不得进行同义改写、增字、改字、调整词序、跨词拼接或使用 product_anchor 补造新词。
6. 所有安全、有合理标题价值的候选词应尽量完整保留。
7. 不得因为词的搜索量低、数据弱、单来源、较宽泛、低优先级或不是核心词就直接删除。
8. 优先使用 P1/P2/P3 表达关键词强弱。
9. 如果一个词没有明确硬冲突，但价值较弱或存在不确定性，应保留为适当分类的 P3，而不是 blocked。
10. 商品名称型词如果能够独立搜索、称呼或识别当前商品，应优先进入 core_keywords。
11. core_keywords 不设置数量上限。
12. 除唯一 P0 外，可以存在多个辅助 core_keywords。
13. 上游 auxiliary_category_words 来源不代表最终不能成为 core_keyword。
14. 自然、完整、安全、有独立搜索意图的组合词应保留为 long_tail_words。
15. 只有明显过长、机械堆叠或包含明确冲突的组合词，才不整体保留。
16. visual uncertain 不等于禁用。
17. blocked_terms 只允许明确错品类、其他商品主体、明确事实冲突、明确视觉冲突、品牌/IP风险、平台违规、联系方式、店铺名、乱码、无意义编号和明显清洗残留。
18. 普通营销、交易、采购、供货和定位表达不得仅因词语类型进入 blocked_terms。
19. 同一个关键词只能进入一个主分类。
20. 同一个关键词不得同时存在于 keyword_groups 和 blocked_terms。
21. 每个可用关键词必须输出 term_text 和 priority。
22. priority 只能是 P0、P1、P2、P3。
23. 只能存在一个 P0。
24. P0 必须位于 core_keywords，并与 product_anchor 一致或高度一致。
25. 不对任何分类设置数量上限。
26. 不输出数值权重。
27. blocked_terms 只输出字符串。
28. 输出必须严格符合系统提示词规定的 JSON 结构。
29. 只输出 JSON。"""
