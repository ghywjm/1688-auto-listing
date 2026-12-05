"""关键词输入标准化服务（v3_candidate_terms）。

完整实现三路关键词输入的解析、清洗、去重、来源合并、指标保留。
对应工作流中的"关键词输入标准化节点"。
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class SourceDetail(BaseModel):
    """来源详情。"""

    source: str = Field(description="来源标识")
    source_cn: str = Field(description="来源中文名")
    records: list[dict] = Field(default_factory=list, description="原始记录")


class CandidateTerm(BaseModel):
    """候选词主表中的单个词条。"""

    term_id: str = Field(description="词条ID")
    term_text: str = Field(description="词条原文")
    normalized_text: str = Field(description="归一化文本（用于去重）")

    sources: list[str] = Field(default_factory=list, description="来源列表")
    source_cn: list[str] = Field(default_factory=list, description="来源中文列表")
    origin_types: list[str] = Field(default_factory=list, description="来源类型")

    source_detail: dict[str, SourceDetail] = Field(
        default_factory=dict,
        description="各来源详情"
    )

    raw_records: list[dict] = Field(default_factory=list, description="原始记录列表")

    planning_status: str = Field(
        default="candidate",
        description="规划状态：candidate/needs_semantic_review/excluded_by_upstream"
    )
    direct_use_mode: str = Field(
        default="needs_planning",
        description="直接使用模式：needs_planning/blocked_by_upstream"
    )

    upstream_exclusion_hit: bool = Field(default=False, description="是否命中上游排除")
    upstream_review_hit: bool = Field(default=False, description="是否命中上游审核")

    exclusion_reason: str = Field(default="", description="排除原因")
    exclusion_source: str = Field(default="", description="排除来源")
    review_reason: str = Field(default="", description="审核原因")
    review_source: str = Field(default="", description="审核来源")

    standardizer_note: str = Field(
        default="标准化节点仅保留来源证据，最终词类、等级、权重和标题位置由后续关键词统一规划模型节点判断"
    )


class ExcludedTerm(BaseModel):
    """排除词。"""

    term_text: str
    keyword: str
    normalized_text: str
    source: str
    source_cn: str
    status: str
    can_enter_title: bool = False
    reason: str
    detail: dict = Field(default_factory=dict)


class ReviewTerm(BaseModel):
    """待审核词。"""

    term_text: str
    keyword: str
    normalized_text: str
    source: str
    source_cn: str
    status: str
    can_enter_title: bool | None = None
    reason: str
    detail: dict = Field(default_factory=dict)


class RiskControlWord(BaseModel):
    """风险控制词。"""

    keyword: str
    reason: str = ""


class ConditionLimitedWord(BaseModel):
    """条件限制词。"""

    keyword: str
    condition_type: str
    reason: str = ""


class SafeBrandWord(BaseModel):
    """安全品牌词。"""

    keyword: str
    can_enter_title: bool = True
    source: str = ""


class RiskControl(BaseModel):
    """风险控制信息。"""

    cautious_words: list[str] = Field(default_factory=list)
    avoid_words: list[str] = Field(default_factory=list)
    brand_risk_words: list[RiskControlWord] = Field(default_factory=list)
    condition_limited_words: list[ConditionLimitedWord] = Field(default_factory=list)
    noise_words: list[RiskControlWord] = Field(default_factory=list)


class ProductContext(BaseModel):
    """商品上下文。"""

    input_product_info: str = ""
    highfreq_product_anchor: str = ""
    sycm_product_info: str = ""
    dropdown_product_name: str = ""
    final_product_anchor: str = ""
    anchor_priority: str = "input_product_info > highfreq_product_anchor > sycm_product_info > dropdown_product_name"
    note: str = "final_product_anchor 仅作为后续语义判断锚点，不等同于最终标题核心词"


class KeywordGroups(BaseModel):
    """关键词分组（兼容视图）。"""

    core_keywords: list[str] = Field(default_factory=list)
    auxiliary_category_words: list[str] = Field(default_factory=list)
    long_tail_keywords: list[str] = Field(default_factory=list)
    attribute_words: list[str] = Field(default_factory=list)
    context_words: dict = Field(default_factory=lambda: {
        "audience": [],
        "season": [],
        "scenario": []
    })
    description_words: list[str] = Field(default_factory=list)
    selling_point_words: list[str] = Field(default_factory=list)
    positioning_words: list[str] = Field(default_factory=list)
    brand_words: list[str] = Field(default_factory=list)


class CompetitorStatus(BaseModel):
    """竞品状态。"""

    is_reliable: bool | None = None
    relevance_status: str = ""
    relevance_reason: str = ""


class SourceStats(BaseModel):
    """来源统计。"""

    candidate_term_count: int = 0
    original_candidate_term_count: int = 0
    active_candidate_count: int = 0
    needs_review_candidate_count: int = 0
    excluded_by_upstream_candidate_count: int = 0
    competitor_unique_count: int = 0
    dropdown_unique_count: int = 0
    sycm_unique_count: int = 0
    multi_source_term_count: int = 0
    excluded_term_count: int = 0
    review_term_count: int = 0
    risk_control_count: dict = Field(default_factory=dict)
    observed_pattern_count: int = 0
    safe_brand_count: int = 0


class StandardizedResult(BaseModel):
    """标准化结果。"""

    success: bool = True
    node_name: str = "keyword_input_standardizer"
    schema_version: str = "v3_candidate_terms_context_words"

    product_name: str = ""
    product_anchor: str = ""
    product_context: ProductContext

    safe_brand_words: list[SafeBrandWord] = Field(default_factory=list)

    candidate_terms: list[CandidateTerm] = Field(default_factory=list)
    excluded_terms: list[ExcludedTerm] = Field(default_factory=list)
    review_terms: list[ReviewTerm] = Field(default_factory=list)

    risk_control: RiskControl
    keyword_groups: KeywordGroups
    keyword_groups_note: str = "keyword_groups 为标准化节点根据来源字段派生的兼容视图，仅供参考，不代表最终关键词等级和标题权重"

    observed_competitor_patterns: list[dict] = Field(default_factory=list)

    competitor_status: CompetitorStatus
    source_stats: SourceStats
    fallback_info: dict = Field(default_factory=dict)

    output_order_note: str = "candidate_terms 的输出顺序仅用于压缩上下文和提升可读性，不代表平台搜索权重、下拉排序或标题优先级"

    warnings: list[str] = Field(default_factory=list)


class CandidateTermsStandardizer:
    """关键词输入标准化服务。

    功能：
    1. 三路关键词输入的解析、清洗、去重、来源合并、指标保留
    2. 不做最终关键词等级判断
    3. 不做最终标题权重计算
    4. 不生成标题

    三路来源：
    - competitor：同行高频词分析
    - dropdown：搜索下拉框
    - sycm：生意参谋相关性过滤结果
    """

    MAX_CANDIDATE_TERMS = 160
    MAX_EXCLUDED_TERMS = 100
    MAX_REVIEW_TERMS = 100

    def __init__(self):
        """初始化标准化器。"""
        self.candidate_map: dict[str, CandidateTerm] = {}
        self.excluded_terms: list[ExcludedTerm] = []
        self.review_terms: list[ReviewTerm] = []
        self.warnings: list[str] = []
        self.safe_brand_words: list[SafeBrandWord] = []
        self.risk_control = RiskControl()

    # ============================================================
    # 工具函数
    # ============================================================

    @staticmethod
    def clean_keyword(value: str | None) -> str:
        """清洗关键词。"""
        if not value:
            return ""
        import re
        text = str(value).strip()
        text = re.sub(r'\s+', '', text)
        text = text.strip('"\'""''')
        return text

    @staticmethod
    def normalize_term_key(value: str) -> str:
        """归一化词条键（用于去重）。"""
        import re
        text = CandidateTermsStandardizer.clean_keyword(value).lower()
        text = re.sub(r'[，,、;；|/\\\-_—\s]+', '', text)
        text = re.sub(r'[<>《》【】\[\]{}()（）]', '', text)
        return text.strip()

    @staticmethod
    def source_cn(source: str) -> str:
        """来源中文名称。"""
        map_dict = {
            "competitor": "竞品高频词",
            "dropdown": "搜索下拉词",
            "sycm": "生意参谋",
            "manual": "人工输入",
            "product_info": "商品信息"
        }
        return map_dict.get(source, source)

    def make_term_id(self, index: int) -> str:
        """生成词条ID。"""
        return f"t_{str(index + 1).zfill(3)}"

    def is_safe_brand_exact(self, keyword: str) -> bool:
        """判断是否是安全品牌词。"""
        k = self.clean_keyword(keyword).lower()
        if not k:
            return False
        return any(
            self.clean_keyword(item.keyword).lower() == k
            for item in self.safe_brand_words
        )

    # ============================================================
    # 候选词主表操作
    # ============================================================

    def upsert_candidate(
        self,
        term_text: str,
        source: str,
        detail: dict | None = None
    ) -> CandidateTerm | None:
        """插入或更新候选词。"""
        text = self.clean_keyword(term_text)
        key = self.normalize_term_key(text)

        if not text or not key:
            return None

        # 创建或获取候选词
        if key not in self.candidate_map:
            self.candidate_map[key] = CandidateTerm(
                term_id="",
                term_text=text,
                normalized_text=key,
                sources=[],
                source_cn=[],
                origin_types=[],
                source_detail={},
                raw_records=[]
            )

        candidate = self.candidate_map[key]

        # 添加来源
        if source not in candidate.sources:
            candidate.sources.append(source)
            candidate.source_cn.append(self.source_cn(source))

        # 构建记录
        record = {
            "term_text": text,
            "source": source,
            "source_cn": self.source_cn(source),
        }
        if detail:
            record.update(detail)

        # 记录 origin_type
        origin_type = record.get("origin_type", "")
        if origin_type and origin_type not in candidate.origin_types:
            candidate.origin_types.append(origin_type)

        # 添加到来源详情
        if source not in candidate.source_detail:
            candidate.source_detail[source] = SourceDetail(
                source=source,
                source_cn=self.source_cn(source),
                records=[]
            )
        candidate.source_detail[source].records.append(record)
        candidate.raw_records.append(record)

        return candidate

    def add_excluded_term(
        self,
        keyword: str,
        source: str,
        status: str,
        reason: str,
        detail: dict | None = None
    ):
        """添加排除词。"""
        term = self.clean_keyword(keyword)
        normalized = self.normalize_term_key(term)

        if not term or not normalized:
            return

        if self.is_safe_brand_exact(term):
            return

        # 检查是否已存在
        existing = any(
            e.normalized_text == normalized and e.status == status
            for e in self.excluded_terms
        )
        if existing:
            return

        self.excluded_terms.append(ExcludedTerm(
            term_text=term,
            keyword=term,
            normalized_text=normalized,
            source=source,
            source_cn=self.source_cn(source),
            status=status,
            can_enter_title=False,
            reason=reason,
            detail=detail or {}
        ))

    def add_review_term(
        self,
        keyword: str,
        source: str,
        status: str,
        reason: str,
        detail: dict | None = None
    ):
        """添加待审核词。"""
        term = self.clean_keyword(keyword)
        normalized = self.normalize_term_key(term)

        if not term or not normalized:
            return

        if self.is_safe_brand_exact(term):
            return

        # 检查是否已存在
        existing = any(
            r.normalized_text == normalized and r.status == status
            for r in self.review_terms
        )
        if existing:
            return

        self.review_terms.append(ReviewTerm(
            term_text=term,
            keyword=term,
            normalized_text=normalized,
            source=source,
            source_cn=self.source_cn(source),
            status=status,
            can_enter_title=None,
            reason=reason,
            detail=detail or {}
        ))

    # ============================================================
    # 主要标准化逻辑
    # ============================================================

    def standardize(
        self,
        high_freq_result: dict | None = None,
        dropdown_result: dict | None = None,
        sycm_filter_result: dict | None = None,
        product_info: str = "",
        brand_name: str = "",
        safe_brand_words: list | None = None,
    ) -> StandardizedResult:
        """标准化三路关键词输入。

        Args:
            high_freq_result: 同行高频词分析结果
            dropdown_result: 搜索下拉结果
            sycm_filter_result: 生意参谋相关性过滤结果
            product_info: 商品信息
            brand_name: 品牌名称
            safe_brand_words: 安全品牌词列表

        Returns:
            StandardizedResult: 标准化结果
        """
        # 重置状态
        self.candidate_map = {}
        self.excluded_terms = []
        self.review_terms = []
        self.warnings = []

        # 处理安全品牌词
        self._process_safe_brand_words(brand_name, safe_brand_words or [])

        # 添加商品名称作为核心候选词
        if product_info:
            self.upsert_candidate(
                product_info,
                "product_info",
                {
                    "origin_group": "product_name",
                    "origin_type": "product_info_core_keyword",
                    "source_role": "product_anchor",
                    "source_can_enter_title": True,
                    "direct_use_mode": "needs_planning",
                    "note": "商品名称作为核心关键词候选"
                }
            )

        # 处理三路输入
        highfreq_anchor = self._process_high_freq(high_freq_result or {})
        dropdown_name = self._process_dropdown(dropdown_result or {})
        sycm_name = self._process_sycm(sycm_filter_result or {})

        # 确定最终产品锚点
        final_anchor = (
            product_info or
            highfreq_anchor or
            sycm_name or
            dropdown_name or
            ""
        )

        if not final_anchor:
            self.warnings.append(
                "未识别到可用商品锚点，后续关键词统一规划模型节点需要谨慎判断关键词相关性"
            )

        # 标记上游信号
        self._mark_upstream_signals()

        # 生成候选词列表
        candidate_terms = list(self.candidate_map.values())

        # 排序
        candidate_terms.sort(key=lambda x: self._output_priority(x))

        # 截断
        original_count = len(candidate_terms)
        candidate_terms = candidate_terms[:self.MAX_CANDIDATE_TERMS]

        # 分配 term_id
        for i, term in enumerate(candidate_terms):
            term.term_id = self.make_term_id(i)

        if original_count > self.MAX_CANDIDATE_TERMS:
            self.warnings.append(
                f"candidate_terms 数量超过限制（{original_count} > {self.MAX_CANDIDATE_TERMS}），已截断"
            )

        # 生成 keyword_groups 视图
        keyword_groups = self._build_keyword_groups(candidate_terms)

        # 统计
        source_stats = self._calculate_stats(candidate_terms)

        # 构建产品上下文
        product_context = ProductContext(
            input_product_info=product_info,
            highfreq_product_anchor=highfreq_anchor,
            sycm_product_info=sycm_name,
            dropdown_product_name=dropdown_name,
            final_product_anchor=final_anchor
        )

        return StandardizedResult(
            success=True,
            product_name=final_anchor,
            product_anchor=final_anchor,
            product_context=product_context,
            safe_brand_words=self.safe_brand_words,
            candidate_terms=candidate_terms,
            excluded_terms=self.excluded_terms[:self.MAX_EXCLUDED_TERMS],
            review_terms=self.review_terms[:self.MAX_REVIEW_TERMS],
            risk_control=self.risk_control,
            keyword_groups=keyword_groups,
            observed_competitor_patterns=[],
            competitor_status=CompetitorStatus(),
            source_stats=source_stats,
            fallback_info={},
            warnings=self.warnings
        )

    def _process_safe_brand_words(self, brand_name: str, safe_words: list):
        """处理安全品牌词。"""
        self.safe_brand_words = []

        if brand_name:
            self.safe_brand_words.append(SafeBrandWord(
                keyword=self.clean_keyword(brand_name),
                can_enter_title=True,
                source="brand_name_input"
            ))

        for item in safe_words:
            keyword = self.clean_keyword(
                item if isinstance(item, str) else item.get("keyword", "")
            )
            if keyword and not any(
                self.clean_keyword(w.keyword).lower() == keyword.lower()
                for w in self.safe_brand_words
            ):
                self.safe_brand_words.append(SafeBrandWord(
                    keyword=keyword,
                    can_enter_title=True,
                    source="safe_brand_words_input"
                ))

    def _merge_risk_control(self, risk_control_data: dict):
        """合并风险控制词。"""
        if not risk_control_data:
            return

        # 处理 cautious_words
        cautious = risk_control_data.get("cautious_words", [])
        if isinstance(cautious, list):
            for word in cautious:
                word_text = self.clean_keyword(word if isinstance(word, str) else word.get("keyword", ""))
                if word_text and not self.is_safe_brand_exact(word_text):
                    if word_text not in self.risk_control.cautious_words:
                        self.risk_control.cautious_words.append(word_text)
                    self.add_review_term(
                        word_text,
                        "competitor",
                        "upstream_cautious_word",
                        "上游高频词分析标记为谨慎词",
                        {}
                    )

        # 处理 avoid_words
        avoid = risk_control_data.get("avoid_words", [])
        if isinstance(avoid, list):
            for word in avoid:
                word_text = self.clean_keyword(word if isinstance(word, str) else word.get("keyword", ""))
                if word_text and not self.is_safe_brand_exact(word_text):
                    if word_text not in self.risk_control.avoid_words:
                        self.risk_control.avoid_words.append(word_text)
                    self.add_excluded_term(
                        word_text,
                        "competitor",
                        "upstream_avoid_word",
                        "上游高频词分析标记为规避词",
                        {}
                    )

        # 处理 brand_risk_words
        brand_risk = risk_control_data.get("brand_risk_words", [])
        if isinstance(brand_risk, list):
            for item in brand_risk:
                if not isinstance(item, dict):
                    continue
                keyword = self.clean_keyword(item.get("keyword", ""))
                if not keyword or self.is_safe_brand_exact(keyword):
                    continue

                reason = item.get("reason", "")
                risk_word = RiskControlWord(keyword=keyword, reason=reason)

                # 检查是否已存在
                exists = any(
                    w.keyword.lower() == keyword.lower()
                    for w in self.risk_control.brand_risk_words
                )
                if not exists:
                    self.risk_control.brand_risk_words.append(risk_word)

                self.add_excluded_term(
                    keyword,
                    "competitor",
                    "upstream_brand_risk_word",
                    reason or "上游高频词分析标记为品牌风险词",
                    item
                )

        # 处理 condition_limited_words
        condition_limited = risk_control_data.get("condition_limited_words", [])
        if isinstance(condition_limited, list):
            for item in condition_limited:
                if not isinstance(item, dict):
                    continue
                keyword = self.clean_keyword(item.get("keyword", ""))
                if not keyword or self.is_safe_brand_exact(keyword):
                    continue

                condition_type = item.get("condition_type", "other")
                reason = item.get("reason", "")
                condition_word = ConditionLimitedWord(
                    keyword=keyword,
                    condition_type=condition_type,
                    reason=reason
                )

                # 检查是否已存在
                exists = any(
                    w.keyword.lower() == keyword.lower() and w.condition_type == condition_type
                    for w in self.risk_control.condition_limited_words
                )
                if not exists:
                    self.risk_control.condition_limited_words.append(condition_word)

                self.add_review_term(
                    keyword,
                    "competitor",
                    "upstream_condition_limited_word",
                    reason or "上游高频词分析标记为条件限制词",
                    item
                )

        # 处理 noise_words
        noise = risk_control_data.get("noise_words", [])
        if isinstance(noise, list):
            for item in noise:
                if not isinstance(item, dict):
                    continue
                keyword = self.clean_keyword(item.get("keyword", ""))
                if not keyword or self.is_safe_brand_exact(keyword):
                    continue

                reason = item.get("reason", "")
                noise_word = RiskControlWord(keyword=keyword, reason=reason)

                # 检查是否已存在
                exists = any(
                    w.keyword.lower() == keyword.lower()
                    for w in self.risk_control.noise_words
                )
                if not exists:
                    self.risk_control.noise_words.append(noise_word)

                self.add_excluded_term(
                    keyword,
                    "competitor",
                    "upstream_noise_word",
                    reason or "上游高频词分析标记为噪声词",
                    item
                )

    def _process_high_freq(self, result: dict) -> str:
        """处理高频词分析结果。"""
        if not result:
            self.warnings.append("高频词分析结果为空")
            return ""

        product_anchor = self.clean_keyword(result.get("product_anchor", ""))

        # 检查可靠性
        relevance_check = result.get("relevance_check", {})
        is_reliable = (
            relevance_check.get("is_reliable") is not False and
            relevance_check.get("relevance_status") != "unrelated"
        )

        # 合并风险控制词（无论是否可靠都要处理）
        risk_control_data = result.get("risk_control", {})
        self._merge_risk_control(risk_control_data)

        if not is_reliable:
            self.warnings.append("高频词分析结果被上游判断为不可靠或不相关，已跳过高频词候选词提取，仅保留风险信息")
            return product_anchor

        # 处理 keyword_groups
        kg = result.get("keyword_groups", {})

        self._add_high_freq_group(
            kg.get("core_keywords", []),
            "core_keywords",
            "competitor_core_candidate"
        )

        self._add_high_freq_group(
            kg.get("auxiliary_category_words", []),
            "auxiliary_category_words",
            "competitor_auxiliary_category_candidate"
        )

        self._add_high_freq_group(
            kg.get("long_tail_keywords", []),
            "long_tail_keywords",
            "competitor_long_tail_candidate"
        )

        self._add_high_freq_group(
            kg.get("attribute_words", []),
            "attribute_words",
            "competitor_attribute_candidate"
        )

        # 处理 context_words
        context = kg.get("context_words", {})
        self._add_high_freq_group(
            context.get("audience", context.get("audience_words", [])),
            "context_words.audience",
            "competitor_audience_candidate"
        )
        self._add_high_freq_group(
            context.get("season", context.get("season_words", [])),
            "context_words.season",
            "competitor_season_candidate"
        )
        self._add_high_freq_group(
            context.get("scenario", context.get("scenario_words", [])),
            "context_words.scenario",
            "competitor_scenario_candidate"
        )

        self._add_high_freq_group(
            kg.get("description_words", []),
            "description_words",
            "competitor_description_candidate"
        )

        self._add_high_freq_group(
            kg.get("selling_point_words", []),
            "selling_point_words",
            "competitor_selling_point_candidate"
        )

        self._add_high_freq_group(kg.get('positioning_words', []),
                                  'positioning_words', 'competitor_positioning_candidate')
        return product_anchor

    def _add_high_freq_group(self, items: list, group: str, origin_type: str):
        """添加高频词组。"""
        if not items:
            return

        for item in items:
            keyword = self.clean_keyword(
                item if isinstance(item, str) else item.get("keyword", "")
            )
            if keyword:
                self.upsert_candidate(keyword, "competitor", {
                    "origin_group": group,
                    "origin_type": origin_type,
                })

    def _process_dropdown(self, result: dict) -> str:
        """处理搜索下拉结果。"""
        if not result:
            self.warnings.append("搜索下拉结果为空")
            return ""

        product_name = self.clean_keyword(result.get("product_name", ""))

        suggestions = result.get("suggestions", [])
        if not isinstance(suggestions, list):
            suggestions = []

        for item in suggestions:
            keyword = self.clean_keyword(
                item if isinstance(item, str) else item.get("keyword", "")
            )
            if keyword:
                self.upsert_candidate(keyword, "dropdown", {
                    "origin_group": "suggestions",
                    "origin_type": "dropdown_suggestion",
                })

        if not suggestions:
            self.warnings.append("搜索下拉未识别到 suggestions")

        return product_name

    def _process_sycm(self, result: dict) -> str:
        """处理生意参谋结果。"""
        if not result:
            self.warnings.append("生意参谋结果为空")
            return ""

        product_info = self.clean_keyword(result.get("product_info", ""))

        # 处理 filtered_terms
        filtered = result.get("filtered_terms", [])
        if not isinstance(filtered, list):
            filtered = []

        for term in filtered:
            if not isinstance(term, dict):
                continue

            keyword = self.clean_keyword(term.get("keyword", ""))
            if not keyword:
                continue

            # 检查是否明确排除
            can_enter = term.get("can_enter_title")
            if can_enter is False:
                self.add_excluded_term(
                    keyword,
                    "sycm",
                    "sycm_filtered_but_not_allowed",
                    term.get("relevance_reason", "生意参谋标记为不可用"),
                    {}
                )
                continue

            self.upsert_candidate(keyword, "sycm", {
                "origin_group": "filtered_terms",
                "origin_type": "sycm_keyword_candidate",
                "sycm_rank": term.get("rank"),
                "sycm_score": term.get("score"),
                "sycm_level": term.get("level"),
                **{key: term[key] for key in (
                    "metrics", "query_keyword", "query_source", "job_id", "shop_id",
                    "shop_identity", "date_range", "data_date_range", "complete",
                    "record_count", "raw_count", "page_count", "from_cache",
                ) if key in term},
            })

        # 处理 removed_terms
        for term in result.get("removed_terms", []):
            if isinstance(term, dict):
                keyword = self.clean_keyword(term.get("keyword", ""))
                if keyword:
                    self.add_excluded_term(
                        keyword,
                        "sycm",
                        "sycm_removed_term",
                        term.get("relevance_reason", "生意参谋已移除"),
                        {}
                    )

        if not filtered:
            self.warnings.append("生意参谋未识别到 filtered_terms")

        return product_info

    def _mark_upstream_signals(self):
        """标记上游信号。"""
        for candidate in self.candidate_map.values():
            key = candidate.normalized_text

            # 检查是否在排除列表
            excluded = next(
                (e for e in self.excluded_terms if e.normalized_text == key),
                None
            )
            if excluded:
                candidate.upstream_exclusion_hit = True
                candidate.planning_status = "excluded_by_upstream"
                candidate.direct_use_mode = "blocked_by_upstream"
                candidate.exclusion_reason = excluded.reason
                candidate.exclusion_source = excluded.source
                continue

            # 检查是否在审核列表
            review = next(
                (r for r in self.review_terms if r.normalized_text == key),
                None
            )
            if review:
                candidate.upstream_review_hit = True
                candidate.planning_status = "needs_semantic_review"
                candidate.review_reason = review.reason
                candidate.review_source = review.source

    def _output_priority(self, candidate: CandidateTerm) -> int:
        """计算输出优先级（用于排序）。"""
        sources = candidate.sources

        if "sycm" in sources and len(sources) >= 2:
            return 1
        if "sycm" in sources:
            return 2
        if len(sources) >= 2:
            return 3
        if "dropdown" in sources:
            return 4
        if "competitor" in sources:
            return 5

        return 99

    def _build_keyword_groups(self, candidates: list[CandidateTerm]) -> KeywordGroups:
        """构建 keyword_groups 兼容视图。"""
        groups = KeywordGroups()

        for candidate in candidates:
            if candidate.planning_status == "excluded_by_upstream":
                continue

            text = candidate.term_text
            types = candidate.origin_types

            for t in types:
                t_lower = t.lower()

                if "brand" in t_lower:
                    if text not in groups.brand_words:
                        groups.brand_words.append(text)
                elif "core" in t_lower:
                    if text not in groups.core_keywords:
                        groups.core_keywords.append(text)
                elif "auxiliary" in t_lower or "secondary" in t_lower:
                    if text not in groups.auxiliary_category_words:
                        groups.auxiliary_category_words.append(text)
                elif "long_tail" in t_lower or "dropdown" in t_lower:
                    if text not in groups.long_tail_keywords:
                        groups.long_tail_keywords.append(text)
                elif "attribute" in t_lower or "attr" in t_lower:
                    if text not in groups.attribute_words:
                        groups.attribute_words.append(text)
                elif "audience" in t_lower:
                    if text not in groups.context_words["audience"]:
                        groups.context_words["audience"].append(text)
                elif "season" in t_lower:
                    if text not in groups.context_words["season"]:
                        groups.context_words["season"].append(text)
                elif "scenario" in t_lower or "scene" in t_lower:
                    if text not in groups.context_words["scenario"]:
                        groups.context_words["scenario"].append(text)
                elif "description" in t_lower or "descriptive" in t_lower:
                    if text not in groups.description_words:
                        groups.description_words.append(text)
                elif "positioning" in t_lower:
                    if text not in groups.positioning_words:
                        groups.positioning_words.append(text)
                elif "selling" in t_lower or "feature" in t_lower:
                    if text not in groups.selling_point_words:
                        groups.selling_point_words.append(text)

        # 限制数量
        groups.core_keywords = groups.core_keywords[:20]
        groups.auxiliary_category_words = groups.auxiliary_category_words[:20]
        groups.long_tail_keywords = groups.long_tail_keywords[:60]
        groups.attribute_words = groups.attribute_words[:40]
        groups.context_words["audience"] = groups.context_words["audience"][:20]
        groups.context_words["season"] = groups.context_words["season"][:20]
        groups.context_words["scenario"] = groups.context_words["scenario"][:20]
        groups.description_words = groups.description_words[:40]
        groups.selling_point_words = groups.selling_point_words[:40]
        groups.brand_words = groups.brand_words[:30]

        return groups

    def _calculate_stats(self, candidates: list[CandidateTerm]) -> SourceStats:
        """计算统计信息。"""
        return SourceStats(
            candidate_term_count=len(candidates),
            original_candidate_term_count=len(self.candidate_map),
            active_candidate_count=sum(
                1 for c in candidates
                if c.planning_status == "candidate"
            ),
            needs_review_candidate_count=sum(
                1 for c in candidates
                if c.planning_status == "needs_semantic_review"
            ),
            excluded_by_upstream_candidate_count=sum(
                1 for c in candidates
                if c.planning_status == "excluded_by_upstream"
            ),
            competitor_unique_count=sum(
                1 for c in candidates
                if "competitor" in c.sources
            ),
            dropdown_unique_count=sum(
                1 for c in candidates
                if "dropdown" in c.sources
            ),
            sycm_unique_count=sum(
                1 for c in candidates
                if "sycm" in c.sources
            ),
            multi_source_term_count=sum(
                1 for c in candidates
                if len(c.sources) >= 2
            ),
            excluded_term_count=len(self.excluded_terms),
            review_term_count=len(self.review_terms),
            risk_control_count={
                "cautious_words": len(self.risk_control.cautious_words),
                "avoid_words": len(self.risk_control.avoid_words),
                "brand_risk_words": len(self.risk_control.brand_risk_words),
                "condition_limited_words": len(self.risk_control.condition_limited_words),
                "noise_words": len(self.risk_control.noise_words),
            },
            observed_pattern_count=0,
            safe_brand_count=len(self.safe_brand_words)
        )
