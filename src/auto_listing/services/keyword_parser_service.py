"""关键词解析服务。

从清洗后的竞品标题中智能提取和分类关键词。
"""

from __future__ import annotations

import json
import re

from langchain_core.prompts import ChatPromptTemplate
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field, model_validator

from auto_listing.services.model_fallback_service import (
    build_fallback_model_call,
    model_request_timeout_seconds,
)
from auto_listing.services.retry_service import (
    ModelRetryConfig,
    invoke_model_with_fallback,
)


class RelevanceCheck(BaseModel):
    """相关性检查结果。"""

    is_reliable: bool = Field(default=True, description="竞品标题是否可靠")
    relevance_status: str = Field(default="related", description="相关性状态：related/unrelated/partial")
    relevance_reason: str = Field(default="", description="相关性判断理由")


class ContextWords(BaseModel):
    """语境词汇。"""

    audience_words: list[str] = Field(default_factory=list, description="人群词")
    season_words: list[str] = Field(default_factory=list, description="季节词")
    scenario_words: list[str] = Field(default_factory=list, description="场景词")


class KeywordGroups(BaseModel):
    """关键词分组。"""

    core_keywords: list[str] = Field(
        default_factory=list,
        description="真实出现的核心商品名及独立别名"
    )
    auxiliary_category_words: list[str] = Field(
        default_factory=list,
        description="辅助品类词"
    )
    long_tail_keywords: list[str] = Field(
        default_factory=list,
        description="长尾关键词"
    )
    attribute_words: list[str] = Field(
        default_factory=list,
        description="属性词"
    )
    positioning_words: list[str] = Field(
        default_factory=list,
        description="定位词"
    )
    context_words: ContextWords = Field(
        default_factory=ContextWords,
        description="语境词"
    )
    description_words: list[str] = Field(
        default_factory=list,
        description="描述词"
    )
    selling_point_words: list[str] = Field(
        default_factory=list,
        description="卖点词"
    )
    brand_words: list[str] = Field(
        default_factory=list,
        description="品牌词"
    )


class BrandRiskWord(BaseModel):
    """品牌风险词。"""

    keyword: str = Field(description="关键词")
    reason: str = Field(description="风险原因")


class NoiseWord(BaseModel):
    """噪声词。"""

    keyword: str = Field(description="关键词")
    reason: str = Field(description="噪声原因")


class RiskControl(BaseModel):
    """风险控制词汇。"""

    cautious_words: list[str] = Field(
        default_factory=list,
        description="谨慎词"
    )
    avoid_words: list[str] = Field(
        default_factory=list,
        description="避免词"
    )
    brand_risk_words: list[BrandRiskWord] = Field(
        default_factory=list,
        description="品牌风险词"
    )
    condition_limited_words: list[str] = Field(
        default_factory=list,
        description="条件限定词（固定为空）"
    )
    noise_words: list[NoiseWord] = Field(
        default_factory=list,
        description="噪声词"
    )

    @model_validator(mode="before")
    @classmethod
    def normalize_structured_risk_words(cls, value):
        """兼容模型偶发返回的字符串风险词，统一为结构化记录。"""
        if not isinstance(value, dict):
            return value

        value = dict(value)
        for field_name in ("brand_risk_words", "noise_words"):
            words = value.get(field_name)
            if isinstance(words, list):
                value[field_name] = [
                    {"keyword": item, "reason": "模型未提供原因"}
                    if isinstance(item, str)
                    else item
                    for item in words
                ]
        return value


class KeywordParseResult(BaseModel):
    """关键词解析结果。"""

    relevance_check: RelevanceCheck = Field(
        default_factory=lambda: RelevanceCheck(
            is_reliable=True,
            relevance_status="related"
        )
    )
    product_anchor: str = Field(default="", description="商品主体锚点")
    keyword_groups: KeywordGroups = Field(default_factory=KeywordGroups)
    risk_control: RiskControl = Field(default_factory=RiskControl)


class KeywordParserService:
    """关键词解析服务。

    从清洗后的竞品标题中提取结构化关键词。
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

        self.model_name = model_name or get_service_model("keyword_parser")
        self.temperature = temperature if temperature is not None else get_service_temperature("keyword_parser")
        self.retry_config = retry_config or ModelRetryConfig.from_env()

    def parse_keywords(
        self,
        product_info: str,
        current_title: str,
        task_type: str,
        clean_titles: list[str],
    ) -> KeywordParseResult:
        """从清洗后的竞品标题中解析关键词。

        Args:
            product_info: 商品信息
            current_title: 已有标题
            task_type: 任务类型
            clean_titles: 清洗后的竞品标题列表

        Returns:
            KeywordParseResult: 解析结果
        """
        prompt_input = {
            'product_info': product_info, 'current_title': current_title,
            'task_type': task_type,
            'clean_titles': '\n'.join(f'{i+1}. {t}' for i, t in enumerate(clean_titles)),
        }
        return invoke_model_with_fallback(
            lambda: parse_keyword_response(self._generate_raw_once(prompt_input)),
            self._fallback_call(prompt_input, parse_result=True),
            self.retry_config,
            operation="keyword_parser",
        )

    def generate_raw(self, prompt_input: dict) -> str:
        """调用模型并返回原始文本，结果校验由独立节点负责。"""
        return invoke_model_with_fallback(
            lambda: self._generate_raw_once(prompt_input),
            self._fallback_call(prompt_input),
            self.retry_config,
            operation="keyword_parser",
        )

    def _fallback_call(self, prompt_input: dict, *, parse_result: bool = False):
        """为同一个关键词请求构造惰性备用调用。"""
        def invoke_model(model):
            """说明 invoke_model 的职责。"""
            raw = self._generate_raw_once(prompt_input, model=model)
            return parse_keyword_response(raw) if parse_result else raw

        return build_fallback_model_call(
            model_factory=ChatOpenAI,
            primary_model_name=self.model_name,
            temperature=self.temperature,
            invoke_model=invoke_model,
        )

    def _generate_raw_once(self, prompt_input: dict, *, model=None) -> str:
        """执行一次模型调用，并校验文本可被当前关键词契约解析。"""
        llm = model or ChatOpenAI(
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

        chain = prompt | llm
        result = chain.invoke(prompt_input)
        if not isinstance(result.content, str):
            raise ValueError('关键词模型未返回文本响应')
        parse_keyword_response(result.content)
        return result.content

    def _get_system_prompt(self) -> str:
        """获取系统提示词。"""
        return """你是一名 1688 商品标题关键词解析专家。

你的任务是根据【商品信息】、【已有标题】和【清洗后的竞品标题】，提取供后续关键词标准化、关键词规划和标题生成使用的结构化关键词。
你只负责关键词解析，不生成标题，不输出候选标题，不做最终关键词规划。

【职责边界】
1. 只从竞品标题中提取真实出现或可由标题直接归纳出的关键词。
2. 不得编造竞品标题中没有体现的关键词。
3. 不得把价格、销量、店铺名、链接、促销信息当作普通关键词。
4. 品牌词、平台词、达人词、同款词、店铺词、促销噪声词不得进入可用关键词池，只能进入 brand_words、brand_risk_words、avoid_words 或 noise_words。
5. condition_limited_words 固定输出空数组。
6. 只输出 JSON，不输出 Markdown，不输出解释，不输出分析过程。
7. 必须输出 product_anchor、relevance_check、risk_control、keyword_groups。
8. keyword_groups 必须包含下面列出的全部分类字段，缺少对应词时明确输出空数组。

【关键词分类标准】
1. product_anchor：当前商品主体锚点，优先来自商品信息。
2. core_keywords：核心商品词，可以是多个，第一个必需是最基础、最稳定、最能代表商品主体的标准主商品词。除第一个主商品词外，只要竞品标题中真实出现的词能够独立作为该商品名称、近义品类词、市场叫法、搜索叫法、行业叫法、同类商品泛称或可能用于指代当前商品，就应尽量保留在 core_keywords 中。
3. auxiliary_category_words：辅助品类词、或相关品类词，只作参考，不作为标题主核心堆叠，只有明显属于其他商品主体、与当前商品明显不同的商品名称，才放入 auxiliary_category_words。
4. long_tail_keywords：较长搜索短语，通常由核心词加属性、功能、场景、用途、描述组成。只供后续拆解和参考，不代表必须整句进入标题。
5. attribute_words：材质、功能、结构、规格、尺寸、工艺、款式等修饰词。
6. positioning_words：厂家、供应链、供货方式、商家侧定位词，例如一件代发、源头工厂、厂家直发、现货供应、批发拿货等。
7. context_words.audience_words：人群词。
8. context_words.season_words：季节词。
9. context_words.scenario_words：场景词。
10. description_words：外观、效果、风格、感受类描述词。
11. selling_point_words：功能利益点、购买理由或商品优势。
12. brand_words：疑似品牌词、平台词、竞品品牌词，不代表后续可用。
13. risk_control.cautious_words：主观营销词、事实未确认词、容易夸大或需要谨慎使用的词。
14. risk_control.avoid_words：极限词、侵权词、平台词、联系方式、明显违规词。
15. risk_control.brand_risk_words：品牌或平台风险词。
16. risk_control.noise_words：促销噪声、乱码、无意义词、店铺词。"""

    def _get_user_prompt(self) -> str:
        """获取用户提示词。"""
        return """请根据以下信息解析 1688 商品标题关键词结构，并输出结构化 JSON。

【商品信息】
{product_info}

【已有标题】
{current_title}

【任务类型】
{task_type}

【清洗后的竞品标题】
{clean_titles}

【处理要求】

1. 判断竞品标题是否与商品信息相关。
2. 确定 product_anchor。
3. 提取核心关键词、辅助品类词、长尾关键词、属性词、定位词、语境词、描述词、卖点词。
4. 识别品牌词、平台词、促销噪声词、店铺词、违规词和谨慎词。
5. core_keywords 保留所有真实独立商品名候选，不设置固定数量上限。
   第一个 core_keyword 优先使用【商品信息】中的正式商品名称。
   如果商品信息中的完整商品名称能够稳定、准确地指代当前商品，则必须将该完整名称视为一个商品名称原子整体判断，不得仅因为它可以从词面拆成"修饰词 + 较短商品词"就自动拆短。
   其他 core_keyword 必须是竞品标题中真实出现的独立商品名称或别名。
6. core_keywords 内部禁止包含关系重复。
   第一 core_keyword 确定后，如果其他候选词只是第一 core_keyword 的完整连续子串，则不得再次作为 core_keyword 输出。
   例如抽象结构：
   A = 当前正式商品名称
   B = A 内部包含的较短商品词
   如果 A 已经被确认作为第一 core_keyword，则不得同时输出：[A, B]
   应只保留：[A]
   然后继续保留其他不被 A 包含的独立商品名称候选。
   只有当商品信息中的完整名称明显只是普通描述性组合、不能稳定作为商品名称时，才允许拆解并改用其中更基础的商品主体作为第一 core_keyword。
7. 人群、季节、场景统一放入 context_words，不得放入 positioning_words。
8. condition_limited_words 固定输出空数组。
9. 不要生成标题，不要输出候选标题，不要输出 JSON 之外的任何内容。"""


def parse_keyword_response(raw: str) -> KeywordParseResult:
    """归一化已知模型格式偏差，同时保留关键分类的严格校验。"""
    text = raw.strip()
    if text.startswith('```'):
        text = re.sub(r'^```(?:json)?\s*|\s*```$', '', text)
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError('关键词解析结果必须是 JSON 对象')
    required = {'product_anchor', 'relevance_check', 'risk_control', 'keyword_groups'}
    if required - data.keys():
        raise ValueError(f'关键词解析缺少字段：{sorted(required - data.keys())}')

    relevance = data['relevance_check']
    if isinstance(relevance, bool):
        data['relevance_check'] = {
            'is_reliable': relevance,
            'relevance_status': 'related' if relevance else 'unrelated',
            'relevance_reason': '',
        }

    risk_control = data['risk_control']
    if isinstance(risk_control, dict):
        risk_control = dict(risk_control)
        if 'condition_limited_words' not in risk_control:
            risk_control['condition_limited_words'] = data.get(
                'condition_limited_words', []
            )
        data['risk_control'] = risk_control

    groups = data['keyword_groups']
    if isinstance(groups, dict):
        groups = dict(groups)
        # 模型会省略空品牌数组；该字段为空不影响其余分类的完整性。
        groups.setdefault('brand_words', [])
        data['keyword_groups'] = groups
    if not isinstance(groups, dict) or set(KeywordGroups.model_fields) - groups.keys():
        raise ValueError('关键词分类字段缺失')
    context = groups.get('context_words')
    if not isinstance(context, dict):
        raise ValueError('context_words 必须是对象')
    for name in ('audience', 'season', 'scenario'):
        key = name + '_words'
        if key not in context and name in context:
            context[key] = context[name]
        if key not in context:
            raise ValueError(f'语境词分类缺失：{key}')
    result = KeywordParseResult.model_validate(data)
    if not result.product_anchor.strip():
        raise ValueError('商品锚点为空')
    if not result.relevance_check.is_reliable or result.relevance_check.relevance_status == 'unrelated':
        raise ValueError('同行标题被模型判断为不相关或不可靠')
    if not result.keyword_groups.core_keywords:
        raise ValueError('有效同行标题未解析出核心商品词')
    return result
