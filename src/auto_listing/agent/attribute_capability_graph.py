"""真实属性能力图：外部同行异步采集、本地事实解析和动态 Schema。"""

from __future__ import annotations

import asyncio
import time
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypedDict

from httpx import HTTPStatusError
from langgraph.graph import START, END, StateGraph

from auto_listing.domain.attribute_facts import (
    JushuitanProductFacts,
    NormalizedPeerEvidence,
    PeerAttributeCandidate,
)
from auto_listing.domain.attribute_capability import AttributeCapabilityResult
from auto_listing.domain.title_capability import BusinessStatus, ExecutionStatus
from auto_listing.domain.attribute_workflows import AttributeWorkflowOutputV2
from auto_listing.domain.marketplace import CategoryCandidate
from auto_listing.domain.operations import QuantityPricingRule, SpecificationPricingRule
from auto_listing.services.attribute_form_resolver import AttributeFormResolver, canonical
from auto_listing.services.attribute_dynamic_engine import AttributeDynamicEngine
from auto_listing.services.peer_attribute_normalizer import PeerAttributeNormalizer
from auto_listing.services.peer_attribute_relevance import (
    PeerRelevanceResult,
    ranked_peer_candidates,
)
from auto_listing.services.schema_service import parse_schema
from auto_listing.services.attribute_service import build_attribute_draft
from auto_listing.services.listing_policy import load_listing_policy
from auto_listing.services.operations_workbook_service import OperationsProfileResolver


@dataclass
class AttributeCapabilityDependencies:
    """客户端只由闭包装配，绝不写入可持久化 State。"""

    category_service: Any = None
    jushuitan_gateway: Any = None
    peer_collector: Any = None
    customization_gateway: Any = None
    peer_relevance_evaluator: Any = None
    peer_normalizer: Any = None
    policy: dict | None = None
    poll_interval_seconds: float = 2
    poll_timeout_seconds: float = 600
    submission_journal_dir: Any = None
    on_schema_round: Any = None
    operations_workbook: Path | None = None


class AttributeGraphInput(TypedDict, total=False):
    """属性子图接收父图的固定商品输入和人工重试轮次。"""

    session_id: str
    task_id: str | None
    product_name: str
    sku_colors: list[str]
    sku_codes: list[str]
    measured_image_verify: bool
    category_intent: str
    review_category: dict | None
    category_name: str
    image_urls: list[str]
    product_info: str
    attribute_retry_count: int


class AttributeGraphOutput(TypedDict):
    """属性子图只返回规范化业务成果。"""

    attribute_result: AttributeCapabilityResult


class AttributeGraphState(AttributeGraphInput, total=False):
    """子图命名空间内保存采集、Schema、表单及成功步骤。"""

    category_id: int
    candidate_limit: int
    target_product_count: int
    minimum_comment_count: int
    peer_task_id: str
    peer_status: dict
    peer_raw: dict
    peer_evidence: dict
    category_candidates: list[dict]
    selected_category: dict
    jushuitan_facts: dict
    matched_sku_colors: list[str]
    matched_sku_codes: list[str]
    current_schema: dict
    normalized_schema: dict
    schema_bundle: dict
    attributes_form_template: dict
    attributes_form: dict
    customization: dict
    fixed_config: dict
    attribute_candidates: dict
    filtered_candidates: list[dict]
    max_schema_iterations: int
    dynamic_resolution: dict
    error: str | None
    failed_node: str
    node_failures: dict[str, str]
    peer_started_at: float
    completed_nodes: list[str]
    last_retry_count: int
    attribute_result: AttributeCapabilityResult


def _required(value, message):
    if value is None:
        raise ValueError(message)
    return value


def prepare_input_node(state):
    for name in ("product_name", "category_name"):
        if not str(state.get(name) or "").strip():
            raise ValueError(f"属性输入缺少 {name}")
    if not state.get("image_urls"):
        raise ValueError("属性输入缺少与标题共用的主图")
    return {
        "product_name": state["product_name"].strip(),
        "category_name": state["category_name"].strip(),
        "error": None,
    }


def submit_peer_data_node(state, deps):
    collector = _required(deps.peer_collector, "同行属性异步服务未配置")
    retry = state.get("attribute_retry_count", 0)
    resubmit = False
    if state.get("peer_task_id"):
        if not retry:
            return {}
        if state.get("peer_status", {}).get("status") == "WAITING_FOR_HUMAN":
            return {}
        try:
            snapshot = collector.poll(state["peer_task_id"])
        except HTTPStatusError as exc:
            if exc.response.status_code != 404:
                raise
        else:
            if snapshot["status"] != "FAILED":
                return {"peer_status": snapshot}
        # 上游只允许恢复 waiting_for_human，失败或已不存在的任务需显式重试采集。
        resubmit = True
    # 服务没有幂等键：把提交意图先落盘，进程在 POST 后崩溃时拒绝盲目重提。
    journal = None
    if deps.submission_journal_dir is not None:
        import hashlib
        import json

        root = Path(deps.submission_journal_dir)
        root.mkdir(parents=True, exist_ok=True)
        submission_key = state["session_id"]
        if retry and state.get("review_category") and not state.get("peer_task_id"):
            submission_key += f":category:{state['category_id']}:retry:{retry}"
        elif resubmit:
            submission_key += f":retry:{retry}"
        journal = root / (hashlib.sha256(submission_key.encode()).hexdigest() + ".json")
        if journal.exists():
            record = json.loads(journal.read_text())
            if record.get("task_id"):
                return {
                    "peer_task_id": record["task_id"],
                    "peer_started_at": state.get("peer_started_at", record.get("peer_started_at"))
                    if retry and not resubmit
                    else record.get("peer_started_at", state.get("peer_started_at")),
                    "peer_status": {"status": "QUEUED"},
                }
            raise ValueError("同行提交结果不确定，需核对服务队列并补回 task_id；禁止自动重复 POST")
        with journal.open("x") as handle:
            handle.write(json.dumps({"status": "SUBMITTING"}))
    task_id = collector.submit(
        image_url=state["image_urls"][0],
        category_name=state["category_name"].replace("＞", ">").split(">")[-1].strip(),
        candidate_limit=state.get("candidate_limit", 20),
        target_product_count=state.get("target_product_count", 10),
        minimum_comment_count=state.get("minimum_comment_count", 0),
    )
    started_at = time.time()
    if journal is not None:
        temp = journal.with_suffix(".tmp")
        temp.write_text(
            json.dumps({"status": "SUBMITTED", "task_id": task_id, "peer_started_at": started_at})
        )
        temp.replace(journal)
    return {
        "peer_task_id": task_id,
        "peer_started_at": started_at,
        "peer_status": {"status": "QUEUED"},
    }


async def poll_peer_data_node(state, deps):
    """异步查询原同行任务，独立于标题推进；终态先于等待预算判断。"""
    collector = _required(deps.peer_collector, "同行属性异步服务未配置")
    if (
        state.get("attribute_retry_count", 0) > 0
        and state.get("peer_status", {}).get("status") == "WAITING_FOR_HUMAN"
    ):
        await asyncio.wait_for(
            asyncio.to_thread(collector.resume, state["peer_task_id"]),
            timeout=deps.poll_timeout_seconds,
        )
    while True:
        snapshot = await asyncio.wait_for(
            asyncio.to_thread(collector.poll, state["peer_task_id"]),
            timeout=deps.poll_timeout_seconds,
        )
        status = snapshot["status"]
        if status == "COMPLETED":
            return {"peer_raw": snapshot, "peer_status": snapshot}
        if status == "WAITING_FOR_HUMAN":
            return {
                "peer_status": snapshot,
                "node_failures": {
                    **state.get("node_failures", {}),
                    "poll_peer_data": "同行采集需要人工处理登录或验证码",
                },
                "failed_node": state.get("failed_node") or "poll_peer_data",
            }
        if status == "FAILED":
            result = snapshot.get("result") or {}
            errors = result.get("errors") or []
            details = []
            if any(error.get("error_code") == "verification_required" for error in errors):
                details.append("部分同行商品详情需要验证")
            summary = result.get("summary") or {}
            if summary:
                details.append(
                    f"候选 {summary.get('unique_candidate_count', 0)} 条，"
                    f"成功 {summary.get('success_count', 0)} 条，"
                    f"类目不匹配 {summary.get('category_mismatched_count', 0)} 条，"
                    f"接口错误 {summary.get('error_count', 0)} 条"
                )
            raise ValueError(
                f"同行采集任务失败：{state['peer_task_id']}；"
                f"{'；'.join(details) or snapshot.get('error') or snapshot.get('error_message') or ''}"
            )
        if status not in {"QUEUED", "RUNNING"}:
            raise ValueError(f"同行未知任务状态：{status}")
        if state.get("peer_started_at") is None:
            raise TimeoutError("同行属性旧断点缺少等待起点，请人工补全")
        remaining = deps.poll_timeout_seconds - (time.time() - state["peer_started_at"])
        if remaining <= 0:
            raise TimeoutError("同行属性等待已超时，保留已有资料并转人工补全")
        await asyncio.sleep(min(deps.poll_interval_seconds, remaining))


def clean_peer_data_node(state, deps):
    evidence = (deps.peer_normalizer or PeerAttributeNormalizer()).normalize(state["peer_raw"])
    if not evidence.peer_count:
        raise ValueError("同行采集完成，但清洗后没有可用属性")
    return {"peer_evidence": evidence.model_dump(mode="json")}


def search_category_node(state, deps):
    service = _required(deps.category_service, "1688 类目服务未配置")
    # 以类目名称查找，不使用商品名或聚水潭内部类目替代。
    candidates = service.search(state["category_name"].split(">")[-1].strip())
    return {"category_candidates": [c.model_dump(mode="json") for c in candidates]}


def query_jushuitan_node(state, deps):
    gateway = _required(deps.jushuitan_gateway, "聚水潭事实网关未配置")
    colors = state.get("sku_colors", [])
    codes = state.get("sku_codes", [])
    facts = gateway.query_product_facts(
        state["product_name"], exact_match=True, **({"sku_colors": colors} if colors else {}),
        **({"sku_codes": codes} if codes else {}),
    )
    return {"jushuitan_facts": facts.model_dump(mode="json"), "matched_sku_colors": colors,
            "matched_sku_codes": codes}


def resolve_category_node(state, deps):
    candidates = [
        CategoryCandidate.model_validate(c)
        for c in state["category_candidates"]
        if c.get("is_leaf", c.get("isLeaf"))
    ]
    candidates = list({c.category_id: c for c in candidates}.values())
    target = state["category_name"]
    exact = [c for c in candidates if canonical(c.name) == canonical(target)]
    parts = [canonical(p) for p in target.split(">") if p.strip()]
    if not exact:
        exact = [
            c
            for c in candidates
            if canonical(c.name.split(">")[-1]) == parts[-1]
            and (
                len(parts) == 1 or [canonical(p) for p in c.name.split(">")][-len(parts) :] == parts
            )
        ]
    if not exact:
        exact = [
            c
            for c in candidates
            if len(parts) > 1
            and len(c.name.split(">")) >= len(parts)
            and [canonical(p) for p in c.name.split(">")][-len(parts) : -1] == parts[:-1]
            and parts[-1] in canonical(c.name.split(">")[-1])
        ]
    if len(exact) != 1:
        raise ValueError(
            f"类目名称未匹配到唯一叶子类目：{target}；候选={[c.name for c in candidates]}"
        )
    return {"category_id": exact[0].category_id}


def query_schema_node(state, deps):
    choice = state.get("review_category")
    if choice and choice.get("scene"):
        from auto_listing.domain.marketplace import CategorySelection

        category = CategorySelection(
            category_id=choice["category_id"], name=choice["category_name"], scene=choice["scene"]
        )
        raw = deps.category_service.get_leaf_schema(category)
    else:
        category, raw = deps.category_service.get_schema_for_category(state["category_id"])
    normalized = parse_schema(raw, category_id=category.category_id, scene=category.scene)
    return {
        "schema_bundle": {
            "category": category.model_dump(mode="json"),
            "raw_schema": raw,
            "normalized_schema": normalized.model_dump(mode="json"),
            "attribute_table": build_attribute_draft(normalized),
        }
    }


def split_schema_node(state):
    bundle = state["schema_bundle"]
    cat, schema, form = bundle["category"], bundle["normalized_schema"], bundle["attribute_table"]
    if (
        any(v["category_id"] != state["category_id"] for v in (cat, schema, form))
        or cat["scene"] != schema["scene"]
        or form["scene"] != schema["scene"]
        or form["schema_hash"] != schema["schema_hash"]
    ):
        raise ValueError("类目、Schema 和属性表单快照不一致")
    return {
        "selected_category": cat,
        "current_schema": bundle["raw_schema"],
        "normalized_schema": schema,
        "attributes_form_template": form,
    }


def query_customization_node(state, deps):
    from auto_listing.services.customization_service import (
        choose_customization,
        extract_category_path,
        normalize_custom_query,
    )

    gateway = _required(deps.customization_gateway, "定制服务查询未配置")
    path = extract_category_path(state["current_schema"], state["category_id"])
    raw = gateway.query_custom_services(None, *path)
    query = normalize_custom_query(raw, category_id=state["category_id"], category_path=path)
    return {"customization": choose_customization(query, gateway).model_dump(mode="json")}


def fixed_config_node(state, deps):
    """只有输入同时提供称重照和尺量照时才自动开启实测图验真。"""
    policy = deepcopy(deps.policy) if deps.policy is not None else load_listing_policy()
    policy["component_values"]["officialLogistics"]["measuredImageVerify"] = state.get(
        "measured_image_verify", False
    )
    return {"fixed_config": policy}


def evaluate_peer_relevance_node(state, deps):
    evaluator = _required(deps.peer_relevance_evaluator, "同行属性多模态筛选器未配置")
    evidence = NormalizedPeerEvidence.model_validate(state["peer_evidence"])
    result = PeerRelevanceResult.model_validate(
        evaluator.evaluate(state["image_urls"][0], evidence)
    )
    # 外部评估器也必须满足同一出处契约，不能绕过模型服务的校验。
    from auto_listing.services.peer_attribute_relevance import PeerAttributeRelevanceEvaluator

    PeerAttributeRelevanceEvaluator.validate_result(result, evidence)
    return {
        "attribute_candidates": result.model_dump(mode="json"),
        "filtered_candidates": [
            candidate.model_dump(mode="json")
            for candidate in ranked_peer_candidates(evidence, result)
        ],
    }


def fill_attributes_node(state, deps):
    resolver = AttributeFormResolver(state["fixed_config"])
    candidates = [
        PeerAttributeCandidate.model_validate(c) for c in state.get("filtered_candidates", [])
    ]
    # 模型只筛选真实同行值；Schema、固定配置和聚水潭在此节点裁决。
    form = resolver.resolve(
        state["current_schema"],
        state["category_id"],
        state["selected_category"]["scene"],
        JushuitanProductFacts.model_validate(state["jushuitan_facts"]),
        candidates,
    )
    return {"attributes_form": form}


def dynamic_schema_node(state, deps):
    facts = JushuitanProductFacts.model_validate(state["jushuitan_facts"])
    manual_rule = None
    if deps.operations_workbook:
        manual_rule = OperationsProfileResolver().resolve_pricing(
            deps.operations_workbook,
            category_id=state["category_id"],
            style_code=facts.product_code or facts.product_name,
            sku_codes=set(state.get("sku_codes", [])),
        )
    engine = AttributeDynamicEngine(
        deps.category_service,
        resolver=AttributeFormResolver(
            state["fixed_config"],
            manual_quantity_pricing=isinstance(manual_rule, QuantityPricingRule),
            manual_sku_prices=manual_rule.sku_prices
            if isinstance(manual_rule, SpecificationPricingRule) else None,
        ),
        max_iterations=state.get("max_schema_iterations", 5),
    )
    resolved = engine.resolve(
        state["current_schema"],
        state["category_id"],
        state["selected_category"]["scene"],
        state["selected_category"]["name"],
        facts,
        [PeerAttributeCandidate.model_validate(c) for c in state.get("filtered_candidates", [])],
        customization=state["customization"],
        initial_form=state["attributes_form"],
        on_round=deps.on_schema_round,
    )
    if state.get("sku_codes") and resolved.get("output"):
        resolved["output"]["selected_sku_codes"] = state["sku_codes"]
    return {"dynamic_resolution": resolved}


def finalize_node(state):
    failures = state.get("node_failures", {})
    error = state.get("error") or (
        "；".join(f"{k}: {v}" for k, v in failures.items()) if failures else None
    )
    dynamic = state.get("dynamic_resolution") or {}
    converged = dynamic.get("is_converged", False) and not error
    output = (
        AttributeWorkflowOutputV2.model_validate(dynamic["output"])
        if dynamic.get("output")
        else None
    )
    attrs = (
        {k: v.value for k, v in output.cat_prop.items() if v.value is not None} if output else None
    )
    reason = error or (None if converged else "动态 Schema 未收敛或仍有缺失字段")
    result = AttributeCapabilityResult(
        execution_status=ExecutionStatus.FAILED if error else ExecutionStatus.COMPLETED,
        business_status=BusinessStatus.SUCCESS if converged else BusinessStatus.FAILED,
        publishable=bool(converged),
        selected_attributes=attrs if converged else None,
        best_available_attributes=attrs,
        all_candidates=[attrs] if attrs else [],
        valid_count=1 if converged else 0,
        schema_iterations=len(dynamic.get("rounds", [])),
        peer_iterations=1 if state.get("peer_task_id") else 0,
        final_schema_stable=bool(converged),
        schema_hash=dynamic.get("schema_hash"),
        failure_reason=reason,
        output=output,
        unresolved_fields=dynamic.get("unresolved_fields", []),
        partial_artifacts={
            key: state[key]
            for key in (
                "category_id",
                "category_name",
                "category_candidates",
                "schema_bundle",
                "selected_category",
                "current_schema",
                "normalized_schema",
                "jushuitan_facts",
                "matched_sku_codes",
                "peer_evidence",
                "filtered_candidates",
                "attributes_form",
                "customization",
            )
            if state.get(key) is not None
        },
        node_failures=failures,
        stop_reason=state.get("failed_node") or ("CONVERGED" if converged else "SCHEMA_INCOMPLETE"),
        peer_task_id=state.get("peer_task_id"),
    )
    if dynamic:
        # 审核使用与属性值同一轮的联动表单，保留 schema_bundle 作为初始快照。
        form = dynamic["attributes_form"]
        result.partial_artifacts.update(
            current_schema=dynamic["raw_schema"],
            normalized_schema=parse_schema(
                dynamic["raw_schema"], category_id=form["category_id"], scene=form["scene"]
            ).model_dump(mode="json"),
            attributes_form=form,
        )
    return {"attribute_result": result}


def create_attribute_capability_graph(dependencies=None):
    deps = dependencies or AttributeCapabilityDependencies()
    graph = StateGraph(
        AttributeGraphState, input_schema=AttributeGraphInput, output_schema=AttributeGraphOutput
    )
    nodes = [
        ("prepare_input", lambda s: prepare_input_node(s)),
        ("search_category", lambda s: search_category_node(s, deps)),
        ("query_jushuitan", lambda s: query_jushuitan_node(s, deps)),
        ("resolve_category", lambda s: resolve_category_node(s, deps)),
        ("query_schema", lambda s: query_schema_node(s, deps)),
        ("split_schema", lambda s: split_schema_node(s)),
        ("query_customization", lambda s: query_customization_node(s, deps)),
        ("submit_peer_data", lambda s: submit_peer_data_node(s, deps)),
        ("poll_peer_data", lambda s: poll_peer_data_node(s, deps)),
        ("clean_peer_data", lambda s: clean_peer_data_node(s, deps)),
        ("fixed_config", lambda s: fixed_config_node(s, deps)),
        ("evaluate_peer_relevance", lambda s: evaluate_peer_relevance_node(s, deps)),
        ("fill_attributes", lambda s: fill_attributes_node(s, deps)),
        ("dynamic_schema", lambda s: dynamic_schema_node(s, deps)),
    ]
    prerequisites = {
        "submit_peer_data": ("image_urls", "category_name"),
        "poll_peer_data": ("peer_task_id",),
        "clean_peer_data": ("peer_raw",),
        "resolve_category": ("category_candidates",),
        "query_schema": ("category_id",),
        "split_schema": ("schema_bundle",),
        "query_customization": ("current_schema",),
        "evaluate_peer_relevance": ("peer_evidence", "image_urls"),
        "fill_attributes": (
            "current_schema",
            "selected_category",
            "jushuitan_facts",
            "fixed_config",
        ),
        "dynamic_schema": ("attributes_form", "jushuitan_facts", "customization"),
    }

    def guarded(name, fn):
        async def run(state):
            """跳过成功步骤，只执行当前仍缺失或失败的属性步骤。"""
            if name in state.get("completed_nodes", []):
                return {}
            try:
                missing = [key for key in prerequisites.get(name, ()) if not state.get(key)]
                if missing:
                    raise ValueError("等待人工补全依赖：" + "、".join(missing))
                if name == "poll_peer_data":
                    result = await fn(state)
                else:
                    result = await asyncio.wait_for(
                        asyncio.to_thread(fn, state), timeout=deps.poll_timeout_seconds
                    )
                if (
                    name == "poll_peer_data"
                    and not result.get("peer_raw")
                    or name == "dynamic_schema"
                    and not result["dynamic_resolution"].get("is_converged")
                ):
                    return result
                return {**result, "completed_nodes": [*state.get("completed_nodes", []), name]}
            except Exception as exc:
                return {
                    "node_failures": {
                        **state.get("node_failures", {}),
                        name: str(exc) or "节点执行超时",
                    },
                    "failed_node": state.get("failed_node") or name,
                }

        return run

    for name, fn in nodes:
        graph.add_node(name, guarded(name, fn), metadata={"listing_scope": "attributes"})
    graph.add_node("finalize", finalize_node, metadata={"listing_scope": "attributes"})

    def initialize(state):
        """首次保存类目输入，人工重试保留成功资料并重置本轮错误。"""
        retry = state.get("attribute_retry_count", 0)
        if "last_retry_count" not in state:
            return {
                "category_name": state.get("category_intent") or state.get("category_name", ""),
                "last_retry_count": retry,
                "completed_nodes": [],
                "node_failures": {},
            }
        if retry != state["last_retry_count"]:
            completed = list(state.get("completed_nodes", []))
            category = state.get("review_category")
            reset = {}
            if category and category["category_id"] != state.get("category_id"):
                # 持久化子图按字段合并。切类目必须同时丢弃旧结果及节点完成标记。
                completed = [n for n in completed if n in {"prepare_input", "query_jushuitan", "fixed_config"}]
                completed.extend(["search_category", "resolve_category"])
                reset = {
                    "category_id": category["category_id"],
                    "category_name": category["category_name"],
                    "category_candidates": [], "selected_category": None,
                    "schema_bundle": None, "current_schema": None, "normalized_schema": None,
                    "attributes_form_template": None, "attributes_form": None,
                    "customization": None, "dynamic_resolution": None,
                    "peer_task_id": None, "peer_status": {}, "peer_raw": None,
                    "peer_evidence": None, "attribute_candidates": None, "filtered_candidates": [],
                }
            if (state.get("matched_sku_colors", []) != state.get("sku_colors", [])
                    or state.get("matched_sku_codes", []) != state.get("sku_codes", [])):
                completed = [
                    n for n in completed
                    if n not in {"query_jushuitan", "fill_attributes", "dynamic_schema"}
                ]
                reset.update(jushuitan_facts=None, attributes_form=None, dynamic_resolution=None)
            if set(state.get("node_failures", {})) & {
                "submit_peer_data",
                "poll_peer_data",
                "clean_peer_data",
                "evaluate_peer_relevance",
            }:
                # 新同行证据影响填写结果；Schema、库存等独立成果继续复用。
                completed = [
                    name
                    for name in completed
                    if name not in {"submit_peer_data", "fill_attributes", "dynamic_schema"}
                ]
            return {
                **reset,
                "last_retry_count": retry,
                "node_failures": {},
                "failed_node": "",
                "error": None,
                "peer_started_at": time.time(),
                "completed_nodes": completed,
            }
        return {}

    graph.add_node("initialize", initialize, metadata={"listing_scope": "attributes"})
    graph.add_edge(START, "initialize")
    graph.add_edge("initialize", nodes[0][0])
    for index, (name, _) in enumerate(nodes):
        next_name = nodes[index + 1][0] if index + 1 < len(nodes) else "finalize"
        graph.add_edge(name, next_name)
    graph.add_edge("finalize", END)
    return graph
