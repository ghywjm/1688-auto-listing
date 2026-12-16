"""Title Capability Graph: LangGraph 1.x StateGraph 实现标题生成能力。

使用 LangGraph 1.x API 重构后的标题生成工作流。
完整流程：外部采集 → 关键词规划 → 标题生成 → 验证 → 修复。
"""

from __future__ import annotations

import inspect
import asyncio
import re
import time
from functools import wraps
from pathlib import Path
from typing import Annotated, Any, NotRequired, TypedDict
from urllib.parse import quote, urlencode, urlparse

from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages

from auto_listing.application.ports import ArtifactRepository
from auto_listing.domain.keyword_planning import NormalizedKeywordPlan
from auto_listing.domain.title_capability import (
    TitleCapabilityResult,
    TitleReviewCandidate,
    evaluate_title_result,
)
from auto_listing.domain.title_models import SlotIssue, TitleCandidate
from auto_listing.services.candidate_terms_standardizer import (
    CandidateTermsStandardizer,
)
from auto_listing.services.image_keyword_filter_service import ImageKeywordFilterService
from auto_listing.services.standardized_filter_service import StandardizedFilterService
from auto_listing.services.keyword_plan_normalizer import KeywordPlanNormalizer
from auto_listing.services.keyword_planner_service import KeywordPlannerService
from auto_listing.services.keyword_source_collector import (
    KeywordPool,
    KeywordSourceCollector,
)
from auto_listing.services.title_generator_service import (
    TitleGeneratorService,
    TitleSemanticReviewer,
)
from auto_listing.services.title_result_store import TitleResultStore
from auto_listing.services.title_validator import (
    TitleValidationResult,
    validate_title_hard_rules,
)
from auto_listing.adapters.image_search_collector_http import ImageSearchCollectorHttpAdapter
from auto_listing.adapters.suggest_collector_http import SuggestCollectorHttpAdapter
from auto_listing.adapters.sycm_collector_http import SycmCollectorHttpAdapter
from auto_listing.config import Settings
from auto_listing.storage.artifact_store import ArtifactStore
from auto_listing.services.competitor_result_cleaner import clean_competitor_result, _items
from auto_listing.services.keyword_parser_service import (
    KeywordParserService,
    parse_keyword_response,
)


class TitleGraphInput(TypedDict):
    """标题子图从父图接收的固定商品输入和重试轮次。"""

    session_id: str
    shop_id: NotRequired[str]
    task_id: str | None
    product_name: str | None
    image_urls: list[str]
    product_info: str
    title_retry_count: int


class TitleGraphOutput(TypedDict):
    """标题子图只向父图交付规范化结果。"""

    title_result: TitleCapabilityResult


class TitleGraphState(TitleGraphInput):
    """Title Graph 的状态定义。

    LangGraph 1.x 使用 TypedDict 定义状态，支持 Annotated reducer。
    """

    # 消息历史（使用 add_messages reducer）
    messages: Annotated[list, add_messages]

    # Phase 2 完整流程状态
    keyword_pool: KeywordPool | None  # 外部采集的关键词候选池
    image_search_raw: dict
    competitor_items: list[dict]
    competitor_cleaning_result: dict
    keyword_parse_request: dict
    keyword_parse_raw: str
    competitor_parse_result: dict
    keyword_parse_stats: dict
    standardized_result: dict | None  # 标准化结果（脚本1）
    visual_audit_result: dict | None  # 多模态审核结果
    filtered_standardized_result: dict | None  # 过滤后的标准化结果（脚本2）
    keyword_planning_rules: str | None  # 关键词规划规则（42条）
    keyword_plan: NormalizedKeywordPlan | None  # LLM 规划后的关键词
    normalized_keyword_plan: dict | None  # 规范化后的关键词规划
    title_template_rules: str | None  # 标题模板规则（8个）
    platform_rules: str | None  # 平台规则（30条）
    title_candidates: list[TitleCandidate]
    validation_results: list[TitleValidationResult]
    review_candidates: list[dict]
    semantic_review_result: dict | None
    identified_issues: list[SlotIssue]
    locked_valid_candidates: list[dict]
    failed_candidate_slots: list[dict]
    seen_titles: list[str]
    keyword_usage_ledger: dict
    retry_feedback: dict
    current_target_count: int
    fallback_mode: bool
    repair_round: int

    # 迭代控制
    iteration: int
    max_iterations: int

    # 候选标题（保留兼容性）
    candidates: list[str]

    # 最终结果

    # 错误信息
    error: str | None
    title_result: TitleCapabilityResult
    failed_node: str | None
    completed_nodes: list[str]
    resume_until: str | None
    last_retry_count: int
    deadline_at: float


def _checkpointable_node(name, handler):
    """保存节点成功边界，失败返回结果供父图汇流，重试复用成功前缀。"""

    @wraps(handler)
    async def run(state):
        """执行当前步骤，人工重试时只跳过失败位置之前的成功步骤。"""
        resume_until = state.get("resume_until")
        if resume_until and resume_until != name and name in state.get("completed_nodes", []):
            return {}
        try:
            remaining = state.get("deadline_at", time.time() + 1800) - time.time()
            if remaining <= 0:
                raise TimeoutError("标题自动处理已超时")
            operation = (
                handler(state)
                if inspect.iscoroutinefunction(handler)
                else asyncio.to_thread(handler, state)
            )
            result = await asyncio.wait_for(operation, remaining)
            if result.get("error"):
                raise RuntimeError(str(result["error"]))
            return {
                **result,
                "completed_nodes": [*state.get("completed_nodes", []), name],
                "resume_until": None,
                "failed_node": None,
            }
        except Exception as exc:
            return {
                "error": f"{name}: {str(exc) or '节点超时'}",
                "failed_node": name,
                "resume_until": None,
            }

    return run


def create_title_capability_graph(*, artifact_store: ArtifactRepository | None = None) -> StateGraph:
    """创建 Title Capability Graph (LangGraph 1.x)。

    完整的 Phase 2 流程（对照开发文档和实际工作流）：
    1. collect_keyword_sources: 外部服务采集关键词（同行标题、图搜、SYCM、OCR）
    2. standardize_candidate_terms: 关键词输入标准化（脚本1）
    3. image_keyword_filter: 多模态图片过滤（LLM）
    4. standardized_filter: 标准化过滤（脚本2）
    5. load_keyword_planning_rules: 加载关键词规划规则（确定性）
    6. plan_keywords: 关键词统一规划（LLM）
    7. normalize_keyword_plan: 关键词规划整理（确定性脚本）
    8. load_title_writing_rules: 加载标题写作规则（确定性）
    9. generate_titles: 生成标题候选
    10. validate_titles: 硬规则验证
    11. semantic_review: 语义质检
    12. identify_issues: 识别槽位问题
    13. repair_slots: 槽位修复（最多 4 轮）
    14. finalize: 评估最终结果
    """
    # 创建 StateGraph (LangGraph 1.x API)
    graph = StateGraph(
        TitleGraphState, input_schema=TitleGraphInput, output_schema=TitleGraphOutput
    )

    def add_node(name, handler):
        """执行 add_node 对应的处理逻辑。"""
        graph.add_node(
            name, _checkpointable_node(name, handler), metadata={"listing_scope": "title"}
        )

    # 技术错误不提交当前节点，恢复时会从该节点重新执行。
    add_node("collect_keyword_sources", collect_keyword_sources_node)
    add_node("standardize_candidate_terms", standardize_candidate_terms_node)
    add_node("image_keyword_filter", image_keyword_filter_node)
    add_node("standardized_filter", standardized_filter_node)
    add_node("load_keyword_planning_rules", load_keyword_planning_rules_node)
    add_node("plan_keywords", plan_keywords_node)
    add_node("normalize_keyword_plan", normalize_keyword_plan_node)
    add_node("load_title_writing_rules", load_title_writing_rules_node)
    add_node("generate_titles", generate_titles_node)
    add_node("validate_titles", validate_titles_node)
    add_node("semantic_review", semantic_review_node)
    add_node("identify_issues", identify_issues_node)
    add_node("repair_slots", repair_slots_node)
    graph.add_node(
        "finalize",
        lambda state: finalize_node(state, artifact_store=artifact_store),
        metadata={"listing_scope": "title"},
    )

    # 定义边
    stages = [
        ("collect_image_search", collect_image_search_node),
        ("parse_image_search_result", parse_image_search_result_node),
        ("clean_competitor_items", clean_competitor_items_node),
        ("build_keyword_parse_request", build_keyword_parse_request_node),
        ("infer_competitor_keywords", infer_competitor_keywords_node),
        ("parse_competitor_keywords", parse_competitor_keywords_node),
        ("validate_competitor_keywords", validate_competitor_keywords_node),
    ]
    for name, handler in stages:
        add_node(name, handler)
    graph.add_node("initialize", initialize_title_node, metadata={"listing_scope": "title"})
    graph.add_edge(START, "initialize")
    graph.add_edge("initialize", stages[0][0])
    for index, (name, _) in enumerate(stages):
        next_node = stages[index + 1][0] if index + 1 < len(stages) else "collect_keyword_sources"
        graph.add_conditional_edges(
            name, keyword_stage_route, {"continue": next_node, "failed": "finalize"}
        )
    graph.add_conditional_edges(
        "collect_keyword_sources",
        keyword_stage_route,
        {"continue": "standardize_candidate_terms", "failed": "finalize"},
    )
    graph.add_conditional_edges(
        "standardize_candidate_terms",
        keyword_stage_route,
        {"continue": "image_keyword_filter", "failed": "finalize"},
    )
    graph.add_conditional_edges(
        "image_keyword_filter",
        keyword_stage_route,
        {"continue": "standardized_filter", "failed": "finalize"},
    )
    graph.add_conditional_edges(
        "standardized_filter",
        keyword_stage_route,
        {"continue": "load_keyword_planning_rules", "failed": "finalize"},
    )
    graph.add_conditional_edges(
        "load_keyword_planning_rules",
        keyword_stage_route,
        {"continue": "plan_keywords", "failed": "finalize"},
    )
    graph.add_conditional_edges(
        "plan_keywords",
        keyword_stage_route,
        {"continue": "normalize_keyword_plan", "failed": "finalize"},
    )
    graph.add_conditional_edges(
        "normalize_keyword_plan",
        keyword_stage_route,
        {"continue": "load_title_writing_rules", "failed": "finalize"},
    )
    graph.add_conditional_edges(
        "load_title_writing_rules",
        keyword_stage_route,
        {"continue": "generate_titles", "failed": "finalize"},
    )
    graph.add_conditional_edges(
        "generate_titles",
        keyword_stage_route,
        {"continue": "validate_titles", "failed": "finalize"},
    )
    graph.add_conditional_edges(
        "validate_titles",
        keyword_stage_route,
        {"continue": "semantic_review", "failed": "finalize"},
    )
    graph.add_conditional_edges(
        "semantic_review",
        keyword_stage_route,
        {"continue": "identify_issues", "failed": "finalize"},
    )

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
            "continue": "generate_titles",
            "finalize": "finalize",
        },
    )

    graph.add_edge("finalize", END)

    return graph


def keyword_stage_route(state):
    """执行 keyword_stage_route 对应的处理逻辑。"""
    return "failed" if state.get("error") else "continue"


def _keyword_stage(name, operation):
    """执行 _keyword_stage 对应的处理逻辑。"""
    try:
        return {**operation(), "error": None}
    except Exception as exc:
        return {"error": f"{name}: {exc}"}


def _image_search_failed(raw: dict) -> bool:
    """图搜服务可能在 HTTP 200 响应中明确标记采集失败。"""
    return raw.get("success") is False or raw.get("collection_success") is False


def collect_image_search_node(state):
    """执行 collect_image_search_node 对应的处理逻辑。"""

    def run():
        """执行 run 对应的处理逻辑。"""
        value = (state.get("image_urls") or [""])[0]
        if not value:
            raise ValueError("缺少图搜图片")
        settings = Settings()
        parsed = urlparse(str(value))
        public_base_url = str(getattr(settings, "public_base_url", "") or "").strip()
        if parsed.scheme not in {"http", "https"} and public_base_url:
            session_id = str(state.get("session_id") or "").strip()
            asset_id = Path(str(value)).stem
            if not session_id or not asset_id.startswith("main_"):
                raise ValueError("云部署标题图搜只能使用已上传的 Session 主图素材")
            value = (
                public_base_url.rstrip("/")
                + "/api/v2/agent/sessions/"
                + quote(session_id, safe="")
                + "/assets/"
                + quote(asset_id, safe="")
                + "/content"
            )
            shop_id = state.get("shop_id")
            if shop_id and shop_id != "jumiao":
                value += "?" + urlencode({"shop_id": shop_id})
        with ImageSearchCollectorHttpAdapter(
            base_url=settings.image_search_base_url,
            api_token=settings.image_search_api_token.get_secret_value(),
        ) as adapter:
            remote = str(value).startswith(("https://", "http://"))
            raw = adapter.collect_raw(
                image_url=value if remote else None, local_image_path=None if remote else value
            )
        if _image_search_failed(raw):
            raise ValueError(raw.get("failure_reason") or "图搜采集失败")
        return {"image_search_raw": raw}

    return _keyword_stage("图搜采集", run)


def parse_image_search_result_node(state):
    """执行 parse_image_search_result_node 对应的处理逻辑。"""

    def run():
        """执行 run 对应的处理逻辑。"""
        items = _items(state["image_search_raw"])
        if not items:
            raise ValueError("图搜响应中没有商品")
        return {"competitor_items": items}

    return _keyword_stage("解析图搜结果", run)


def clean_competitor_items_node(state):
    """执行 clean_competitor_items_node 对应的处理逻辑。"""
    return _keyword_stage(
        "竞品数据清洗",
        lambda: {"competitor_cleaning_result": clean_competitor_result(state["competitor_items"])},
    )


def build_keyword_parse_request_node(state):
    """执行 build_keyword_parse_request_node 对应的处理逻辑。"""

    def run():
        """执行 run 对应的处理逻辑。"""
        info = state.get("product_info") or state.get("product_name")
        if not info:
            raise ValueError("缺少商品信息")
        return {
            "keyword_parse_request": {
                "product_info": info,
                "current_title": "",
                "task_type": "new_listing",
                "clean_titles": state["competitor_cleaning_result"]["clean_titles_text"],
            }
        }

    return _keyword_stage("组装关键词请求", run)


def infer_competitor_keywords_node(state):
    """执行 infer_competitor_keywords_node 对应的处理逻辑。"""
    return _keyword_stage(
        "关键词模型推理",
        lambda: {
            "keyword_parse_raw": KeywordParserService().generate_raw(state["keyword_parse_request"])
        },
    )


def parse_competitor_keywords_node(state):
    """执行 parse_competitor_keywords_node 对应的处理逻辑。"""
    return _keyword_stage(
        "解析模型响应",
        lambda: {
            "competitor_parse_result": parse_keyword_response(
                state["keyword_parse_raw"]
            ).model_dump()
        },
    )


def validate_competitor_keywords_node(state):
    """执行 validate_competitor_keywords_node 对应的处理逻辑。"""

    def run():
        """执行 run 对应的处理逻辑。"""
        result = state["competitor_parse_result"]
        groups = result["keyword_groups"]
        titles = state["competitor_cleaning_result"]["clean_titles"]
        records = []
        for category, values in groups.items():
            subgroups = values if isinstance(values, dict) else {category: values}
            for name, words in subgroups.items():
                for word in words:
                    indexes = [i + 1 for i, title in enumerate(titles) if word in title]
                    records.append(
                        {
                            "term_text": word,
                            "category": name,
                            "source": "image_search_competitor",
                            "frequency": len(indexes),
                            "evidence_indexes": indexes,
                        }
                    )
        if not records:
            raise ValueError("同行解析没有任何关键词")
        return {
            "keyword_parse_stats": {
                "input_titles": len(titles),
                "classified_terms": len(records),
                "unique_terms": len({r["term_text"] for r in records}),
                "records": records,
            }
        }

    return _keyword_stage("检查解析完整性", run)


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
        settings = Settings()
        with SycmCollectorHttpAdapter(
            base_url=settings.sycm_base_url,
            api_token=settings.sycm_api_token.get_secret_value(),
            shop_id=settings.sycm_shop_id or None,
        ) as sycm_collector:
            collector = KeywordSourceCollector(
                image_search_collector=ImageSearchCollectorHttpAdapter(
                    base_url=settings.image_search_base_url,
                    api_token=settings.image_search_api_token.get_secret_value(),
                ),
                sycm_collector=sycm_collector,
                suggest_collector=SuggestCollectorHttpAdapter(
                    base_url=settings.suggest_base_url,
                    api_key=settings.suggest_api_key.get_secret_value(),
                ),
            )

            keyword_pool = await collector.collect_all_sources(
                product_name=state.get("product_name") or "",
                product_info=state.get("product_info", ""),
                competitor_parse_result=state["competitor_parse_result"],
            )
        keyword_pool.competitor_cleaning_result = state["competitor_cleaning_result"]
        keyword_pool.keyword_parse_raw = state["keyword_parse_raw"]
        keyword_pool.image_search_titles = state["competitor_cleaning_result"]["clean_titles"]

        return {
            "keyword_pool": keyword_pool,
            "error": None,
        }
    except Exception as e:
        return {
            "keyword_pool": None,
            "error": f"关键词来源采集失败: {str(e)}",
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
        high_freq_result = keyword_pool.competitor_parse_result
        if not high_freq_result:
            raise ValueError("缺少同行模型解析结果，不能用其他来源冒充同行词")

        # 2. 下拉词结果
        dropdown_result = (
            {
                "product_name": state.get("product_name", ""),
                "suggestions": keyword_pool.suggest_keywords or [],
            }
            if keyword_pool.suggest_keywords
            else None
        )

        # 3. 生意参谋结果
        sycm_result = (
            {
                "product_info": state.get("product_name", ""),
                "filtered_terms": [
                    {**k, "can_enter_title": True} for k in (keyword_pool.sycm_keywords or [])
                ],
            }
            if keyword_pool.sycm_keywords
            else None
        )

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

            image_value = (
                "data:image/jpeg;base64,"
                + base64.b64encode(open(image_value, "rb").read()).decode()
            )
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


def load_keyword_planning_rules_node(state: TitleGraphState) -> dict:
    """加载关键词规划规则节点（确定性）。

    从 RuleKnowledgeService 加载42条关键词规划规则。
    """
    try:
        from auto_listing.services.rule_knowledge_service import RuleKnowledgeService

        rule_service = RuleKnowledgeService()
        planning_rules = rule_service.get_keyword_planning_rules()

        # 格式化规则为文本
        rules_text = "\n\n".join([f"[{rule.rule_type}] {rule.content}" for rule in planning_rules])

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
    filtered_standardized_result = state.get("filtered_standardized_result")
    keyword_planning_rules = state.get("keyword_planning_rules")

    if not filtered_standardized_result:
        return {
            "keyword_plan": None,
            "error": "过滤后的标准化结果为空",
        }

    try:
        planner = KeywordPlannerService()

        # 直接使用 filtered_standardized_result
        keyword_plan = planner.plan_keywords(
            standardized_result=filtered_standardized_result,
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

        raw_plan = keyword_plan.model_dump()

        # 执行整理
        normalized = normalizer.normalize(raw_plan)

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
        template_rules_text = "\n\n".join(
            [
                f"【优先级{rule.priority}】{rule.description}\n"
                f"模板：{rule.template}\n"
                f"格式说明：{rule.format_detail}\n"
                f"适用场景：{rule.applicable_scenarios}\n"
                f"示例：{rule.examples[0] if rule.examples else '无'}"
                for rule in template_rules
            ]
        )

        # 格式化平台规则
        platform_rules_text = "\n".join(
            [f"{i + 1}. [{rule.rule_type}] {rule.content}" for i, rule in enumerate(platform_rules)]
        )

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
        import json

        iteration = state.get("iteration", 0)
        target_count = state.get("current_target_count", 5)
        locked = state.get("locked_valid_candidates", [])
        failed_slots = state.get("failed_candidate_slots", [])
        seen_titles = state.get("seen_titles", [])
        result = generator.generate_titles(
            product_info=state.get("product_info", ""),
            current_title="",
            task_type="new_listing",
            iteration=iteration,
            target_count=target_count,
            title_planning_json=normalized_keyword_plan,
            title_generation_context=json.dumps(
                {
                    "product_name": state.get("product_name"),
                    "fallback_mode": state.get("fallback_mode", False),
                    "fallback_instruction": (
                        "使用完整可用词池集中生成至少一条严格合格标题"
                        if state.get("fallback_mode")
                        else ""
                    ),
                },
                ensure_ascii=False,
            ),
            title_template_rules_text=title_template_rules or "",
            platform_rules_text=platform_rules or "",
            locked_valid_candidates_json=locked,
            failed_candidate_slots_json=failed_slots,
            seen_titles_json=seen_titles,
            keyword_usage_ledger_json=state.get("keyword_usage_ledger", {}),
            retry_feedback_json=state.get("retry_feedback", {}),
        )

        candidates = result.candidate_titles
        if iteration > 0:
            allowed_indexes = {slot.get("candidate_index") for slot in failed_slots}
            candidates = [
                candidate
                for candidate in candidates
                if candidate.candidate_index in allowed_indexes
            ]
        candidate_texts = [candidate.title for candidate in candidates]
        updated_seen = list(dict.fromkeys([*seen_titles, *candidate_texts]))

        return {
            "title_candidates": candidates,
            "candidates": candidate_texts,
            "seen_titles": updated_seen,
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
        result = validate_title_hard_rules(
            candidate.title,
            required_product_name=state.get("product_name"),
        )
        validation_results.append(result)

    choices = {item["title"]: dict(item) for item in state.get("review_candidates", [])}
    for candidate, check in zip(title_candidates, validation_results):
        if check.char_units == 60 and candidate.title not in choices:
            choices[candidate.title] = {
                "title": candidate.title,
                "round": state.get("iteration", 0) + 1,
                "char_units": check.char_units,
                "hard_pass": check.is_valid,
                "failure_codes": check.failure_codes,
                "failure_reasons": check.failure_reasons,
                "semantic_review": None,
            }
    return {
        "validation_results": validation_results,
        "review_candidates": list(choices.values()),
    }


def semantic_review_node(state: TitleGraphState) -> dict:
    """语义质检节点。"""
    title_candidates = state.get("title_candidates", [])

    try:
        reviewer = TitleSemanticReviewer()

        hard_pass = [
            candidate.model_dump(mode="json")
            for candidate, check in zip(
                title_candidates,
                state.get("validation_results", []),
            )
            if check.is_valid
        ]
        if not hard_pass:
            return {
                "semantic_review_result": {
                    "candidate_checks": [],
                    "review_summary": "没有通过硬规则的候选标题",
                },
                "error": None,
            }
        review = reviewer.review_titles(
            product_info=state.get("product_info", ""),
            hard_pass_candidates_json=hard_pass,
            locked_valid_candidates_json=state.get("locked_valid_candidates", []),
            title_template_rules_text=state.get("title_template_rules") or "",
            platform_rules_text=state.get("platform_rules") or "",
        )

        return {
            "semantic_review_result": review.model_dump(mode="json"),
            "error": None,
        }
    except Exception as e:
        return {
            "semantic_review_result": None,
            "error": f"语义质检失败: {str(e)}",
        }


def identify_issues_node(state: TitleGraphState) -> dict:
    """合并硬规则与语义审核，锁定合格标题并生成失败槽位。"""
    title_candidates = state.get("title_candidates", [])
    validation_results = state.get("validation_results", [])
    target_count = state.get("current_target_count", 5)
    review_result = state.get("semantic_review_result") or {}
    semantic_checks = {
        item.get("candidate_index"): item
        for item in review_result.get("candidate_checks", [])
        if isinstance(item, dict)
    }
    choices = {item["title"]: dict(item) for item in state.get("review_candidates", [])}
    for candidate in title_candidates:
        if candidate.title in choices and candidate.candidate_index in semantic_checks:
            choices[candidate.title]["semantic_review"] = semantic_checks[candidate.candidate_index]
    locked_by_index: dict[int, dict[str, Any]] = {
        int(item["candidate_index"]): dict(item)
        for item in state.get("locked_valid_candidates", [])
        if isinstance(item, dict) and isinstance(item.get("candidate_index"), int)
    }
    failed_slots: list[dict] = []
    current_indexes: set[int] = set()
    locked_titles = {item.get("title") for item in locked_by_index.values()}

    for candidate, hard_check in zip(title_candidates, validation_results):
        index = candidate.candidate_index
        if index < 1 or index > target_count:
            continue
        current_indexes.add(index)
        failure_codes = list(hard_check.failure_codes)
        failure_reasons = list(hard_check.failure_reasons)
        semantic_check = semantic_checks.get(index)
        if hard_check.is_valid:
            if not semantic_check:
                failure_codes.append("SEMANTIC_REVIEW_MISSING")
                failure_reasons.append("缺少该标题的语义审核结果")
            elif str(semantic_check.get("overall_status", "")).lower() != "pass":
                failure_codes.extend(semantic_check.get("failure_codes", []))
                failure_reasons.extend(semantic_check.get("failure_reasons", []))
                if not semantic_check.get("failure_codes"):
                    failure_codes.append("SEMANTIC_REVIEW_FAILED")
            elif candidate.title in locked_titles:
                failure_codes.append("DUPLICATE_TITLE")
                failure_reasons.append("标题与已锁定标题重复")

        if failure_codes:
            failed_slots.append(
                {
                    "candidate_index": index,
                    "previous_title": candidate.title,
                    "failure_codes": list(dict.fromkeys(failure_codes)),
                    "failure_reasons": list(dict.fromkeys(failure_reasons)),
                }
            )
        else:
            locked_candidate = candidate.model_dump(mode="json")
            locked_candidate["semantic_score"] = int(
                (semantic_check or {}).get("semantic_score", 0)
            )
            locked_by_index[index] = locked_candidate
            locked_titles.add(candidate.title)

    for index in range(1, target_count + 1):
        if index not in locked_by_index and index not in current_indexes:
            failed_slots.append(
                {
                    "candidate_index": index,
                    "previous_title": "",
                    "failure_codes": ["CANDIDATE_MISSING"],
                    "failure_reasons": ["模型没有返回该候选槽位"],
                }
            )

    failed_slots.sort(key=lambda item: int(item.get("candidate_index") or 0))
    locked = [locked_by_index[index] for index in sorted(locked_by_index)]
    identified_issues = []
    if len(locked) < target_count:
        identified_issues.append(
            SlotIssue(
                slot_type="主体词",
                issue_description=f"仍缺少 {target_count - len(locked)} 条双重审核合格标题",
                affected_candidates=[item["candidate_index"] for item in failed_slots],
                repair_strategy="按失败码只重新生成失败或缺失槽位",
            )
        )
    return {
        "locked_valid_candidates": locked,
        "failed_candidate_slots": failed_slots,
        "identified_issues": identified_issues,
        "review_candidates": list(choices.values()),
    }


def _rank_locked_candidates(candidates: list[dict]) -> list[dict]:
    """按语义评分降序排列；同分和历史无评分数据按候选编号稳定排序。"""
    return sorted(
        candidates,
        key=lambda item: (
            -int(item.get("semantic_score") or 0),
            int(item.get("candidate_index") or 0),
        ),
    )


def repair_slots_node(state: TitleGraphState) -> dict:
    """推进一个生成轮次；最后一轮降级为只要求一条合格标题。"""
    next_iteration = state.get("iteration", 0) + 1
    max_iterations = max(1, state.get("max_iterations", 4))
    fallback_mode = next_iteration == max_iterations - 1
    target_count = 1 if fallback_mode else state.get("current_target_count", 5)
    locked = list(state.get("locked_valid_candidates", []))
    failed_slots = list(state.get("failed_candidate_slots", []))

    if fallback_mode:
        if locked:
            selected = dict(_rank_locked_candidates(locked)[0])
            selected["candidate_index"] = 1
            locked = [selected]
            failed_slots = []
        else:
            previous = failed_slots[0] if failed_slots else {}
            failed_slots = [
                {
                    "candidate_index": 1,
                    "previous_title": previous.get("previous_title", ""),
                    "failure_codes": previous.get("failure_codes", ["NO_VALID_TITLE"]),
                    "failure_reasons": previous.get(
                        "failure_reasons",
                        ["前三轮没有生成合格标题"],
                    ),
                }
            ]

    return {
        "iteration": next_iteration,
        "repair_round": next_iteration,
        "fallback_mode": fallback_mode,
        "current_target_count": target_count,
        "locked_valid_candidates": locked,
        "failed_candidate_slots": failed_slots,
        "retry_feedback": {
            "round": next_iteration + 1,
            "max_rounds": max_iterations,
            "fallback_mode": fallback_mode,
            "instruction": (
                "目标降级为一条；从完整可用词池选择自然组合并严格满足全部硬规则"
                if fallback_mode
                else "只修复失败或缺失槽位，保留已锁定标题"
            ),
        },
    }


def decide_repair_or_finalize(state: TitleGraphState) -> str:
    """达到目标或总轮次上限时结束，否则准备下一轮。"""
    if state.get("error"):
        return "finalize"
    target_count = state.get("current_target_count", 5)
    if len(state.get("locked_valid_candidates", [])) >= target_count:
        return "finalize"
    if state.get("iteration", 0) >= max(1, state.get("max_iterations", 4)) - 1:
        return "finalize"
    return "repair"


def decide_continue_repair(state: TitleGraphState) -> str:
    """降级后已有一条合格标题可直接结束，否则进入下一次生成。"""
    if state.get("error"):
        return "finalize"
    if len(state.get("locked_valid_candidates", [])) >= state.get("current_target_count", 5):
        return "finalize"
    return "continue"


def finalize_node(
    state: TitleGraphState, *, artifact_store: ArtifactRepository | None = None
) -> dict:
    """最终评估结果并持久化。"""
    candidates = state.get("seen_titles") or state.get("candidates", [])
    ranked_locked = _rank_locked_candidates(
        [item for item in state.get("locked_valid_candidates", []) if isinstance(item, dict)]
    )
    approved = [item.get("title", "") for item in ranked_locked if item.get("title")]
    error = state.get("error")
    repair_round = state.get("repair_round", 0)
    session_id = state.get("session_id")

    # 使用 evaluate_title_result 生成最终结果
    result = evaluate_title_result(
        candidates=candidates,
        validated_candidates=approved,
        requested_count=5,
        execution_completed=error is None,
        execution_error=error,
        iterations=min(
            state.get("iteration", repair_round) + 1,
            max(1, state.get("max_iterations", 4)),
        ),
    )
    result.review_candidates = [
        TitleReviewCandidate.model_validate(item) for item in state.get("review_candidates", [])
    ]

    plan = state.get("normalized_keyword_plan") or {}
    blocked = set(plan.get("blocked_terms") or [])
    blocked.update(item["term_text"] for item in plan.get("blocked_keywords") or [])
    points = [
        item["term_text"] for item in plan.get("usable_keywords") or []
        if item.get("category") in {"selling_point", "selling_point_words"}
        and item["term_text"] not in blocked
    ]
    if not points:
        parsed = state.get("competitor_parse_result") or {}
        titles = (state.get("competitor_cleaning_result") or {}).get("clean_titles") or []
        points = [
            word for word in (parsed.get("keyword_groups") or {}).get("selling_point_words") or []
            if word not in blocked and any(word in title for title in titles)
        ]
    result.selling_points = list(dict.fromkeys(point.strip() for point in points if point.strip()))

    # 持久化结果到 Artifact Store
    if session_id:
        try:
            if artifact_store is None:
                artifact_store = ArtifactStore(Settings().resolved_output_dir)
            store = TitleResultStore(artifact_store)
            store.save_result(
                task_id=state.get("task_id") or session_id,
                result=result,
                version="v1",
            )
        except Exception as e:
            # 持久化失败不影响主流程
            print(f"Warning: Failed to save title result: {e}")

    return {
        "title_result": result,
    }


def initialize_title_node(state):
    """首次设置业务状态，人工重试沿失败位置继续并保留成功采集。"""
    product_name = state.get("product_name") or ""
    title_name = re.sub(r"[-‐‑‒–—﹣－_/／|｜·•]+", "", product_name).strip()
    title_input = {
        "product_name": title_name,
        "product_info": (state.get("product_info") or "").replace(product_name, title_name)
        if product_name
        else state.get("product_info", ""),
    }
    retry_count = state.get("title_retry_count", 0)
    if "last_retry_count" in state:
        if retry_count == state["last_retry_count"]:
            return title_input
        retry = {
            **title_input,
            "last_retry_count": retry_count,
            "error": None,
            "resume_until": state.get("failed_node") or "generate_titles",
            "iteration": 0,
            "repair_round": 0,
            "deadline_at": time.time() + 1800,
        }
        # 旧断点在解析时才报告图搜失败，首步采集实际没有可复用的结果。
        if retry["resume_until"] == "parse_image_search_result" and _image_search_failed(
            state["image_search_raw"]
        ):
            retry.update(resume_until="collect_image_search", completed_nodes=[])
        return retry
    initial_state = {
        "session_id": state["session_id"],
        "product_name": title_name,
        "image_urls": state.get("image_urls", []),
        "product_info": title_input["product_info"],
        "messages": [],
        "keyword_pool": None,
        "image_search_raw": {},
        "competitor_items": [],
        "competitor_cleaning_result": {},
        "keyword_parse_request": {},
        "keyword_parse_raw": "",
        "competitor_parse_result": {},
        "keyword_parse_stats": {},
        "standardized_result": None,
        "visual_audit_result": None,
        "filtered_standardized_result": None,
        "keyword_planning_rules": None,
        "keyword_plan": None,
        "normalized_keyword_plan": None,
        "title_template_rules": None,
        "platform_rules": None,
        "title_candidates": [],
        "validation_results": [],
        "review_candidates": [],
        "semantic_review_result": None,
        "identified_issues": [],
        "locked_valid_candidates": [],
        "failed_candidate_slots": [],
        "seen_titles": [],
        "keyword_usage_ledger": {},
        "retry_feedback": {},
        "current_target_count": 5,
        "fallback_mode": False,
        "repair_round": 0,
        "iteration": 0,
        "max_iterations": 4,
        "candidates": [],
        "error": None,
    }
    return {
        **initial_state,
        "last_retry_count": retry_count,
        "completed_nodes": [],
        "failed_node": None,
        "resume_until": None,
        "deadline_at": time.time() + 1800,
    }
