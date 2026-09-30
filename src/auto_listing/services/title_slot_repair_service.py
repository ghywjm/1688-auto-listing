"""标题槽位修复服务。

实现 4 轮槽位修复逻辑。
"""

from __future__ import annotations

from langchain_core.prompts import ChatPromptTemplate
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field

from auto_listing.domain.keyword_planning import NormalizedKeywordPlan
from auto_listing.domain.title_models import SlotIssue, SlotType, TitleCandidate
from auto_listing.services.model_fallback_service import (
    build_fallback_model_call,
    model_request_timeout_seconds,
)
from auto_listing.services.rule_knowledge_service import RuleKnowledgeService
from auto_listing.services.retry_service import (
    ModelRetryConfig,
    invoke_model_with_fallback,
)


class SlotRepairRequest(BaseModel):
    """槽位修复请求。"""

    slot_type: SlotType
    issue_description: str
    original_candidates: list[TitleCandidate]
    keyword_plan: NormalizedKeywordPlan
    repair_round: int = Field(ge=1, le=4, description="修复轮次（1-4）")


class SlotRepairResult(BaseModel):
    """槽位修复结果。"""

    repaired_candidates: list[TitleCandidate] = Field(
        description="修复后的标题候选"
    )
    repair_explanation: str = Field(description="修复说明")
    remaining_issues: list[str] = Field(
        default_factory=list, description="剩余问题"
    )


class TitleSlotRepairService:
    """标题槽位修复服务。

    针对特定槽位问题进行定向修复，最多 4 轮。
    """

    MAX_REPAIR_ROUNDS = 4

    def __init__(
        self,
        model_name: str | None = None,
        temperature: float | None = None,
        retry_config: ModelRetryConfig | None = None,
    ):
        """初始化服务。

        Args:
            model_name: 使用的模型名称（None 则从配置加载）
            temperature: 温度参数（None 则从配置加载，默认 0.5 平衡创造性和稳定性）
        """
        from auto_listing.config.model_config import get_service_model, get_service_temperature

        self.model_name = model_name or get_service_model("title_slot_repair")
        self.temperature = temperature if temperature is not None else get_service_temperature("title_slot_repair")
        self.retry_config = retry_config or ModelRetryConfig.from_env()
        self.rule_service = RuleKnowledgeService()

    def repair_slot(
        self, request: SlotRepairRequest
    ) -> SlotRepairResult:
        """修复特定槽位。

        Args:
            request: 修复请求

        Returns:
            SlotRepairResult: 修复结果
        """
        if request.repair_round > self.MAX_REPAIR_ROUNDS:
            # 超过最大轮次，返回原始候选
            return SlotRepairResult(
                repaired_candidates=request.original_candidates,
                repair_explanation=f"已达到最大修复轮次（{self.MAX_REPAIR_ROUNDS}），停止修复",
                remaining_issues=[request.issue_description],
            )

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

        # 准备规则上下文
        template_rules = self.rule_service.get_title_template_rules()
        platform_rules = self.rule_service.get_platform_title_rules()
        rules_text = self.rule_service.format_rules_for_prompt(
            template_rules=template_rules,
            platform_rules=platform_rules,
        )

        # 准备槽位相关关键词
        slot_keywords = self._extract_slot_keywords(
            request.slot_type, request.keyword_plan
        )

        # 准备原始标题列表
        original_titles = [
            f"{c.candidate_index}. {c.title}"
            for c in request.original_candidates
        ]

        # 准备输入
        prompt_input = {
            "slot_type": request.slot_type,
            "issue_description": request.issue_description,
            "repair_round": request.repair_round,
            "original_titles": "\n".join(original_titles),
            "slot_keywords": ", ".join(slot_keywords),
            "product_anchor": request.keyword_plan.product_anchor.text,
            "rules": rules_text,
        }

        # 执行修复；只在模型结果校验成功后离开重试边界。
        chains = {}

        def invoke_model(model) -> SlotRepairResult:
            """说明 invoke_model 的职责。"""
            chain = chains.get(id(model))
            if chain is None:
                chain = prompt | model.with_structured_output(SlotRepairResult)
                chains[id(model)] = chain
            return SlotRepairResult.model_validate(chain.invoke(prompt_input))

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
            operation="title_slot_repair",
        )

    def _extract_slot_keywords(
        self, slot_type: SlotType, plan: NormalizedKeywordPlan
    ) -> list[str]:
        """提取槽位相关关键词。"""
        if slot_type == "主体词":
            return [plan.product_anchor.text]
        elif slot_type == "核心属性":
            return [
                kw.text
                for kw in plan.keywords
                if kw.group == "ATTRIBUTE_WORDS"
            ]
        elif slot_type == "卖点":
            return [
                kw.text
                for kw in plan.keywords
                if kw.group == "SELLING_POINT_WORDS"
            ]
        elif slot_type == "长尾词":
            return [
                kw.text
                for kw in plan.keywords
                if kw.group == "LONG_TAIL_WORDS"
            ]
        elif slot_type == "营销词":
            return [
                kw.text
                for kw in plan.keywords
                if kw.group == "MARKETING_WORDS"
            ]
        return []

    def _get_system_prompt(self) -> str:
        """获取系统提示词。"""
        return """你是一个专业的 1688 标题修复专家。

你的任务是针对特定槽位的问题，对标题候选进行定向修复。

**修复原则：**
1. 只修复有问题的标题，其他标题保持不变
2. 修复时优先使用槽位相关的关键词
3. 修复后的标题必须符合平台规则
4. 保持标题的可读性和自然性
5. 不要添加未提供的关键词

**修复策略：**
- 第 1 轮：直接替换或调整问题槽位
- 第 2 轮：尝试不同的词序或组合
- 第 3 轮：考虑使用备选关键词
- 第 4 轮：最后尝试，如果仍无法修复则说明

**输出要求：**
- repaired_candidates：修复后的完整候选列表（包括未修改的）
- repair_explanation：说明修复了什么、如何修复的
- remaining_issues：如果还有无法解决的问题，列出来"""

    def _get_user_prompt(self) -> str:
        """获取用户提示词。"""
        return """请修复以下标题的 **{slot_type}** 槽位问题：

**问题描述：** {issue_description}

**当前修复轮次：** 第 {repair_round} 轮（共 4 轮）

**原始标题候选：**
{original_titles}

**商品主体：** {product_anchor}

**槽位可用关键词：** {slot_keywords}

**平台规则：**
{rules}

请修复有问题的标题，并返回完整的候选列表。"""


class TitleRepairOrchestrator:
    """标题修复编排器。

    管理完整的 4 轮修复流程。
    """

    def __init__(self, repair_service: TitleSlotRepairService):
        """初始化编排器。

        Args:
            repair_service: 槽位修复服务
        """
        self.repair_service = repair_service

    def repair_with_rounds(
        self,
        initial_candidates: list[TitleCandidate],
        keyword_plan: NormalizedKeywordPlan,
        identified_issues: list[SlotIssue],
    ) -> tuple[list[TitleCandidate], list[str]]:
        """执行多轮修复。

        Args:
            initial_candidates: 初始候选
            keyword_plan: 关键词规划
            identified_issues: 识别出的问题列表

        Returns:
            (修复后的候选列表, 剩余问题列表)
        """
        current_candidates = initial_candidates
        all_remaining_issues: list[str] = []

        # 按优先级排序问题（主体词 > 核心属性 > 卖点 > 长尾词 > 营销词）
        priority_order: dict[SlotType, int] = {
            "主体词": 1,
            "核心属性": 2,
            "卖点": 3,
            "长尾词": 4,
            "营销词": 5,
        }
        sorted_issues = sorted(
            identified_issues, key=lambda x: priority_order.get(x.slot_type, 999)
        )

        # 对每个问题执行修复（最多 4 轮）
        for issue in sorted_issues:
            for repair_round in range(1, self.repair_service.MAX_REPAIR_ROUNDS + 1):
                request = SlotRepairRequest(
                    slot_type=issue.slot_type,
                    issue_description=issue.issue_description,
                    original_candidates=current_candidates,
                    keyword_plan=keyword_plan,
                    repair_round=repair_round,
                )

                result = self.repair_service.repair_slot(request)

                # 更新当前候选
                current_candidates = result.repaired_candidates

                # 如果没有剩余问题，跳出修复循环
                if not result.remaining_issues:
                    break

                # 如果是最后一轮且仍有问题，记录
                if repair_round == self.repair_service.MAX_REPAIR_ROUNDS:
                    all_remaining_issues.extend(result.remaining_issues)

        return current_candidates, all_remaining_issues
