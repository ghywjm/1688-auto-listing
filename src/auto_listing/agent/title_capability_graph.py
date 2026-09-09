"""Title Capability Graph: LangGraph 1.x StateGraph 实现标题生成能力。

使用 LangGraph 1.x API 重构后的标题生成工作流。
完整流程：外部采集 → 关键词规划 → 标题生成 → 验证 → 修复。
"""

from __future__ import annotations

from typing import Annotated, TypedDict

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages

from auto_listing.domain.agent_session import AgentSession
from auto_listing.domain.keyword_planning import NormalizedKeywordPlan
from auto_listing.domain.title_capability import (
    TitleCapabilityResult,
    evaluate_title_result,
)
from auto_listing.domain.title_models import SlotIssue, TitleCandidate
from auto_listing.services.candidate_terms_builder import (
    CandidateTermsBuilder,
    CandidateTermsTable,
)
from auto_listing.services.candidate_terms_standardizer import (
    CandidateTermsStandardizer,
    StandardizedResult,
)
from auto_listing.services.image_keyword_filter_service import ImageKeywordFilterService
from auto_listing.services.standardized_filter_service import StandardizedFilterService
from auto_listing.services.keyword_plan_normalizer import KeywordPlanNormalizer
from auto_listing.services.keyword_planner_service import KeywordPlannerService
from auto_listing.services.keyword_source_collector import (
    KeywordPool,
    KeywordSourceCollector,
)
from auto_listing.services.title_evidence_normalizer import (
    NormalizedTitleEvidenceSet,
    TitleEvidenceNormalizer,
)
from auto_listing.services.title_generator_service import (
    TitleGeneratorService,
    TitleSemanticReviewer,
)
from auto_listing.services.title_result_store import TitleResultStore
from auto_listing.services.title_slot_repair_service import (
    TitleRepairOrchestrator,
    TitleSlotRepairService,
)
from auto_listing.services.title_validator import (
    TitleValidationResult,
    validate_title_hard_rules,
)


class TitleGraphState(TypedDict):
    """Title Graph 的状态定义。

    LangGraph 1.x 使用 TypedDict 定义状态，支持 Annotated reducer。
    """

    # 基础上下文
    session_id: str
    product_name: str | None
    image_urls: list[str]
    product_info: str

    # 消息历史（使用 add_messages reducer）
    messages: Annotated[list, add_messages]

    # Phase 2 完整流程状态
    keyword_pool: KeywordPool | None  # 外部采集的关键词候选池
    normalized_evidence: NormalizedTitleEvidenceSet | None  # 标准化证据集
    standardized_result: dict | None  # 标准化结果（脚本1）
    visual_audit_result: dict | None  # 多模态审核结果
    filtered_standardized_result: dict | None  # 过滤后的标准化结果（脚本2）
    candidate_terms: CandidateTermsTable | None  # 候选词表
    keyword_planning_rules: str | None  # 关键词规划规则（42条）
    keyword_plan: NormalizedKeywordPlan | None  # LLM 规划后的关键词
    normalized_keyword_plan: dict | None  # 规范化后的关键词规划
    title_template_rules: str | None  # 标题模板规则（8个）
    platform_rules: str | None  # 平台规则（30条）
    title_candidates: list[TitleCandidate]
    validation_results: list[TitleValidationResult]
    identified_issues: list[SlotIssue]
    repair_round: int

    # 迭代控制
    iteration: int
    max_iterations: int

    # 候选标题（保留兼容性）
    candidates: list[str]

    # 最终结果
    result: TitleCapabilityResult | None

    # 错误信息
    error: str | None


def create_title_capability_graph() -> StateGraph:
    """创建 Title Capability Graph (LangGraph 1.x)。

    完整的 Phase 2 流程（对照开发文档和实际工作流）：
    1. collect_keyword_sources: 外部服务采集关键词（同行标题、图搜、SYCM、OCR）
    2. normalize_evidence: 多模态证据标准化
    3. standardize_candidate_terms: 关键词输入标准化（脚本1）
    4. image_keyword_filter: 多模态图片过滤（LLM）
    5. standardized_filter: 标准化过滤（脚本2）
    6. build_candidate_terms: 构建候选词表
    7. load_keyword_planning_rules: 加载关键词规划规则（确定性）
    8. plan_keywords: 关键词统一规划（LLM）
    9. normalize_keyword_plan: 关键词规划整理（确定性脚本）
    10. load_title_writing_rules: 加载标题写作规则（确定性）
    11. generate_titles: 生成标题候选
    12. validate_titles: 硬规则验证
    13. semantic_review: 语义质检
    14. identify_issues: 识别槽位问题
    15. repair_slots: 槽位修复（最多 4 轮）
    16. finalize: 评估最终结果
    """
    # 创建 StateGraph (LangGraph 1.x API)
    graph = StateGraph(TitleGraphState)

    # 添加节点
    graph.add_node("collect_keyword_sources", collect_keyword_sources_node)
    graph.add_node("normalize_evidence", normalize_evidence_node)
    graph.add_node("standardize_candidate_terms", standardize_candidate_terms_node)
    graph.add_node("image_keyword_filter", image_keyword_filter_node)
    graph.add_node("standardized_filter", standardized_filter_node)
    graph.add_node("build_candidate_terms", build_candidate_terms_node)
    graph.add_node("load_keyword_planning_rules", load_keyword_planning_rules_node)
    graph.add_node("plan_keywords", plan_keywords_node)
    graph.add_node("normalize_keyword_plan", normalize_keyword_plan_node)
    graph.add_node("load_title_writing_rules", load_title_writing_rules_node)
    graph.add_node("generate_titles", generate_titles_node)
    graph.add_node("validate_titles", validate_titles_node)
    graph.add_node("semantic_review", semantic_review_node)
    graph.add_node("identify_issues", identify_issues_node)
    graph.add_node("repair_slots", repair_slots_node)
    graph.add_node("finalize", finalize_node)

    # 定义边
    graph.add_edge(START, "collect_keyword_sources")
    graph.add_edge("collect_keyword_sources", "normalize_evidence")
    graph.add_edge("normalize_evidence", "standardize_candidate_terms")
    graph.add_edge("standardize_candidate_terms", "image_keyword_filter")
    graph.add_edge("image_keyword_filter", "standardized_filter")
    graph.add_edge("standardized_filter", "build_candidate_terms")
    graph.add_edge("build_candidate_terms", "load_keyword_planning_rules")
    graph.add_edge("load_keyword_planning_rules", "plan_keywords")
    graph.add_edge("plan_keywords", "normalize_keyword_plan")
    graph.add_edge("normalize_keyword_plan", "load_title_writing_rules")
    graph.add_edge("load_title_writing_rules", "generate_titles")
    graph.add_edge("generate_titles", "validate_titles")
    graph.add_edge("validate_titles", "semantic_review")
    graph.add_edge("semantic_review", "identify_issues")

    # 条件边：根据是否有问题决定修复或结束
    graph.add_conditional_edges(
        "identify_issues",
        decide_repair_or_finalize,
        {
            "repair": "repair_slots",
            "finalize": "finalize",
        },
    )

    # 修复后的条件边：检查是否需要继续修复
    graph.add_conditional_edges(
        "repair_slots",
        decide_continue_repair,
        {
            "continue": "validate_titles",  # 重新验证
            "finalize": "finalize",
        },
    )

    graph.add_edge("finalize", END)

    return graph


async def collect_keyword_sources_node(state: TitleGraphState) -> dict:
    """采集关键词来源节点。

    从多个外部服务采集关键词候选池：
    1. 同行标题解析
    2. 图片搜索
    3. SYCM 关键词
    4. OCR 搜索建议

    注意：这里采集的是原始证据，还未标准化。
    """
    try:
        collector = KeywordSourceCollector()

        # 采集所有来源
        image_value = state.get("image_urls", [None])[0] if state.get("image_urls") else None
        local_image_path = image_value if image_value and not str(image_value).startswith(("http://", "https://")) else None
        image_url = image_value if image_value and local_image_path is None else None
        keyword_pool = await collector.collect_all_sources(
            product_name=state.get("product_name", ""),
            image_url=image_url,
            local_image_path=local_image_path,
        )

        return {
            "keyword_pool": keyword_pool,
            "error": None,
        }
    except Exception as e:
        return {
            "keyword_pool": None,
            "error": f"关键词来源采集失败: {str(e)}",
        }


def normalize_evidence_node(state: TitleGraphState) -> dict:
    """多模态证据标准化节点。

    将来自不同来源的证据标准化为统一的 TitleEvidence 格式。
    """
    keyword_pool = state.get("keyword_pool")
    if not keyword_pool:
        return {
            "normalized_evidence": None,
            "error": "关键词候选池为空，无法标准化",
        }

    try:
        normalizer = TitleEvidenceNormalizer()

        # 标准化所有来源的证据
        normalized_evidence = normalizer.normalize_all(
            peer_titles=keyword_pool.peer_titles,
            image_titles=keyword_pool.image_search_titles,
            sycm_results=keyword_pool.sycm_keywords,
            suggestions=keyword_pool.suggest_keywords,
        )

        return {
            "normalized_evidence": normalized_evidence,
            "error": None,
        }
    except Exception as e:
        return {
            "normalized_evidence": None,
            "error": f"证据标准化失败: {str(e)}",
        }


def standardize_candidate_terms_node(state: TitleGraphState) -> dict:
    """关键词输入标准化节点（脚本1）。

    三路关键词输入的解析、清洗、去重、来源合并、指标保留。
    """
    keyword_pool = state.get("keyword_pool")
    if not keyword_pool:
        return {
            "standardized_result": None,
            "error": "关键词池为空",
        }

    try:
        standardizer = CandidateTermsStandardizer()

        # 从 keyword_pool 构建三路输入格式
        # 1. 高频词结果
        high_freq_result = {
            "product_anchor": state.get("product_name", ""),
            "relevance_check": {
                "is_reliable": True,
                "relevance_status": "related"
            },
            "keyword_groups": {
            "core_keywords": list(keyword_pool.peer_titles or [])[:10],
            "long_tail_keywords": list(keyword_pool.peer_titles or [])[10:30],
            }
        } if keyword_pool.peer_titles else None

        # 2. 下拉词结果
        dropdown_result = {
            "product_name": state.get("product_name", ""),
                "suggestions": list(keyword_pool.suggest_keywords or [])
        } if keyword_pool.suggest_keywords else None

        # 3. 生意参谋结果
        sycm_result = {
            "product_info": state.get("product_name", ""),
            "filtered_terms": [
                {
                    "keyword": k.get("keyword", "") if isinstance(k, dict) else k.keyword,
                    "rank": k.get("rank") if isinstance(k, dict) else getattr(k, "rank", None),
                    "score": k.get("score") if isinstance(k, dict) else getattr(k, "score", None),
                    "can_enter_title": True
                }
                for k in (keyword_pool.sycm_keywords or [])
            ]
        } if keyword_pool.sycm_keywords else None

        # 执行标准化
        standardized_result = standardizer.standardize(
            high_freq_result=high_freq_result,
            dropdown_result=dropdown_result,
            sycm_filter_result=sycm_result,
            product_info=state.get("product_info", ""),
            brand_name="",
            safe_brand_words=None,
        )

        return {
            "standardized_result": standardized_result.model_dump(),
            "error": None,
        }
    except Exception as e:
        return {
            "standardized_result": None,
            "error": f"关键词标准化失败: {str(e)}",
        }


def image_keyword_filter_node(state: TitleGraphState) -> dict:
    """多模态图片过滤节点（LLM）。

    使用 ImageKeywordFilterService 判断哪些关键词与图片不相关。
    """
    standardized_result = state.get("standardized_result")
    if not standardized_result:
        return {
            "visual_audit_result": None,
            "error": "标准化结果为空",
        }

    try:
        filter_service = ImageKeywordFilterService()

        # 提取候选词列表
        candidate_terms = standardized_result.get("candidate_terms", [])

        # 构建关键词列表
        keywords = [
            {
                "term_id": term.get("term_id", ""),
                "keyword": term.get("term_text", ""),
            }
            for term in candidate_terms
        ]

        # 调用多模态过滤
        image_value = (state.get("image_urls") or [""])[0]
        if image_value and not str(image_value).startswith(("http://", "https://", "data:")):
            import base64
            image_value = "data:image/jpeg;base64," + base64.b64encode(open(image_value, "rb").read()).decode()
        result = filter_service.filter_candidate_terms(
            image_url=image_value,
            product_info=state.get("product_info", ""),
            candidate_terms=keywords,
        )

        return {
            "visual_audit_result": result.model_dump(),
            "error": None,
        }
    except Exception as e:
        return {
            "visual_audit_result": None,
            "error": f"多模态过滤失败: {str(e)}",
        }


def standardized_filter_node(state: TitleGraphState) -> dict:
    """标准化过滤节点（脚本2）。

    根据多模态审核结果过滤不相关关键词。
    """
    standardized_result = state.get("standardized_result")
    visual_audit_result = state.get("visual_audit_result")

    if not standardized_result:
        return {
            "filtered_standardized_result": None,
            "error": "标准化结果为空",
        }

    if not visual_audit_result:
        # 如果没有多模态审核结果，直接使用原始标准化结果
        return {
            "filtered_standardized_result": standardized_result,
            "error": None,
        }

    try:
        filter_service = StandardizedFilterService()

        # 执行过滤
        filtered_result = filter_service.filter_by_visual_audit(
            standardized_result=standardized_result,
            visual_audit_result=visual_audit_result,
        )

        return {
            "filtered_standardized_result": filtered_result,
            "error": None,
        }
    except Exception as e:
        return {
            "filtered_standardized_result": standardized_result,  # 失败时使用原始结果
            "error": f"标准化过滤失败: {str(e)}",
        }



    """构建候选词表节点。

    从标准化证据中提取候选词，去重合并，构建统一候选词表。
    """
    normalized_evidence = state.get("normalized_evidence")
    if not normalized_evidence:
        return {
            "candidate_terms": None,
            "error": "标准化证据为空，无法构建候选词表",
        }

    try:
        builder = CandidateTermsBuilder()

        # 构建候选词表
        candidate_terms = builder.build_from_evidences(
            evidence_set=normalized_evidence,
            product_name=state.get("product_name"),
        )

        # 可选：过滤低质量候选词
        # candidate_terms = builder.filter_by_min_score(candidate_terms, min_score=0.3)

        return {
            "candidate_terms": candidate_terms,
            "error": None,
        }
    except Exception as e:
        return {
            "candidate_terms": None,
            "error": f"候选词表构建失败: {str(e)}",
        }


def build_candidate_terms_node(state: TitleGraphState) -> dict:
    """构建候选词表节点。

    从过滤后的标准化结果中构建候选词表。
    """
    filtered_result = state.get("filtered_standardized_result")
    if not filtered_result:
        return {
            "candidate_terms": None,
            "error": "过滤后的标准化结果为空",
        }

    try:
        # 从 filtered_result 提取 candidate_terms
        candidate_terms_data = filtered_result.get("candidate_terms", [])

        # 构建 CandidateTermsTable
        from auto_listing.services.candidate_terms_builder import CandidateTerm as BuilderCandidateTerm

        terms = []
        source_coverage = {}

        for term_data in candidate_terms_data:
            # 提取数据
            term_text = term_data.get("term_text", "")
            sources = term_data.get("sources", [])

            if not term_text:
                continue

            # 计算频次和评分（简化处理）
            frequency = len(sources)
            avg_score = 0.8 if len(sources) >= 2 else 0.5

            # 统计来源覆盖
            for source in sources:
                source_coverage[source] = source_coverage.get(source, 0) + 1

            # 创建候选词
            terms.append(BuilderCandidateTerm(
                term=term_text,
                frequency=frequency,
                avg_score=avg_score,
                sources=sources,
                evidence_ids=[]
            ))

        candidate_terms = CandidateTermsTable(
            terms=terms,
            total_terms=len(terms),
            source_coverage=source_coverage
        )

        return {
            "candidate_terms": candidate_terms,
            "error": None,
        }
    except Exception as e:
        return {
            "candidate_terms": None,
            "error": f"构建候选词表失败: {str(e)}",
        }


def load_keyword_planning_rules_node(state: TitleGraphState) -> dict:
    """加载关键词规划规则节点（确定性）。

    从 RuleKnowledgeService 加载42条关键词规划规则。
    """
    try:
        from auto_listing.services.rule_knowledge_service import RuleKnowledgeService

        rule_service = RuleKnowledgeService()
        planning_rules = rule_service.get_keyword_planning_rules()

        # 格式化规则为文本
        rules_text = "\n\n".join([
            f"[{rule.rule_type}] {rule.content}"
            for rule in planning_rules
        ])

        return {
            "keyword_planning_rules": rules_text,
            "error": None,
        }
    except Exception as e:
        return {
            "keyword_planning_rules": None,
            "error": f"加载关键词规划规则失败: {str(e)}",
        }


def plan_keywords_node(state: TitleGraphState) -> dict:
    """关键词统一规划节点（LLM）。

    使用 KeywordPlannerService 进行关键词规划。
    """
    candidate_terms = state.get("candidate_terms")
    keyword_planning_rules = state.get("keyword_planning_rules")

    if not candidate_terms:
        return {
            "keyword_plan": None,
            "error": "候选词表为空",
        }

    try:
        planner = KeywordPlannerService()

        standardized_result = {
            "product_name": state.get("product_name", ""),
            "candidate_terms": [term.model_dump(mode="json") for term in candidate_terms.terms],
        }
        keyword_plan = planner.plan_keywords(
            standardized_result=standardized_result,
            knowledge_result={"rules_text": keyword_planning_rules or ""},
        )

        return {
            "keyword_plan": keyword_plan,
            "error": None,
        }
    except Exception as e:
        return {
            "keyword_plan": None,
            "error": f"关键词规划失败: {str(e)}",
        }


def normalize_keyword_plan_node(state: TitleGraphState) -> dict:
    """关键词规划整理节点（确定性）。

    使用 KeywordPlanNormalizer 进行整理、去重、长度计算、合法性检查。
    """
    keyword_plan = state.get("keyword_plan")

    if not keyword_plan:
        return {
            "normalized_keyword_plan": None,
            "error": "关键词规划为空",
        }

    try:
        normalizer = KeywordPlanNormalizer()

        # 转换为字典格式
        if hasattr(keyword_plan, "model_dump"):
            plan_dict = keyword_plan.model_dump()
        elif hasattr(keyword_plan, "dict"):
            plan_dict = keyword_plan.dict()
        else:
            plan_dict = keyword_plan

        # 执行整理
        normalized = normalizer.normalize(plan_dict)

        return {
            "normalized_keyword_plan": normalized.model_dump(),
            "error": None,
        }
    except Exception as e:
        return {
            "normalized_keyword_plan": None,
            "error": f"关键词规划整理失败: {str(e)}",
        }


def load_title_writing_rules_node(state: TitleGraphState) -> dict:
    """加载标题写作规则节点（确定性）。

    从 RuleKnowledgeService 加载标题模板规则（8个）和平台规则（30条）。
    """
    try:
        from auto_listing.services.rule_knowledge_service import RuleKnowledgeService

        rule_service = RuleKnowledgeService()
        template_rules = rule_service.get_title_template_rules()
        platform_rules = rule_service.get_platform_title_rules()

        # 格式化模板规则
        template_rules_text = "\n\n".join([
            f"【优先级{rule.priority}】{rule.description}\n"
            f"模板：{rule.template}\n"
            f"格式说明：{rule.format_detail}\n"
            f"适用场景：{rule.applicable_scenarios}\n"
            f"示例：{rule.examples[0] if rule.examples else '无'}"
            for rule in template_rules
        ])

        # 格式化平台规则
        platform_rules_text = "\n".join([
            f"{i+1}. [{rule.rule_type}] {rule.content}"
            for i, rule in enumerate(platform_rules)
        ])

        return {
            "title_template_rules": template_rules_text,
            "platform_rules": platform_rules_text,
            "error": None,
        }
    except Exception as e:
        return {
            "title_template_rules": None,
            "platform_rules": None,
            "error": f"加载标题写作规则失败: {str(e)}",
        }


def generate_titles_node(state: TitleGraphState) -> dict:
    """生成标题候选节点。"""
    normalized_keyword_plan = state.get("normalized_keyword_plan")
    title_template_rules = state.get("title_template_rules")
    platform_rules = state.get("platform_rules")

    if not normalized_keyword_plan:
        return {
            "title_candidates": [],
            "error": "规范化关键词规划为空",
        }

    try:
        generator = TitleGeneratorService()

        # 使用规范化后的关键词规划
        # TODO: 这里需要将 normalized_keyword_plan 转换回 KeywordPlan 格式
        # 临时使用原始 keyword_plan
        keyword_plan = state.get("keyword_plan")

        # 生成标题
        import json
        result = generator.generate_titles(
            product_info=state.get("product_info", ""),
            current_title="",
            task_type="new_listing",
            iteration=state.get("iteration", 0),
            target_count=5,
            title_planning_json=normalized_keyword_plan,
            title_generation_context=json.dumps({"product_name": state.get("product_name")}, ensure_ascii=False),
            title_template_rules_text=title_template_rules,
            platform_rules_text=platform_rules,
            locked_valid_candidates_json=[],
            failed_candidate_slots_json=[],
            seen_titles_json=[],
            keyword_usage_ledger_json={},
        )

        # 提取标题文本（保持兼容性）
        candidate_texts = [c.title for c in result.candidate_titles]

        return {
            "title_candidates": result.candidate_titles,
            "candidates": candidate_texts,
            "error": None,
        }
    except Exception as e:
        return {
            "title_candidates": [],
            "candidates": [],
            "error": f"标题生成失败: {str(e)}",
        }


def validate_titles_node(state: TitleGraphState) -> dict:
    """硬规则验证节点。"""
    title_candidates = state.get("title_candidates", [])

    validation_results = []
    for candidate in title_candidates:
        result = validate_title_hard_rules(candidate.title)
        validation_results.append(result)

    return {
        "validation_results": validation_results,
    }


def semantic_review_node(state: TitleGraphState) -> dict:
    """语义质检节点。"""
    title_candidates = state.get("title_candidates", [])

    try:
        reviewer = TitleSemanticReviewer()

        hard_pass = [c.model_dump(mode="json") for c, check in zip(title_candidates, state.get("validation_results", [])) if check.is_valid]
        reviewer.review_titles(
            product_info=state.get("product_info", ""),
            hard_pass_candidates_json=hard_pass,
            locked_valid_candidates_json=[],
            title_template_rules_text=state.get("title_template_rules") or "",
            platform_rules_text=state.get("platform_rules") or "",
        )

        return {"error": None}
    except Exception as e:
        return {"error": f"语义质检失败: {str(e)}"}


def identify_issues_node(state: TitleGraphState) -> dict:
    """识别槽位问题节点。"""
    title_candidates = state.get("title_candidates", [])
    validation_results = state.get("validation_results", [])

    identified_issues: list[SlotIssue] = []

    # 分析验证结果，识别槽位级别的问题
    # 这里是简化逻辑，实际应该更复杂

    # 统计不合格的候选
    invalid_indices = [
        i + 1
        for i, result in enumerate(validation_results)
        if not result.is_valid
    ]

    if invalid_indices:
        # 分析具体是什么槽位的问题
        # 示例：检查字符超限问题
        for i, result in enumerate(validation_results):
            if not result.is_valid and result.char_units_over_limit:
                identified_issues.append(
                    SlotIssue(
                        slot_type="营销词",
                        issue_description=f"字符超限（{result.char_units} > 60）",
                        affected_candidates=[i + 1],
                        repair_strategy="删除或缩短营销词",
                    )
                )

    return {
        "identified_issues": identified_issues,
    }


def repair_slots_node(state: TitleGraphState) -> dict:
    """槽位修复节点。"""
    keyword_plan = state.get("keyword_plan")
    title_candidates = state.get("title_candidates", [])
    identified_issues = state.get("identified_issues", [])
    repair_round = state.get("repair_round", 0)

    if not keyword_plan or not identified_issues:
        return {
            "repair_round": repair_round,
        }

    try:
        repair_service = TitleSlotRepairService()
        orchestrator = TitleRepairOrchestrator(repair_service)

        # 执行修复
        repaired_candidates, remaining_issues = orchestrator.repair_with_rounds(
            initial_candidates=title_candidates,
            keyword_plan=keyword_plan,
            identified_issues=identified_issues,
        )

        # 更新候选列表
        candidate_texts = [c.title for c in repaired_candidates]

        return {
            "title_candidates": repaired_candidates,
            "candidates": candidate_texts,
            "identified_issues": [
                SlotIssue(
                    slot_type="主体词",
                    issue_description=issue,
                    affected_candidates=[],
                    repair_strategy="",
                )
                for issue in remaining_issues
            ],
            "repair_round": repair_round + 1,
        }
    except Exception as e:
        return {
            "error": f"槽位修复失败: {str(e)}",
            "repair_round": repair_round + 1,
        }


def decide_repair_or_finalize(state: TitleGraphState) -> str:
    """决定是否需要修复。"""
    identified_issues = state.get("identified_issues", [])
    repair_round = state.get("repair_round", 0)

    # 如果没有问题，或已修复多轮，结束
    if not identified_issues or repair_round >= 4:
        return "finalize"

    return "repair"


def decide_continue_repair(state: TitleGraphState) -> str:
    """决定是否继续修复。"""
    repair_round = state.get("repair_round", 0)
    identified_issues = state.get("identified_issues", [])

    # 如果还有问题且未达最大轮次，继续
    if identified_issues and repair_round < 4:
        return "continue"

    return "finalize"


def finalize_node(state: TitleGraphState) -> dict:
    """最终评估结果并持久化。"""
    candidates = state.get("candidates", [])
    error = state.get("error")
    repair_round = state.get("repair_round", 0)
    session_id = state.get("session_id")

    # 使用 evaluate_title_result 生成最终结果
    result = evaluate_title_result(
        candidates=candidates,
        execution_completed=error is None,
        execution_error=error,
        iterations=repair_round,
    )

    # 持久化结果到 Artifact Store
    if session_id:
        try:
            store = TitleResultStore()
            artifact_ref = store.save_result(
                task_id=session_id,
                result=result,
                version="v1",
            )
            # artifact_ref 已保存，不需要设置到 result 对象上
            # 因为 TitleCapabilityResult 模型中没有 artifact_ref 字段
        except Exception as e:
            # 持久化失败不影响主流程
            print(f"Warning: Failed to save title result: {e}")

    return {
        "result": result,
    }


async def run_title_capability(
    session: AgentSession,
    product_name: str | None,
    image_urls: list[str],
    product_info: str,
    max_iterations: int = 3,
) -> TitleCapabilityResult:
    """运行标题生成能力（Phase 2 完整流程）。

    这是对外的主入口函数。

    工作流：
    1. 外部服务采集关键词（同行标题、图搜、SYCM、OCR）
    2. 关键词规划（从候选池中筛选和分组）
    3. 标题生成（5 个候选）
    4. 硬规则验证
    5. 语义质检
    6. 识别槽位问题
    7. 槽位修复（最多 4 轮）
    8. 最终评估
    """
    # 创建 graph
    graph = create_title_capability_graph()

    # 编译 graph (LangGraph 1.x API)
    app = graph.compile()

    # 初始状态
    initial_state: TitleGraphState = {
        "session_id": session.session_id,
        "product_name": product_name,
        "image_urls": image_urls,
        "product_info": product_info,
        "messages": [],
        "keyword_pool": None,
        "normalized_evidence": None,
        "candidate_terms": None,
        "keyword_plan": None,
        "title_candidates": [],
        "validation_results": [],
        "identified_issues": [],
        "repair_round": 0,
        "iteration": 0,
        "max_iterations": max_iterations,
        "candidates": [],
        "result": None,
        "error": None,
    }

    # 运行 graph (LangGraph 1.x 使用 ainvoke)
    final_state = await app.ainvoke(initial_state)

    # 返回结果
    result = final_state["result"]
    if result is None:
        # 不应该发生
        result = evaluate_title_result(
            candidates=[],
            execution_completed=False,
            execution_error="Graph 未返回结果",
        )

    return result
