"""轻量规则知识服务。

V1 不引入 LlamaIndex/复杂向量 RAG，使用小规模固定规则库。
规则库只提供知识上下文，不重新规划关键词，不生成标题。
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class KeywordPlanningRule(BaseModel):
    """关键词规划规则。"""

    rule_id: str
    rule_type: str  # "priority" / "constraint" / "guideline"
    content: str
    examples: list[str] = Field(default_factory=list)
    version: str = "1.0"


class TitleTemplateRule(BaseModel):
    """标题模板规则。"""

    template_id: str
    template: str
    description: str
    priority: int  # 1=优先级1（最高），8=优先级8（最低）
    format_detail: str  # 详细格式说明
    applicable_scenarios: str  # 适用场景
    examples: list[str] = Field(default_factory=list)
    version: str = "1.0"


class PlatformTitleRule(BaseModel):
    """平台标题规则。"""

    rule_id: str
    platform: str = "1688"
    rule_type: str  # "hard" / "soft"
    content: str
    violation_level: str = "error"  # "error" / "warning"
    version: str = "1.0"


class RuleKnowledgeService:
    """轻量规则知识服务。

    V1 使用小规模固定规则库，不引入复杂向量 RAG。
    """

    def __init__(self):
        """初始化服务。"""
        pass

    def get_keyword_planning_rules(self, context: dict | None = None) -> list[KeywordPlanningRule]:
        """获取关键词规划规则（跨类目通用版 v1.1）。

        Args:
            context: 可选上下文

        Returns:
            关键词规划规则列表（包含核心原则、数据层级、短语形态、语义分类、拆分规则、三路数据处理、SEO优先级等）
        """
        return [
            # 0. 核心原则
            KeywordPlanningRule(
                rule_id="core_principle_product_correctness",
                rule_type="priority",
                content="商品主体正确性优先于来源和指标。SEO来源证据、商品事实证据和语义价值是不同维度，不得相互替代。",
                examples=[],
                version="1.1",
            ),
            KeywordPlanningRule(
                rule_id="core_principle_evidence_transfer",
                rule_type="constraint",
                content="生意参谋指标只属于对应的完整关键词，不得转移给相近词、拆分词或同义词。搜索下拉没有点击率和转化率是正常情况。",
                examples=[],
                version="1.1",
            ),
            KeywordPlanningRule(
                rule_id="core_principle_no_fake_data",
                rule_type="constraint",
                content="不得伪造平台数据、市场指标、来源、排名或商品事实。规则必须跨类目通用，不得针对单一商品写死。",
                examples=[],
                version="1.1",
            ),

            # 1. 数据层级
            KeywordPlanningRule(
                rule_id="data_level_complete_word",
                rule_type="guideline",
                content="完整来源词是上游真实获得的原始关键词，必须保留原始文本、来源、排名、真实指标和上游风险信息。完整来源词不因拆分而丢失。",
                examples=[],
                version="1.1",
            ),
            KeywordPlanningRule(
                rule_id="data_level_semantic_unit",
                rule_type="guideline",
                content="语义单元是能够在标题中独立承担语义作用的最小有效片段。可来自独立候选词或从完整长词中拆出的连续片段。",
                examples=["商品主体", "属性", "描述", "卖点", "场景"],
                version="1.1",
            ),
            KeywordPlanningRule(
                rule_id="data_level_direct_evidence",
                rule_type="guideline",
                content="直接证据：某个词本身真实存在于候选词主表中，并拥有自己的来源、排名或指标。直接证据只能归属于该词自身。",
                examples=[],
                version="1.1",
            ),
            KeywordPlanningRule(
                rule_id="data_level_derived_evidence",
                rule_type="guideline",
                content="派生证据：某个片段只存在于较长完整词中，是从父短语拆出的语义成分。派生词可记录父短语支持，但不拥有父短语的直接市场指标，不得伪造直接来源。",
                examples=[],
                version="1.1",
            ),

            # 2. 完整词的短语形态判断
            KeywordPlanningRule(
                rule_id="phrase_type_atomic",
                rule_type="guideline",
                content="原子词能够独立承担一个主要语义角色（商品主体、单一属性、单一卖点、单一场景等）。原子词不应为了增加拆分数量而继续机械拆分。",
                examples=["手套", "塑料", "保暖"],
                version="1.1",
            ),
            KeywordPlanningRule(
                rule_id="phrase_type_combination",
                rule_type="guideline",
                content="组合词由两个或多个具有独立意义的语义成分构成，通常表达完整搜索意图。常见结构：商品主体+属性、场景+商品主体、属性+商品主体+卖点等。组合词可以整体保留，也可以拆出可复用语义单元。",
                examples=["塑料收纳盒", "夏季短袖T恤", "防滑浴室拖鞋"],
                version="1.1",
            ),
            KeywordPlanningRule(
                rule_id="phrase_type_product_alias",
                rule_type="guideline",
                content="商品别名能够独立回答'当前销售的商品是什么'，并与商品锚点指向同一可销售商品。判断依据：行业内稳定使用、与商品结构和用途一致、不增加新的材质/规格/功能/场景。不得仅因为词中包含商品锚点的部分文字，就认定为商品别名。",
                examples=["马铃薯与土豆", "棉服与棉袄"],
                version="1.1",
            ),
            KeywordPlanningRule(
                rule_id="phrase_type_adjacent_product",
                rule_type="constraint",
                content="相邻商品词、辅助品类词和其他商品主体通常可以独立指向另一种商品，商品形态/用途/结构可能不同，只是与当前商品存在搭配/替代/邻近关系。处理原则：有行业参考价值但无法确认同一主体→仅供参考；明确属于另一商品或错品类→禁用。",
                examples=["文件盒 vs 文件架", "收纳盒 vs 储物箱"],
                version="1.1",
            ),

            # 3. 语义分类规则
            KeywordPlanningRule(
                rule_id="semantic_core_keywords",
                rule_type="guideline",
                content="核心关键词表示当前实际销售的商品主体，能够独立回答'当前销售的商品是什么？'。可包括：商品锚点、标准商品名、稳定行业别名、用户常用且指向同一商品的名称。主核心词通常只有一个，可以存在多个次核心词或商品别名。",
                examples=["收纳盒", "T恤", "手套"],
                version="1.1",
            ),
            KeywordPlanningRule(
                rule_id="semantic_attribute_words",
                rule_type="guideline",
                content="属性词描述商品的客观特征：材质、颜色、尺寸、规格、结构、形态、工艺、包装、安装方式、适配方式、可直接验证的设计特征。属性词不得承担商品主体。独立商品名称、相邻商品名称、功能结果、使用收益、纯营销词、场景词通常不是属性词。",
                examples=["塑料", "纯棉", "不锈钢", "500ml"],
                version="1.1",
            ),
            KeywordPlanningRule(
                rule_id="semantic_description_words",
                rule_type="guideline",
                content="描述词表达外观感受、风格或帮助理解商品的自然描述。可客观验证的结构/材质/颜色/规格→属性词；主观感受/风格/自然描述→描述词。",
                examples=["简约", "ins风", "复古"],
                version="1.1",
            ),
            KeywordPlanningRule(
                rule_id="semantic_selling_point_words",
                rule_type="guideline",
                content="卖点词表达商品功能、使用效果、便利性、使用体验、解决问题能力、购买理由。功能和效果不得误归营销词。行业高频功能词即使没有生意参谋指标，也可能具有高SEO价值。图片无法直接确认不等于功能词一定不可用。",
                examples=["防滑", "保暖", "防水", "大容量"],
                version="1.1",
            ),
            KeywordPlanningRule(
                rule_id="semantic_marketing_words",
                rule_type="guideline",
                content="营销词表达交易、促销和采购方式：批发、采购、现货、拿样、起订、促销、特价、直销。营销词不表示商品自身功能。",
                examples=["批发", "现货", "一件代发", "包邮"],
                version="1.1",
            ),
            KeywordPlanningRule(
                rule_id="semantic_positioning_words",
                rule_type="guideline",
                content="定位词表达供给方身份、供应链和履约能力：厂家、源头、定制、代发、供应商、工厂、OEM、ODM。定位词必须有真实业务条件支持。",
                examples=["厂家直发", "源头工厂", "定制"],
                version="1.1",
            ),
            KeywordPlanningRule(
                rule_id="semantic_audience_words",
                rule_type="guideline",
                content="人群词表示适用对象或购买对象：年龄层、性别、职业、家庭角色、特定使用对象。人群词不得与商品实际适用对象冲突。",
                examples=["儿童", "学生", "男士", "女士"],
                version="1.1",
            ),
            KeywordPlanningRule(
                rule_id="semantic_season_words",
                rule_type="guideline",
                content="季节词表示春夏秋冬、节令、特定时间段、季节性使用需求。只有商品存在明确季节性搜索价值时，季节词才应获得较高优先级。",
                examples=["夏季", "冬季", "春秋"],
                version="1.1",
            ),
            KeywordPlanningRule(
                rule_id="semantic_scenario_words",
                rule_type="guideline",
                content="场景词表示商品使用位置、生活环境、活动情境或适用场合。不同场景可以同时成立，不得机械互斥。场景词没有生意参谋指标不等于低价值。场景必须与商品用途合理相关。",
                examples=["浴室", "户外", "办公", "宿舍"],
                version="1.1",
            ),

            # 4. 长词拆分规则
            KeywordPlanningRule(
                rule_id="split_continuous_principle",
                rule_type="constraint",
                content="拆分片段必须是原词中的真实连续文字，不增字、不改写、不进行同义替换、不补造原词中不存在的词、不将不连续文字拼接成新词。",
                examples=[],
                version="1.1",
            ),
            KeywordPlanningRule(
                rule_id="split_independent_value",
                rule_type="guideline",
                content="只有能够独立承担标题语义的片段才应输出。判断标准：能独立表示商品主体/属性/描述/卖点/场景等、能够自然进入标题、对其他标题方向具有复用价值、不是无意义残片、不是为了凑数量而生成。",
                examples=[],
                version="1.1",
            ),
            KeywordPlanningRule(
                rule_id="split_preserve_original",
                rule_type="guideline",
                content="拆分不等于删除原词。完整词可以：整体保留并同时拆分、只保留完整词、完整词仅供参考但保留内部片段、完整词和片段都无价值时禁用。",
                examples=[],
                version="1.1",
            ),
            KeywordPlanningRule(
                rule_id="split_existing_word_association",
                rule_type="constraint",
                content="拆出的片段已经存在于候选词主表时：不重复创建同文本派生词、关联已有候选词、使用已有词自己的来源和指标、父长词只提供额外支持。",
                examples=[],
                version="1.1",
            ),
            KeywordPlanningRule(
                rule_id="split_derived_word",
                rule_type="guideline",
                content="拆出的片段不在候选词主表时：可以作为派生语义词输出、必须记录父词、不得伪造直接来源、不得继承父词的生意参谋指标、可依据父词价值/片段语义/商品相关性规划优先级。",
                examples=[],
                version="1.1",
            ),

            # 5. 三路数据不对称处理
            KeywordPlanningRule(
                rule_id="source_sycm_metrics",
                rule_type="guideline",
                content="生意参谋提供市场和交易证据（搜索热度、点击表现、转化表现等）。高分是强证据，但不等于商品主体正确。商品主体冲突、事实冲突或错品类时，指标再高也不能保留。指标只属于对应完整词，拆分片段不继承直接指标。",
                examples=[],
                version="1.1",
            ),
            KeywordPlanningRule(
                rule_id="source_dropdown",
                rule_type="guideline",
                content="搜索下拉提供用户真实搜索表达证据，通常没有点击率和转化率。下拉来源本身就是搜索意图证据，没有市场指标不能按零价值处理。商品相关、意图明确、表达自然的下拉词可以获得高优先级。",
                examples=[],
                version="1.1",
            ),
            KeywordPlanningRule(
                rule_id="source_peer_frequency",
                rule_type="guideline",
                content="同行高频提供行业标题表达和类目常用词证据。没有生意参谋指标不等于低价值。行业内稳定出现的商品主体、属性、卖点和场景词可以获得高优先级。同行词必须结合商品锚点、图片、商品信息和风险判断。",
                examples=[],
                version="1.1",
            ),
            KeywordPlanningRule(
                rule_id="source_multi_cross",
                rule_type="guideline",
                content="同一完整词出现在多个来源时，可以增强搜索表达可靠性和市场证据完整度。但不等于：必须成为主核心词、必须获得最高优先级、可以忽略商品事实冲突、可以把指标转移给其他词。",
                examples=[],
                version="1.1",
            ),
            KeywordPlanningRule(
                rule_id="source_missing_metrics",
                rule_type="constraint",
                content="某个词缺少生意参谋指标时：不得把缺失当作零价值、仍可根据下拉/同行/商品相关性/语义价值获得高优先级、不得伪造默认点击率/转化率/搜索指数、高优先级必须来源于真实语义和来源证据。",
                examples=[],
                version="1.1",
            ),

            # 6. 1688标题SEO规划维度
            KeywordPlanningRule(
                rule_id="seo_product_relevance",
                rule_type="priority",
                content="商品主体相关性判断词是否准确指向当前销售商品。判断顺序：与商品锚点完全一致 > 稳定商品别名 > 商品主体与有效属性/卖点/场景形成的组合词 > 相关但偏宽泛表达 > 相邻商品或可能品类偏移 > 明确错品类。商品主体相关性不能被市场指标覆盖。",
                examples=[],
                version="1.1",
            ),
            KeywordPlanningRule(
                rule_id="seo_search_intent_value",
                rule_type="guideline",
                content="高价值搜索表达通常具有：明确商品主体、明确属性或功能需求、明确场景、明确适用人群、自然完整的搜索表达、用户可直接输入搜索框的形式。机械堆叠、主体不清和语义残缺会降低搜索意图价值。",
                examples=[],
                version="1.1",
            ),
            KeywordPlanningRule(
                rule_id="seo_independent_value",
                rule_type="guideline",
                content="独立核心词、重要商品别名、强卖点、关键属性、强场景、高价值完整长尾、能覆盖新搜索方向的词通常具有较高独立价值。与更优词完全重复、只改变语序、过于宽泛、只能依赖其他词才能成立的词通常价值较低。",
                examples=[],
                version="1.1",
            ),

            # 7. SEO优先级业务规则
            KeywordPlanningRule(
                rule_id="priority_p0",
                rule_type="priority",
                content="P0表示当前商品的主核心搜索词。规则：通常只有一个、与商品锚点一致或高度一致、最直接回答当前销售的商品是什么、不依赖额外属性/场景/功能才能成立、单一来源也可以是P0、高指标长尾不能替代主核心词成为P0。",
                examples=[],
                version="1.1",
            ),
            KeywordPlanningRule(
                rule_id="priority_p1",
                rule_type="guideline",
                content="P1表示标题SEO高优先词，可以包括：高价值商品别名、强市场证据的完整长尾、搜索意图明确的下拉词、重要卖点、关键属性、强场景、与商品高度相关且具有独立表达价值的同行词、多个高价值父短语支持的关键派生词。P1不要求必须具有生意参谋指标。",
                examples=[],
                version="1.1",
            ),
            KeywordPlanningRule(
                rule_id="priority_p2",
                rule_type="guideline",
                content="P2表示正常有效词。特征：与商品相关、可以自然进入标题、具有一定搜索或表达价值、但市场证据/覆盖价值/购买理由/独立性弱于P1、可用于补充标题方向。",
                examples=[],
                version="1.1",
            ),
            KeywordPlanningRule(
                rule_id="priority_p3",
                rule_type="guideline",
                content="P3表示低优先补充词或参考词。常见情况：表达范围较窄、与更优词重复较高、事实支持较弱、适配条件较强、商品主体偏宽泛、独立搜索价值有限、完整词整体不宜直接使用但内部片段有价值、纯派生词支持较少且独立价值一般。",
                examples=[],
                version="1.1",
            ),
            KeywordPlanningRule(
                rule_id="priority_p4",
                rule_type="constraint",
                content="P4表示不进入正常标题选择。包括：明确错品类、商品主体冲突、事实明确冲突、品牌或IP风险、平台违规表达、噪声/乱码/异常符号、明显虚假或绝对化承诺、无法自然用于标题且没有有效片段、与更优词完全重复且没有独立价值。",
                examples=[],
                version="1.1",
            ),

            # 8. 可用性业务规则
            KeywordPlanningRule(
                rule_id="usability_normal_pool",
                rule_type="guideline",
                content="可进入正常词池条件：商品主体准确、语义自然、有明确搜索或表达价值、无明确商品事实冲突、无品牌/合规/噪声风险、普通场景/普通功能/行业常用表达与商品结构兼容、完整词或拆分词能够自然用于标题。图片无法直接确认不等于自动不可用。",
                examples=[],
                version="1.1",
            ),
            KeywordPlanningRule(
                rule_id="usability_reference_only",
                rule_type="guideline",
                content="仅供参考情况：完整词过长或机械堆叠但内部片段有价值、可能是相邻商品词但有行业参考价值、关键硬事实不足、材质/尺寸/产地/品牌/适配范围无法确认、功能承诺较强但只有同行表达而缺少商品支持、与高优先词高度重复、纯派生词支持不足、商品主体偏宽泛直接使用可能引起品类偏移。",
                examples=[],
                version="1.1",
            ),
            KeywordPlanningRule(
                rule_id="usability_blocked",
                rule_type="constraint",
                content="明确禁用情况：明显错品类、明确指向另一商品主体、商品信息或图片明确否定、品牌/IP/权利风险、平台违规、噪声/乱码/异常字符、虚假/绝对化/不可成立的承诺、原词和内部片段都无合理价值。",
                examples=[],
                version="1.1",
            ),

            # 9. 冲突优先级
            KeywordPlanningRule(
                rule_id="conflict_priority",
                rule_type="priority",
                content="当证据发生冲突时：明确商品事实冲突高于搜索和市场证据 > 商品锚点高于同行辅助品类表达 > 对应完整词的直接指标高于相近词的间接推断 > 多模态明确可见事实高于单纯同行表达。图片无法确认不等于冲突。生意参谋高指标不能纠正错品类。无明确冲突时应保留具有合理搜索价值的词，避免过度禁用。",
                examples=[],
                version="1.1",
            ),
        ]

    def get_title_template_rules(self, context: dict | None = None) -> list[TitleTemplateRule]:
        """获取标题模板规则（8个优先级）。

        Args:
            context: 可选上下文

        Returns:
            标题模板规则列表（按优先级排序）
        """
        return [
            TitleTemplateRule(
                template_id="priority_1_search_coverage",
                template="品类叫法A（核心词S） + 属性/规格 + 长尾词 + 场景/风格 + 品类叫法B（核心词B）",
                description="优先级1：搜索覆盖最大化型",
                priority=1,
                format_detail="每个段覆盖不同搜索维度，头尾各放一个核心词变体，最大化搜索入口覆盖",
                applicable_scenarios="适用面最广，大多数产品优先考虑此格式",
                examples=["收纳盒 塑料透明 桌面整理 简约ins风 储物盒"],
            ),
            TitleTemplateRule(
                template_id="priority_2_broad_precise",
                template="泛搜词叫法A + 属性/描述 + 长尾词 + 其他词 + 精搜词叫法B",
                description="优先级2：泛搜+精搜双入口型",
                priority=2,
                format_detail="首段泛搜词抢曝光，收尾精搜词抢转化",
                applicable_scenarios="S级词竞争大但长尾词有转化优势时优先",
                examples=["T恤 纯棉短袖 夏季薄款 圆领 体恤衫"],
            ),
            TitleTemplateRule(
                template_id="priority_3_word_match",
                template="属性+品类 + 规格/功能 + 长尾词 + 场景/描述 + 收尾核心词",
                description="优先级3：分词匹配优先型",
                priority=3,
                format_detail="属性词粘在品类词前面形成紧密词组，匹配权重更高",
                applicable_scenarios="属性词和品类词的紧密组合搜索量高时优先",
                examples=["不锈钢铰链 橱柜门 加厚静音 家用五金 合页"],
            ),
            TitleTemplateRule(
                template_id="priority_4_precise_front",
                template="高转化长尾词叫法A（内含一个核心词） + 其他词 + 属性/描述 + 其他词 + 泛搜词叫法B",
                description="优先级4：精搜前置渗透型",
                priority=4,
                format_detail="高转化长尾词放首段抢精准流量，S级泛搜词放尾段兜底",
                applicable_scenarios="S级词竞争过于激烈、需要错位竞争时使用",
                examples=["桌面收纳盒 塑料透明 简约北欧风 化妆品 储物盒"],
            ),
            TitleTemplateRule(
                template_id="priority_5_attribute_front",
                template="属性词 + S级核心词 + 长尾词 + 场景/描述 + 收尾核心词",
                description="优先级5：属性词前置型",
                priority=5,
                format_detail="属性词独立成段放首位，核心词放尾段",
                applicable_scenarios="属性词本身搜索量很高时使用",
                examples=["纯棉 T恤 短袖圆领 夏季薄款 男士体恤"],
            ),
            TitleTemplateRule(
                template_id="priority_6_scenario_front",
                template="场景词 + S级核心词 + 长尾词 + 属性/描述 + 收尾核心词",
                description="优先级6：场景词前置型",
                priority=6,
                format_detail="场景词放首位，核心词放尾段",
                applicable_scenarios="场景词搜索量高或季节性商品时使用",
                examples=["夏季 T恤 短袖圆领 纯棉薄款 男士体恤"],
            ),
            TitleTemplateRule(
                template_id="priority_7_audience_embedded",
                template="S级/长尾词 + 属性词 + 品类细分 + 场景+人群 + 收尾核心词",
                description="优先级7：人群词渗透型",
                priority=7,
                format_detail="人群词嵌入中后段，不影响头尾核心权重",
                applicable_scenarios="人群/场景差异大、买家习惯带人群意图搜索时使用",
                examples=["T恤 纯棉短袖 圆领体恤 学生男士 夏季上衣"],
            ),
            TitleTemplateRule(
                template_id="priority_8_simplified",
                template="S级/长尾词 + 属性词 + 中段 + 收尾核心词/B级/定位词",
                description="优先级8：精简型",
                priority=8,
                format_detail="缩减段数，头尾仍各放核心词，不硬凑",
                applicable_scenarios="关键词总量不足时使用",
                examples=["收纳盒 塑料透明 桌面整理 储物盒"],
            ),
        ]

    def get_platform_title_rules(self, context: dict | None = None) -> list[PlatformTitleRule]:
        """获取平台标题规则（1688）。

        Args:
            context: 可选上下文

        Returns:
            平台标题规则列表
        """
        return [
            # 1. 长度规则
            PlatformTitleRule(
                rule_id="title_length_30_chinese",
                rule_type="hard",
                content="标题长度必须严格等于30个汉字（60字符单位）。中文汉字=2字符单位，英文字母/阿拉伯数字=1字符单位。不能多也不能少。",
                violation_level="error",
            ),
            PlatformTitleRule(
                rule_id="length_usage_principle",
                rule_type="soft",
                content="标题应充分利用可用长度，但不能为了写满而堆砌无关词、重复词、符号或空格。",
                violation_level="warning",
            ),
            PlatformTitleRule(
                rule_id="no_punctuation",
                rule_type="hard",
                content="标题不得使用空格、换行、制表符、标点符号、装饰符、emoji表情或无意义分隔符，词组必须直接自然衔接。",
                violation_level="error",
            ),

            # 2. 基础要求
            PlatformTitleRule(
                rule_id="must_have_product_name",
                rule_type="hard",
                content="标题必须有明确商品名称，至少包含1个明确的核心商品词。",
                violation_level="error",
            ),
            PlatformTitleRule(
                rule_id="single_product_subject",
                rule_type="hard",
                content="标题必须围绕一个清晰商品主体展开。允许1个主核心词+最多1个辅助商品词，不得并列多个不同商品主体。",
                violation_level="error",
            ),
            PlatformTitleRule(
                rule_id="consistency_with_image",
                rule_type="hard",
                content="标题必须与图片、类目、属性、详情一致。标题中的商品名称、材质、规格、功能等必须能被商品图片、类目、属性、SKU、详情页支撑。",
                violation_level="error",
            ),
            PlatformTitleRule(
                rule_id="concise_and_clear",
                rule_type="soft",
                content="标题要简洁明了，一眼能看懂商品是什么，核心属性靠近商品词，词与词之间能自然组成短语。",
                violation_level="warning",
            ),

            # 3. 核心规则
            PlatformTitleRule(
                rule_id="head_tail_weight",
                rule_type="priority",
                content="搜索引擎从标题头尾两端往中间切词匹配，头尾权重最高。头尾应放核心词，不浪费头尾高权重。",
                violation_level="warning",
            ),
            PlatformTitleRule(
                rule_id="s_b_isolation",
                rule_type="constraint",
                content="S级核心词与B级核心词必须隔离，中间必须有其他词隔开，不能直接相邻。",
                violation_level="error",
            ),
            PlatformTitleRule(
                rule_id="natural_fluency",
                rule_type="hard",
                content="标题必须自然通顺，关键词之间存在合理修饰关系。不能为了堆关键词导致读不通。",
                violation_level="error",
            ),
            PlatformTitleRule(
                rule_id="limit_positioning_marketing",
                rule_type="guideline",
                content="定位词/营销词限制：仅当有效果关键词不够时才使用定位词/营销词补位，有足够关键词时不主动添加。",
                violation_level="warning",
            ),

            # 4. 关键词堆砌判定
            PlatformTitleRule(
                rule_id="no_category_stacking",
                rule_type="hard",
                content="禁止关键词堆砌。核心标准：标题中的品类词必须都指向同一个明确的商品。不得连续堆叠多个同义商品词、不同品类词、上下位词。",
                violation_level="error",
            ),
            PlatformTitleRule(
                rule_id="no_attribute_stacking",
                rule_type="hard",
                content="禁止属性词堆砌。不得同一维度属性连续罗列过多，不得多个属性机械并列无修饰关系。",
                violation_level="error",
            ),
            PlatformTitleRule(
                rule_id="no_marketing_stacking",
                rule_type="hard",
                content="禁止营销词堆砌。不得连续出现多个促销、供货、服务、优惠表达，不得营销词重复表达相同意思。",
                violation_level="error",
            ),

            # 5. 禁用内容
            PlatformTitleRule(
                rule_id="no_contact_info",
                rule_type="hard",
                content="禁止联系方式。标题中不得出现电话号码、邮箱、社交账号、二维码提示、外部平台名称或外部交易引导。",
                violation_level="error",
            ),
            PlatformTitleRule(
                rule_id="no_illegal_content",
                rule_type="hard",
                content="禁止违法违规内容。不得出现违法、淫秽、色情、赌博、暴力、恐怖、诈骗、歧视、侮辱、诽谤等内容。",
                violation_level="error",
            ),
            PlatformTitleRule(
                rule_id="no_false_advertising",
                rule_type="hard",
                content="禁止虚假宣传和夸大表达。不得使用绝对化用语、无依据的承诺、贬低对比、与实际不一致的功能材质规格。",
                violation_level="error",
            ),
            PlatformTitleRule(
                rule_id="no_infringement",
                rule_type="hard",
                content="禁止侵权表达。不得不当使用他人商标权、著作权、专利权、肖像权、知名IP权益。品牌、IP、作品、角色等权利归属不明确的词，默认不进入标题。",
                violation_level="error",
            ),
            PlatformTitleRule(
                rule_id="no_cheating_chars",
                rule_type="hard",
                content="禁止作弊字符和异常表达。不得通过错别字、同音字、拼音、无意义字母、特殊符号、间隔符等方式规避平台识别或搜索作弊。",
                violation_level="error",
            ),
            PlatformTitleRule(
                rule_id="no_external_trade",
                rule_type="hard",
                content="禁止诱导第三方交易。不得引导买家绕开平台沟通、支付、成交或履约。",
                violation_level="error",
            ),

            # 6. 一致性要求
            PlatformTitleRule(
                rule_id="consistency_with_category",
                rule_type="hard",
                content="标题商品主体必须与发布类目一致。不得把商品放在一个类目，却在标题中写成另一个类目商品。",
                violation_level="error",
            ),
            PlatformTitleRule(
                rule_id="consistency_with_sku",
                rule_type="hard",
                content="若商品SKU中存在多个规格或组合，标题只能概括真实共同属性，不得把某个SKU独有属性写成整条商品都具备的属性。",
                violation_level="error",
            ),
            PlatformTitleRule(
                rule_id="consistency_with_trade_policy",
                rule_type="hard",
                content="标题中的现货、定制、批发、起订、发货、包邮、拿样、代发等表达，必须与商品实际交易政策一致。",
                violation_level="error",
            ),

            # 7. 通顺性要求
            PlatformTitleRule(
                rule_id="natural_phrase_combination",
                rule_type="soft",
                content="标题应是自然短语组合，不是关键词列表。标题应像一个自然的商品名称短语。",
                violation_level="warning",
            ),
            PlatformTitleRule(
                rule_id="avoid_mechanical_words",
                rule_type="soft",
                content="避免机械串词。多个词之间应有语义关系，读起来不别扭，词序不导致修饰对象不清。",
                violation_level="warning",
            ),
            PlatformTitleRule(
                rule_id="avoid_slogan",
                rule_type="soft",
                content="避免口号化。标题应以商品信息为中心，不应写成宣传语、不应使用口号、主观夸赞、情绪化表达。",
                violation_level="warning",
            ),

            # 8. 差异化要求
            PlatformTitleRule(
                rule_id="no_direct_copy",
                rule_type="hard",
                content="不得直接复制同行标题。标题可以参考行业常见表达，但不得直接复制。",
                violation_level="error",
            ),
            PlatformTitleRule(
                rule_id="different_products_different_titles",
                rule_type="hard",
                content="不同商品标题不能高度相似。同店铺不同商品之间，标题应体现真实差异。",
                violation_level="error",
            ),
            PlatformTitleRule(
                rule_id="no_repeat_distribution",
                rule_type="hard",
                content="不得通过替换少量无关词重复铺货。如果多个商品本质相同，只在标题中替换非关键修饰词，容易形成重复铺货风险。",
                violation_level="error",
            ),

            # 9. 重写触发条件
            PlatformTitleRule(
                rule_id="rewrite_triggers",
                rule_type="hard",
                content="出现以下任一情况必须重写：无明确商品名称、多个商品主体、包含联系方式、侵权词、虚假宣传、明显堆砌、作弊字符、超过或少于30个汉字、过短缺少核心属性、语义不通顺、候选高度重复。",
                violation_level="error",
            ),
        ]

    def format_rules_for_prompt(
        self,
        keyword_rules: list[KeywordPlanningRule] | None = None,
        template_rules: list[TitleTemplateRule] | None = None,
        platform_rules: list[PlatformTitleRule] | None = None,
    ) -> str:
        """格式化规则为 Prompt 文本。

        Args:
            keyword_rules: 关键词规划规则
            template_rules: 模板规则
            platform_rules: 平台规则

        Returns:
            格式化后的规则文本
        """
        sections = []

        if keyword_rules:
            kw_text = "## 关键词规划规则\n\n"
            for keyword_rule in keyword_rules:
                kw_text += f"**[{keyword_rule.rule_id}] {keyword_rule.content}**\n"
                if keyword_rule.examples:
                    kw_text += f"示例: {', '.join(keyword_rule.examples)}\n"
                kw_text += "\n"
            sections.append(kw_text)

        if template_rules:
            tmpl_text = "## 标题模板规则（按优先级排序）\n\n"
            for template_rule in sorted(template_rules, key=lambda x: x.priority):
                tmpl_text += f"**{template_rule.description}**\n"
                tmpl_text += f"格式: {template_rule.template}\n"
                tmpl_text += f"详情: {template_rule.format_detail}\n"
                tmpl_text += f"适用场景: {template_rule.applicable_scenarios}\n"
                if template_rule.examples:
                    tmpl_text += f"示例: {template_rule.examples[0]}\n"
                tmpl_text += "\n"
            sections.append(tmpl_text)

        if platform_rules:
            plat_text = "## 平台规则 (1688)\n\n"
            for platform_rule in platform_rules:
                plat_text += f"**[{platform_rule.rule_type.upper()}] {platform_rule.content}**\n"
                plat_text += "\n"
            sections.append(plat_text)

        return "\n".join(sections)
