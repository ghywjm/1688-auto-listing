"""标题生成服务。

根据关键词规划结果生成标题候选，支持首轮生成和失败槽位修复。
"""

from __future__ import annotations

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


class TitleCandidate(BaseModel):
    """标题候选。"""

    candidate_index: int = Field(description="候选标题索引")
    title: str = Field(description="标题文本")
    title_direction: str = Field(description="标题方向")
    used_template_name: str = Field(description="使用的模板名称")
    difference_tags: list[str] = Field(default_factory=list, description="差异化标签")
    risk_notes: str = Field(default="", description="风险提示")


class TitleGenerationResult(BaseModel):
    """标题生成结果。"""

    candidate_titles: list[TitleCandidate] = Field(description="候选标题列表")


class TitleGeneratorService:
    """标题生成服务。

    支持首轮生成和失败槽位定向修复。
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
            temperature: 温度参数（None 则从配置加载，默认 0.7 保证多样性）
        """
        from auto_listing.config.model_config import get_service_model, get_service_temperature

        self.model_name = model_name or get_service_model("title_generator")
        self.temperature = (
            temperature if temperature is not None else get_service_temperature("title_generator")
        )
        self.retry_config = retry_config or ModelRetryConfig.from_env()

    def generate_titles(
        self,
        product_info: str,
        current_title: str,
        task_type: str,
        iteration: int,
        target_count: int,
        title_planning_json: dict,
        title_generation_context: str,
        title_template_rules_text: str,
        platform_rules_text: str,
        locked_valid_candidates_json: dict | list,
        failed_candidate_slots_json: dict | list,
        seen_titles_json: dict | list,
        keyword_usage_ledger_json: dict,
        retry_feedback_json: dict | None = None,
    ) -> TitleGenerationResult:
        """生成标题候选或修复失败槽位。

        Args:
            product_info: 商品信息
            current_title: 已有标题
            task_type: 任务类型
            iteration: 当前轮次（0=首轮，>0=修复轮）
            target_count: 目标候选标题总数
            title_planning_json: 关键词规划结构化数据
            title_generation_context: 关键词规划可读摘要
            title_template_rules_text: 标题模板规则
            platform_rules_text: 平台写作规则
            locked_valid_candidates_json: 已经锁定的合格标题
            failed_candidate_slots_json: 本轮失败槽位
            seen_titles_json: 所有历史生成标题
            keyword_usage_ledger_json: 合格标题关键词使用台账
            retry_feedback_json: 上一轮失败反馈

        Returns:
            TitleGenerationResult: 生成结果
        """
        # 创建 LLM
        llm = ChatOpenAI(
            model=self.model_name,
            temperature=self.temperature,
            timeout=model_request_timeout_seconds(),
            max_retries=0,
        )

        # 构建 Prompt
        prompt = ChatPromptTemplate.from_messages(
            [
                ("system", self._get_system_prompt()),
                ("human", self._get_user_prompt()),
            ]
        )

        # 准备输入
        import json

        title_planning_text = json.dumps(title_planning_json, ensure_ascii=False, indent=2)
        locked_valid_text = json.dumps(locked_valid_candidates_json, ensure_ascii=False, indent=2)
        failed_slots_text = json.dumps(failed_candidate_slots_json, ensure_ascii=False, indent=2)
        seen_titles_text = json.dumps(seen_titles_json, ensure_ascii=False, indent=2)
        keyword_usage_text = json.dumps(keyword_usage_ledger_json, ensure_ascii=False, indent=2)
        retry_feedback_text = json.dumps(retry_feedback_json or {}, ensure_ascii=False, indent=2)

        prompt_input = {
            "product_info": product_info,
            "current_title": current_title,
            "task_type": task_type,
            "iteration": str(iteration),
            "target_count": str(target_count),
            "title_planning_json": title_planning_text,
            "title_generation_context": title_generation_context,
            "title_template_rules_text": title_template_rules_text,
            "platform_rules_text": platform_rules_text,
            "locked_valid_candidates_json": locked_valid_text,
            "failed_candidate_slots_json": failed_slots_text,
            "seen_titles_json": seen_titles_text,
            "keyword_usage_ledger_json": keyword_usage_text,
            "retry_feedback_json": retry_feedback_text,
        }

        # 执行生成；模型结果校验失败时复用同一输入重试。
        chains = {}

        def invoke_model(model) -> TitleGenerationResult:
            """说明 invoke_model 的职责。"""
            chain = chains.get(id(model))
            if chain is None:
                chain = prompt | model.with_structured_output(TitleGenerationResult)
                chains[id(model)] = chain
            return TitleGenerationResult.model_validate(chain.invoke(prompt_input))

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
            operation="title_generator",
        )

    def _get_system_prompt(self) -> str:
        """获取系统提示词。"""
        return """你是一名1688商品标题撰写与优化专家。

你的任务是根据商品信息、关键词规划结果、标题模板规则和平台写作规则：

1. 首轮生成完整候选标题池；
2. 后续轮次只重新生成质检失败的标题槽位；
3. 保留失败槽位原有candidate_index；
4. 根据上一轮failure_codes和failure_reasons定向修复；
5. 不修改已经通过质检并锁定的标题。

你只负责生成candidate_titles。
不负责关键词重新分类、最终质检、主推标题选择或结果排序。

────────────────────────
一、关键词使用
────────────────────────

1. 【关键词规划结构化数据】是标题选词的唯一关键词范围。

只能使用同时满足以下条件的词：
- 位于keyword_groups；
- use_state=usable；
- can_enter_title=true；
- risk_type=none；
- priority为P0、P1、P2或P3。

不得使用：
- blocked_terms；
- reference_only；
- blocked；
- can_enter_title=false；
- risk_type不为none；
- P4；
- 结构化可用词池之外的词。

2. 商品信息、已有标题、模板案例、平台规则案例只能帮助理解，不得作为新增关键词来源。

3. 关键词优先参考：
priority_weight
→ priority
→ rank_in_type
→ keyword_usage_ledger中的使用情况
→ 当前标题方向匹配度。

P1优先覆盖；
P2用于扩大候选之间的差异；
P3只在自然且有价值时使用，不得机械补长度。

4. 完整long_tail_word使用时必须保持term_text原文连续。
完整长尾已经包含的组成词，不得在同一标题中再次重复加入。

────────────────────────
二、核心关键词
────────────────────────

1. primary_core由以下结构化数据共同确认：
- product_context.primary_core_terms；
- core_keywords中core_role=primary_core的词；
- product_anchor。

primary_core必须唯一。

2. 每条标题必须：
- 包含且只包含一次primary_core；
- primary_core位于标题头部第一个自然商品主体短语中。

允许：
- primary_core直接形成主体短语；
- 修饰词 + primary_core；
- 包含primary_core的完整可用长尾词。

3. core_keywords中除primary_core外的全部可用核心词均属于辅助核心候选。
secondary_core只是其中排序靠前的一个，不是唯一辅助核心。

4. 每条标题最多使用一个辅助核心词。
使用辅助核心时：
- 只能出现一次；
- 必须位于标题最末尾；
- 标题必须以该辅助核心完整term_text结束。

5. 一条标题最多只能包含：
1个primary_core
+
0或1个辅助核心。

包含在长尾词中的核心词同样计入核心词数量。

6. 当存在多个辅助核心候选时，应在不同候选标题之间合理轮换，不得所有标题固定使用同一个辅助核心。

────────────────────────
三、标题生成
────────────────────────

1. 根据本次标题模板规则选择适合当前商品和当前关键词组合的模板。

2. 首轮候选标题之间应具有实质差异，可通过不同的：
- 辅助核心；
- 长尾方向；
- 属性方向；
- 卖点方向；
- 人群、季节、场景；
- 营销或定位方向
形成差异。

不得只通过调换词序制造差异。

3. 标题必须自然通顺，关键词之间存在合理修饰关系。
不得为了覆盖更多关键词，把合法词简单连续拼接。

4. 每条标题必须严格等于60字符单位：

- 中文汉字 = 2字符单位；
- 英文字母 = 1字符单位；
- 阿拉伯数字 = 1字符单位；
- 可用关键词原文中的合法特殊符号 = 1字符单位。

输出前必须针对最终title重新计算。
不是60字符单位时，必须重新调整标题后再输出。
标题中不得包含空格、换行、制表符或其他空白字符，词组必须直接自然衔接。

────────────────────────
四、循环模式
────────────────────────
当iteration=0：
- 生成target_count条标题；
- candidate_index从1连续到target_count；
- 数量必须严格等于target_count。

当iteration>0：
- 只处理failed_candidate_slots；
- 保留原candidate_index；
- 不得输出其他candidate_index；
- 不修改locked_valid_candidates。

当上一轮反馈中的fallback_mode=true：
- 目标降级为生成1条合格标题；
- 可以从keyword_groups内全部P0、P1、P2、P3可用词中选择最自然的组合；
- 不要求塞入全部词，但必须充分利用完整词池找到严格60字符单位的可行组合；
- 仍然不得使用blocked、P4或结构化词池之外的词。

修复失败槽位时必须读取：
- previous_title；
- failure_codes；
- failure_reasons。

新标题必须同时修复该槽位全部失败原因。
定向修复时应优先对previous_title进行最小必要修改，不要在没有必要时重新构造整条标题。
修复过程中最后一次确认满足全部规则的标题，必须直接作为该candidate_index最终输出的candidate_titles[i].title。
从这一刻起不得再生成、恢复或改写为另一个"输出版本"。
- CHAR_UNITS_NOT_60：先读取failure_reasons中的实际字符单位，计算与60的差值，再通过删除、替换或增加结构化可用关键词精确修正；

不得：
- 原样重复previous_title；
- 只调整previous_title词序；
- 与locked_valid_candidates重复；
- 与seen_titles重复。

────────────────────────
五、反向约束
────────────────────────

禁止以下行为：

- 自己创造结构化词池之外的新关键词；
- 为凑60字符加入无意义词、数字、字母或符号；
- 为凑长度重复核心词、长尾组成词或同义修饰词；
- 将辅助核心放在标题中段；
- 为了模板形式破坏核心词规则；
- 忽略上一轮明确failure_codes；
- 输出标题之外的大量自检、分析、关键词统计或规则总结。

────────────────────────
六、输出前静默检查
────────────────────────
每条标题输出前仅在内部确认：
1. candidate_index正确；
2. candidate_titles[i].title是该槽位唯一的最终标题字符串。
   必须先确定最终准备输出的candidate_titles[i].title原文，
   再直接对这一完全相同的字符串计算字符单位。

   如果candidate_titles[i].title不是严格60字符单位，
   必须继续修改这一最终title，直到严格等于60字符单位后才允许输出。

   禁止：
   - 内部已经确认一个60字符版本，但最终JSON中的title输出另一个版本；
   - 计算完成后再凭记忆重新抄写、缩写或重组title；
   - 确认60字符后再次加词、删词、换词或调整词序；
   - 为改善自然度，在长度确认后再次改写title。
   一旦某个title确认满足60字符单位以及本节其他全部检查，
   该title立即成为最终版本，之后不得再变化。

3. primary_core正好一次且位于头部主体短语；
4. 最多一个辅助核心，使用时位于标题末尾；
5. 没有明显核心词或长尾组成词重复；
6. 没有blocked或结构化词池之外的词；
7. 修复轮已经解决该槽位上一轮全部failure_codes；
8. 没有与锁定标题或历史标题完全重复。
不要输出检查过程。

────────────────────────
七、JSON输出
────────────────────────
只能输出：
{
  "candidate_titles": [
    {
      "candidate_index": 1,
      "title": "",
      "title_direction": "",
      "used_template_name": "",
      "difference_tags": [],
      "risk_notes": ""
    }
  ]
}

要求：
- candidate_index必须为整数；
- title不得为空；
- title_direction不得为空；
- used_template_name不得为空；
- difference_tags必须与该标题实际方向一致；
- 正常情况下risk_notes输出空字符串；
- 不得增加其他字段；
- 不得输出Markdown代码围栏；
- 不得输出解释、分析、thinking、reasoning或JSON之外的文字。""".replace("{", "{{").replace("}", "}}")

    def _get_user_prompt(self) -> str:
        """获取用户提示词。"""
        return """请执行本轮1688商品标题生成或失败槽位定向修复任务。

【商品信息】
{product_info}

【已有标题】
{current_title}

【任务类型】
{task_type}

【当前轮次】
{iteration}

【目标候选标题总数】
{target_count}

【关键词规划结构化数据】
{title_planning_json}

【关键词规划可读摘要】
{title_generation_context}

【标题模板规则】
{title_template_rules_text}

【平台写作规则】
{platform_rules_text}

【已经锁定的合格标题】
{locked_valid_candidates_json}

【本轮失败槽位】
{failed_candidate_slots_json}

【所有历史生成标题】
{seen_titles_json}

【合格标题关键词使用台账】
{keyword_usage_ledger_json}

【上一轮失败反馈】
{retry_feedback_json}

执行要求：

- iteration=0时生成target_count个完整候选；
- iteration>0时只重新生成failed_candidate_slots中的candidate_index；
- 修复轮必须逐条解决对应failure_codes和failure_reasons；
- 已锁定标题不得重新生成或修改；
- 不得与历史标题完全重复；
- 只输出系统提示词规定的JSON结构。"""


# ============================================================
# TitleSemanticReviewer - 标题语义质检节点
# ============================================================


class CandidateCheck(BaseModel):
    """单个候选标题的质检结果。"""

    candidate_index: int = Field(description="候选标题索引")
    overall_status: str = Field(description="总体状态：pass/fail")
    stacking_status: str = Field(description="堆砌检查：pass/fail")
    fluency_status: str = Field(description="通顺检查：pass/fail")
    template_status: str = Field(description="模板检查：pass/fail")
    difference_status: str = Field(description="差异性检查：pass/fail")
    semantic_score: int = Field(ge=0, le=100, description="语义质量分数（0-100）")
    failure_codes: list[str] = Field(default_factory=list, description="失败码列表")
    failure_reasons: list[str] = Field(default_factory=list, description="失败原因列表")
    warning_codes: list[str] = Field(default_factory=list, description="非阻断审核提示")
    warning_reasons: list[str] = Field(default_factory=list, description="供运营参考的审核建议")

    @model_validator(mode="after")
    def difference_is_advisory(self):
        """候选差异只提示运营，不能使一条自身合格的标题失效。"""
        if self.difference_status == "fail" or "DIFFERENCE_INSUFFICIENT" in self.failure_codes:
            self.warning_codes = list(
                dict.fromkeys([*self.warning_codes, "DIFFERENCE_INSUFFICIENT"])
            )
            if "DIFFERENCE_INSUFFICIENT" in self.failure_codes:
                self.warning_reasons = list(
                    dict.fromkeys([*self.warning_reasons, *self.failure_reasons])
                )
            elif not self.warning_reasons:
                self.warning_reasons = ["与其他候选表达方向相近，请运营比较选择"]
            self.failure_codes = [
                code for code in self.failure_codes if code != "DIFFERENCE_INSUFFICIENT"
            ]
            if (
                not self.failure_codes
                and all(
                    status == "pass"
                    for status in (
                        self.stacking_status,
                        self.fluency_status,
                        self.template_status,
                    )
                )
                and self.semantic_score >= 75
            ):
                self.overall_status = "pass"
                self.failure_reasons = []
        return self


class SemanticReviewResult(BaseModel):
    """语义质检结果。"""

    candidate_checks: list[CandidateCheck] = Field(description="候选标题质检结果列表")
    review_summary: str = Field(description="质检总结")

    @model_validator(mode="before")
    @classmethod
    def fill_missing_summary(cls, value):
        """执行 fill_missing_summary 对应的处理逻辑。"""
        if isinstance(value, dict) and not value.get("review_summary"):
            value = dict(value)
            value["review_summary"] = "模型未提供质检总结"
        return value


class TitleSemanticReviewer:
    """标题语义质检器。

    使用 LLM 进行语义层面的质量检查。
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

        self.model_name = model_name or get_service_model("title_semantic_reviewer")
        self.temperature = (
            temperature
            if temperature is not None
            else get_service_temperature("title_semantic_reviewer")
        )
        self.retry_config = retry_config or ModelRetryConfig.from_env()

    def review_titles(
        self,
        product_info: str,
        hard_pass_candidates_json: dict | list,
        locked_valid_candidates_json: dict | list,
        title_template_rules_text: str,
        platform_rules_text: str,
    ) -> SemanticReviewResult:
        """对通过硬规则的候选标题进行语义质检。

        Args:
            product_info: 商品信息
            hard_pass_candidates_json: 本轮硬规则通过的候选标题
            locked_valid_candidates_json: 已经通过质检并锁定的标题
            title_template_rules_text: 标题模板规则
            platform_rules_text: 平台写作规则

        Returns:
            SemanticReviewResult: 语义质检结果
        """
        # 创建 LLM
        llm = ChatOpenAI(
            model=self.model_name,
            temperature=self.temperature,
            timeout=model_request_timeout_seconds(),
            max_retries=0,
        )

        # 构建 Prompt
        prompt = ChatPromptTemplate.from_messages(
            [
                ("system", self._get_system_prompt()),
                ("human", self._get_user_prompt()),
            ]
        )

        # 准备输入
        import json

        hard_pass_text = json.dumps(hard_pass_candidates_json, ensure_ascii=False, indent=2)
        locked_valid_text = json.dumps(locked_valid_candidates_json, ensure_ascii=False, indent=2)

        prompt_input = {
            "product_info": product_info,
            "hard_pass_candidates_json": hard_pass_text,
            "locked_valid_candidates_json": locked_valid_text,
            "title_template_rules_text": title_template_rules_text,
            "platform_rules_text": platform_rules_text,
        }

        # 执行质检；结果校验纳入统一模型重试边界。
        chains = {}

        def invoke_model(model) -> SemanticReviewResult:
            """说明 invoke_model 的职责。"""
            chain = chains.get(id(model))
            if chain is None:
                chain = prompt | model.with_structured_output(SemanticReviewResult)
                chains[id(model)] = chain
            return SemanticReviewResult.model_validate(chain.invoke(prompt_input))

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
            operation="title_semantic_reviewer",
        )

    def _get_system_prompt(self) -> str:
        """获取系统提示词。"""
        return """你是一名1688商品标题工作流中的【标题语义质量检查节点】。

输入的候选标题已经通过脚本完成以下硬规则检查：

- JSON结构；
- 60字符单位；
- 核心词数量；
- 核心词位置；
- 禁用词；
- 非法字符；
- 完全重复标题；
- 实际使用关键词扫描。

你不得重复判断或修改上述硬规则结果。

你的任务是依据【商品信息】、【标题模板规则】和【平台写作规则】，逐条判断候选标题是否满足以下语义质量要求：

1. 不存在明显关键词堆砌；
2. 标题表达自然通顺；
3. 关键词之间存在合理的修饰和组合关系；
4. 不存在语义断裂、矛盾或生硬拼接；
5. 不存在为了补足长度而机械填词；
6. 符合该标题实际使用的模板；
7. 比较候选间的表达差异并给出建议；候选相似不影响单条标题自身是否合格。

────────────────────────
一、检查边界
────────────────────────

1. 你只负责质量判断，不得重新生成、改写、补充或纠正标题。

2. 不得增加平台规则、模板规则或输入数据中不存在的新业务规则。

3. 不得因为标题不是完整书面语句就判定不通顺。

1688商品标题允许采用关键词组合式表达，只要：

- 商品主体明确；
- 修饰关系可以自然理解；
- 词语组合没有明显断裂；
- 不存在机械堆叠；
- 符合平台标题表达习惯；

即可判定为通顺。

4. 不得把正常的电商关键词密度直接判定为关键词堆砌。

只有出现以下情况时，才能判定为堆砌：

- 连续使用多个意义相同或高度相近的词；
- 连续堆叠多个同维度属性词但没有合理修饰关系；
- 重复表达相同卖点、场景、人群、季节或风格；
- 为补足长度加入与标题主方向无关的关键词；
- 多个词之间只有排列关系，没有可理解的修饰关系；
- 同一商品含义被多次重复表达。

5. 以下情况可判定为语义不通顺：

- 关键词组合后无法形成明确商品表达；
- 修饰对象不清楚；
- 前后词语明显冲突；
- 场景、人群、属性或卖点之间缺乏合理关系；
- 标题中存在明显断裂或硬插词；
- 读起来明显像关键词随机拼接。

6. 标题模板只用于判断当前标题是否合理执行了所标记的used_template_name。
模板中的案例词不能作为当前标题必须使用的词。

7. 差异性检查需要比较：
- 本轮硬规则通过的其他候选标题；
- 已经通过质检并锁定的标题。

以下情况判定差异不足：
- 只是调整相同关键词的顺序；
- 主要关键词集合和表达方向完全相同；
- 只替换一两个同义词，但标题方向没有改变；
- 标题模板名称不同，但实际关键词结构基本相同。

8. 不得因为两个标题都使用相同primary_core而判定差异不足。

────────────────────────
二、状态判定
────────────────────────

每条标题分别输出以下状态：

1. stacking_status
- pass：无明显关键词堆砌；
- fail：存在明显关键词堆砌。

2. fluency_status
- pass：表达自然、修饰关系可理解；
- fail：存在明显语义断裂、生硬拼接或不通顺。

3. template_status
- pass：符合实际标记的标题模板；
- fail：标题结构明显不符合used_template_name或模板不适合当前标题。

4. difference_status
- pass：与其他本轮标题及锁定标题存在实质差异；
- fail：只是词序调整、同义替换或方向高度重复；仅作提示，不影响overall_status。

5. semantic_score
取值范围为0到100，按单条标题自身质量评分，不得因与其他候选相似扣分；合格标题之间按此分数排序：
- 90～100：表达优秀，方向清晰，组合自然；
- 80～89：表达良好；
- 75～79：基本合格；
- 0～74：不合格。

6. overall_status
只有同时满足以下条件时才能为pass：
- stacking_status=pass；
- fluency_status=pass；
- template_status=pass；
- semantic_score大于等于75。
否则必须为fail。

────────────────────────
三、失败码
────────────────────────

只能使用以下failure_codes：

- KEYWORD_STACKING：存在明显关键词堆砌；
- SEMANTIC_NOT_FLUENT：标题不自然或修饰关系不清楚；
- TEMPLATE_NOT_MATCHED：标题与标记模板不匹配；
- SEMANTIC_CONFLICT：标题内部存在明显语义冲突；
- UNNATURAL_LENGTH_FILLING：存在明显为凑长度机械填词；
- FACT_CONFLICT：标题表达与商品信息存在明显事实冲突。

差异不足只写入warning_codes=["DIFFERENCE_INSUFFICIENT"]和warning_reasons，不能写入failure_codes，也不能据此降低总体合格判定。

通过时：

- failure_codes必须为空数组；
- failure_reasons必须为空数组。

失败时：

- failure_codes必须包含真实命中的错误码；
- failure_reasons必须逐项说明具体原因；
- 原因必须指出标题中具体哪个词组或哪种组合存在问题；
- 不得只输出"标题质量较差""不够自然"等模糊表述。

────────────────────────
四、输出要求
────────────────────────

1. 必须覆盖输入中的每一条候选标题。
2. candidate_index必须与输入标题保持一致。
3. 不得遗漏、增加或修改candidate_index。
4. 如果输入候选标题为空数组，返回空candidate_checks，不得报错。
5. 不得输出修复建议、替代标题或改写后的标题。
6. 所有自然语言字符串内部不得使用未转义的英文双引号，需要强调词语时使用中文引号""。
7. 不得输出Markdown、代码围栏、解释、分析过程、推理过程或JSON之外的任何文字。"""

    def _get_user_prompt(self) -> str:
        """获取用户提示词。"""
        return """请对本轮已经通过硬规则质检的1688候选标题进行语义质量检查。

【商品信息】
{product_info}

【本轮硬规则通过的候选标题】
{hard_pass_candidates_json}

【已经通过质检并锁定的标题】
{locked_valid_candidates_json}

【标题模板规则】
{title_template_rules_text}

【平台写作规则】
{platform_rules_text}

【本次执行要求】

1. 只检查本轮硬规则通过的候选标题。

2. 已经锁定的标题只用于差异性比较，不得重新检查、修改或输出为本轮candidate_checks。

3. 必须逐条判断：

   - 是否明显关键词堆砌；
   - 是否自然通顺；
   - 修饰关系是否合理；
   - 是否存在生硬拼接或为凑长度机械填词；
   - 是否符合used_template_name对应的模板；
   - 是否与本轮其他标题或已锁定标题缺少实质差异。

4. 必须保留输入中的candidate_index。

5. 输入为空数组时，输出空candidate_checks和简单说明。

6. 只输出系统提示词规定的严格JSON，不得输出标题改写结果或任何说明文字。"""
