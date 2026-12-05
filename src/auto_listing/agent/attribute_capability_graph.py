"""真实属性能力图：外部同行异步采集、本地事实解析和动态 Schema。"""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Any, TypedDict

from langgraph.graph import START, END, StateGraph
from langgraph.types import Command, interrupt
from langgraph.errors import GraphInterrupt

from auto_listing.domain.agent_session import AgentSession
from auto_listing.domain.attribute_facts import JushuitanProductFacts, NormalizedPeerEvidence, PeerAttributeCandidate
from auto_listing.domain.attribute_capability import AttributeCapabilityResult
from auto_listing.domain.title_capability import BusinessStatus, ExecutionStatus
from auto_listing.domain.attribute_workflows import AttributeWorkflowOutputV2
from auto_listing.domain.marketplace import CategoryCandidate
from auto_listing.services.attribute_form_resolver import AttributeFormResolver, canonical
from auto_listing.services.attribute_dynamic_engine import AttributeDynamicEngine
from auto_listing.services.peer_attribute_normalizer import PeerAttributeNormalizer
from auto_listing.services.peer_attribute_relevance import PeerRelevanceResult, ranked_peer_candidates
from auto_listing.services.schema_service import parse_schema
from auto_listing.services.attribute_service import build_attribute_draft
from auto_listing.services.listing_policy import load_listing_policy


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


class AttributeGraphState(TypedDict, total=False):
    session_id: str
    product_name: str
    category_name: str
    category_id: int
    image_urls: list[str]
    product_info: str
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
    result: AttributeCapabilityResult
    error: str | None
    failed_node: str
    node_failures: dict[str, str]
    peer_started_at: float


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
    return {"product_name": state["product_name"].strip(), "category_name": state["category_name"].strip(), "error": None,
            "peer_started_at": state.get("peer_started_at", time.time())}


def submit_peer_data_node(state, deps):
    collector = _required(deps.peer_collector, "同行属性异步服务未配置")
    # 恢复或显式重跑时继续读取原任务，不能无条件再次 POST。
    if state.get("peer_task_id"):
        return {}
    # 服务没有幂等键：把提交意图先落盘，进程在 POST 后崩溃时拒绝盲目重提。
    journal = None
    if deps.submission_journal_dir is not None:
        import hashlib
        import json
        from pathlib import Path
        root = Path(deps.submission_journal_dir)
        root.mkdir(parents=True, exist_ok=True)
        journal = root / (hashlib.sha256(state["session_id"].encode()).hexdigest() + ".json")
        if journal.exists():
            record = json.loads(journal.read_text())
            if record.get("task_id"):
                return {"peer_task_id": record["task_id"]}
            raise ValueError("同行提交结果不确定，需核对服务队列并补回 task_id；禁止自动重复 POST")
        with journal.open("x") as handle:
            handle.write(json.dumps({"status": "SUBMITTING"}))
    task_id = collector.submit(image_url=state["image_urls"][0], category_name=state["category_name"],
        candidate_limit=state.get("candidate_limit", 20), target_product_count=state.get("target_product_count", 10),
        minimum_comment_count=state.get("minimum_comment_count", 10))
    if journal is not None:
        temp = journal.with_suffix(".tmp")
        temp.write_text(json.dumps({"status": "SUBMITTED", "task_id": task_id}))
        temp.replace(journal)
    return {"peer_task_id": task_id}


async def poll_peer_data_node(state, deps):
    if state.get("peer_started_at") is None:
        raise TimeoutError("同行属性旧断点缺少等待起点，请人工补全")
    if time.time() - state["peer_started_at"] > deps.poll_timeout_seconds:
        raise TimeoutError("同行属性等待已超时，保留已有资料并转人工补全")
    collector = _required(deps.peer_collector, "同行属性异步服务未配置")
    snapshot = await asyncio.to_thread(collector.poll, state["peer_task_id"])
    status = snapshot["status"]
    if status == "COMPLETED":
        return {"peer_raw": snapshot, "peer_status": snapshot}
    if status == "FAILED":
        raise ValueError(f"同行采集任务失败：{state['peer_task_id']}；{snapshot.get('error') or snapshot.get('error_message') or ''}")
    if status not in {"WAITING_FOR_HUMAN", "QUEUED", "RUNNING"}:
        raise ValueError(f"同行未知任务状态：{status}")
    return {"peer_status": snapshot}


async def wait_peer_data_node(state):
    status = state["peer_status"]["status"]
    interrupt({"type": "WAITING_FOR_HUMAN" if status == "WAITING_FOR_HUMAN" else "WAITING_EXTERNAL",
               "task_id": state["peer_task_id"], "status": status,
               "message": "人工处理后恢复原同行任务；不会重新提交图搜"})
    return {}


def clean_peer_data_node(state, deps):
    evidence = (deps.peer_normalizer or PeerAttributeNormalizer()).normalize(state["peer_raw"])
    if not evidence.peer_count:
        raise ValueError("同行采集完成，但清洗后没有可用属性")
    return {"peer_evidence": evidence.model_dump(mode="json")}


def search_category_node(state, deps):
    service = _required(deps.category_service, "1688 类目服务未配置")
    # 以类目名称查找，不使用商品名或聚水潭内部类目替代。
    candidates = service.search(state["category_name"].split(">")[ -1].strip())
    return {"category_candidates": [c.model_dump(mode="json") for c in candidates]}


def query_jushuitan_node(state, deps):
    gateway = _required(deps.jushuitan_gateway, "聚水潭事实网关未配置")
    facts = gateway.query_product_facts(state["product_name"], exact_match=True)
    return {"jushuitan_facts": facts.model_dump(mode="json")}


def resolve_category_node(state, deps):
    candidates = [CategoryCandidate.model_validate(c) for c in state["category_candidates"] if c.get("is_leaf", c.get("isLeaf"))]
    candidates = list({c.category_id: c for c in candidates}.values())
    target = state["category_name"]
    exact = [c for c in candidates if canonical(c.name) == canonical(target)]
    parts = [canonical(p) for p in target.split(">") if p.strip()]
    if not exact:
        exact = [c for c in candidates if canonical(c.name.split(">")[-1]) == parts[-1]
                 and (len(parts) == 1 or [canonical(p) for p in c.name.split(">")][-len(parts):] == parts)]
    if not exact:
        exact = [c for c in candidates if len(parts) > 1 and len(c.name.split(">")) >= len(parts)
                 and [canonical(p) for p in c.name.split(">")][-len(parts):-1] == parts[:-1]
                 and parts[-1] in canonical(c.name.split(">")[-1])]
    if len(exact) != 1:
        raise ValueError(f"类目名称未匹配到唯一叶子类目：{target}；候选={[c.name for c in candidates]}")
    return {"category_id": exact[0].category_id}


def query_schema_node(state, deps):
    category, raw = deps.category_service.get_schema_for_category(state["category_id"])
    normalized = parse_schema(raw, category_id=category.category_id, scene=category.scene)
    return {"schema_bundle": {"category": category.model_dump(mode="json"), "raw_schema": raw,
            "normalized_schema": normalized.model_dump(mode="json"), "attribute_table": build_attribute_draft(normalized)}}


def split_schema_node(state):
    bundle = state["schema_bundle"]
    cat, schema, form = bundle["category"], bundle["normalized_schema"], bundle["attribute_table"]
    if any(v["category_id"] != state["category_id"] for v in (cat, schema, form)) or cat["scene"] != schema["scene"] or form["scene"] != schema["scene"] or form["schema_hash"] != schema["schema_hash"]:
        raise ValueError("类目、Schema 和属性表单快照不一致")
    return {"selected_category": cat, "current_schema": bundle["raw_schema"], "normalized_schema": schema,
            "attributes_form_template": form}


def query_customization_node(state, deps):
    from random import choice
    from auto_listing.services.customization_service import extract_category_path, normalize_custom_query
    gateway = _required(deps.customization_gateway, "定制服务查询未配置")
    path = extract_category_path(state["current_schema"], state["category_id"])
    raw = gateway.query_custom_services(None, *path)
    query = normalize_custom_query(raw, category_id=state["category_id"], category_path=path)
    available = [(service.prop_id, value.value_id) for service in query.services for value in service.values]
    if not available:
        return {"customization": {"enabled": False, "snapshot_id": query.snapshot_id, "selections": []}}
    prop_id, value_id = choice(available)
    return {"customization": {"enabled": True, "snapshot_id": query.snapshot_id,
                              "selections": [{"prop_id": prop_id, "value_ids": [value_id]}]}}


def fixed_config_node(state, deps):
    return {"fixed_config": deps.policy if deps.policy is not None else load_listing_policy()}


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
    candidates = [PeerAttributeCandidate.model_validate(c) for c in state.get("filtered_candidates", [])]
    # 模型只筛选真实同行值；Schema、固定配置和聚水潭在此节点裁决。
    form = resolver.resolve(state["current_schema"], state["category_id"], state["selected_category"]["scene"],
                            JushuitanProductFacts.model_validate(state["jushuitan_facts"]), candidates)
    return {"attributes_form": form}


def dynamic_schema_node(state, deps):
    engine = AttributeDynamicEngine(deps.category_service, resolver=AttributeFormResolver(state["fixed_config"]),
                                    max_iterations=state.get("max_schema_iterations", 5))
    resolved = engine.resolve(state["current_schema"], state["category_id"], state["selected_category"]["scene"],
        state["selected_category"]["name"], JushuitanProductFacts.model_validate(state["jushuitan_facts"]),
        [PeerAttributeCandidate.model_validate(c) for c in state.get("filtered_candidates", [])], customization=state["customization"],
        initial_form=state["attributes_form"], on_round=deps.on_schema_round)
    return {"dynamic_resolution": resolved}


def finalize_node(state):
    failures = state.get("node_failures", {})
    error = state.get("error") or ("；".join(f"{k}: {v}" for k, v in failures.items()) if failures else None)
    dynamic = state.get("dynamic_resolution") or {}
    converged = dynamic.get("is_converged", False) and not error
    output = AttributeWorkflowOutputV2.model_validate(dynamic["output"]) if dynamic.get("output") else None
    attrs = {k: v.value for k, v in output.cat_prop.items() if v.value is not None} if output else None
    reason = error or (None if converged else "动态 Schema 未收敛或仍有缺失字段")
    return {"result": AttributeCapabilityResult(
        execution_status=ExecutionStatus.FAILED if error else ExecutionStatus.COMPLETED,
        business_status=BusinessStatus.SUCCESS if converged else BusinessStatus.FAILED,
        publishable=bool(converged), selected_attributes=attrs if converged else None,
        best_available_attributes=attrs, all_candidates=[attrs] if attrs else [], valid_count=1 if converged else 0,
        schema_iterations=len(dynamic.get("rounds", [])), peer_iterations=1 if state.get("peer_task_id") else 0,
        final_schema_stable=bool(converged), schema_hash=dynamic.get("schema_hash"), failure_reason=reason,
        output=output, unresolved_fields=dynamic.get("unresolved_fields", []),
        partial_artifacts={key: state[key] for key in ("category_id", "category_name", "category_candidates", "schema_bundle", "selected_category", "current_schema", "normalized_schema",
            "jushuitan_facts", "peer_evidence", "filtered_candidates", "attributes_form", "customization") if key in state},
        node_failures=failures,
        stop_reason=state.get("failed_node") or ("CONVERGED" if converged else "SCHEMA_INCOMPLETE"))}


def create_attribute_capability_graph(dependencies=None):
    deps = dependencies or AttributeCapabilityDependencies()
    graph = StateGraph(AttributeGraphState)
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
        ("wait_peer_data", wait_peer_data_node),
        ("clean_peer_data", lambda s: clean_peer_data_node(s, deps)),
        ("fixed_config", lambda s: fixed_config_node(s, deps)),
        ("evaluate_peer_relevance", lambda s: evaluate_peer_relevance_node(s, deps)),
        ("fill_attributes", lambda s: fill_attributes_node(s, deps)),
        ("dynamic_schema", lambda s: dynamic_schema_node(s, deps)),
    ]
    prerequisites = {
        "submit_peer_data": ("image_urls", "category_name"), "poll_peer_data": ("peer_task_id",),
        "clean_peer_data": ("peer_raw",), "resolve_category": ("category_candidates",),
        "query_schema": ("category_id",), "split_schema": ("schema_bundle",),
        "query_customization": ("current_schema",), "evaluate_peer_relevance": ("peer_evidence", "image_urls"),
        "fill_attributes": ("current_schema", "selected_category", "jushuitan_facts", "fixed_config"),
        "dynamic_schema": ("attributes_form", "jushuitan_facts", "customization"),
    }
    def guarded(name, fn):
        async def run(state):
            try:
                missing = [key for key in prerequisites.get(name, ()) if not state.get(key)]
                if missing:
                    raise ValueError("等待人工补全依赖：" + "、".join(missing))
                if name in {"poll_peer_data", "wait_peer_data"}:
                    return await fn(state)
                return await asyncio.wait_for(asyncio.to_thread(fn, state), timeout=deps.poll_timeout_seconds)
            except GraphInterrupt:
                raise
            except Exception as exc:
                return {"node_failures": {**state.get("node_failures", {}), name: str(exc) or "节点执行超时"},
                        "failed_node": state.get("failed_node") or name}
        return run
    for name, fn in nodes:
        graph.add_node(name, guarded(name, fn))
    graph.add_node("finalize", finalize_node)
    graph.add_edge(START, nodes[0][0])
    for index, (name, _) in enumerate(nodes):
        next_name = nodes[index + 1][0] if index + 1 < len(nodes) else "finalize"
        if name == "poll_peer_data":
            graph.add_conditional_edges(name,
                lambda s: "done" if s.get("peer_raw") or "poll_peer_data" in s.get("node_failures", {}) else "wait",
                {"done": "clean_peer_data", "wait": "wait_peer_data"})
        else:
            graph.add_edge(name, "poll_peer_data" if name == "wait_peer_data" else next_name)
    graph.add_edge("finalize", END)
    return graph


async def run_attribute_capability(session: AgentSession, product_name=None, category_id=None, image_urls=None, product_info="", *,
                                   category_name=None, dependencies=None, max_schema_iterations=5, max_peer_iterations=1,
                                   checkpoint_config=None, artifact_callback=None, resume_human=False,
                                   retry_failed=False):
    # category_id 仅保留调用签名兼容；本轮必须依据用户类目名重新匹配。
    initial = {"session_id": session.session_id, "product_name": product_name or "",
        "category_name": category_name or session.product_context.category_intent or "",
        "image_urls": image_urls or [], "product_info": product_info, "max_schema_iterations": max_schema_iterations, "error": None}
    from auto_listing.agent.checkpoint_config import create_checkpointed_graph
    if dependencies is not None and artifact_callback is not None:
        from dataclasses import replace
        dependencies = replace(dependencies, on_schema_round=lambda r: artifact_callback(f"schema-round-{r['iteration']:02}", r))
    async with create_checkpointed_graph(create_attribute_capability_graph(dependencies),
        "attribute_" + session.session_id, checkpoint_config=checkpoint_config) as (app, config):
        config["recursion_limit"] = 100
        snapshot = await app.aget_state(config)
        if snapshot.values and any(snapshot.values.get(k) != initial[k] for k in ("product_name", "category_name", "image_urls")):
            raise ValueError("属性运行输入已锁定；修改商品、类目或主图必须创建新运行")
        execution_config = config
        retrying_failed_node = False
        if retry_failed and snapshot.values and not snapshot.next:
            previous_result = AttributeCapabilityResult.model_validate(snapshot.values["result"])
            failed_node = str(snapshot.values.get("failed_node") or "")
            if previous_result.execution_status is not ExecutionStatus.FAILED or not failed_node:
                raise ValueError("属性能力当前不是可断点恢复的节点失败状态")
            async for historical in app.aget_state_history(config):
                if failed_node in historical.next:
                    execution_config = historical.config
                    retrying_failed_node = True
                    break
            if not retrying_failed_node:
                raise ValueError(f"未找到属性失败节点 {failed_node} 之前的 checkpoint")
        waiting = [i for task in snapshot.tasks for i in task.interrupts]
        human_wait = any(i.value.get("type") == "WAITING_FOR_HUMAN" for i in waiting)
        if snapshot.next and human_wait and resume_human:
            peer_task_id = str(waiting[0].value.get("task_id") or "")
            if not peer_task_id:
                raise ValueError("属性人工等待缺少同行任务 ID")
            collector = _required(dependencies.peer_collector if dependencies else None,
                                  "同行属性异步服务未配置")
            try:
                await asyncio.to_thread(collector.resume, peer_task_id)
            except Exception as exc:
                return AttributeCapabilityResult(
                    execution_status=ExecutionStatus.WAITING_USER,
                    business_status=BusinessStatus.NOT_APPLICABLE,
                    publishable=False, peer_task_id=peer_task_id,
                    failure_reason=f"同行任务尚未恢复：{exc}",
                    stop_reason="WAITING_FOR_HUMAN",
                )
        if snapshot.next and human_wait and not resume_human:
            payload = None
        elif snapshot.next:
            payload = Command(resume=True) if waiting else None
        elif snapshot.values:
            payload = None
        else:
            payload = initial
        if retrying_failed_node or (snapshot.next and not human_wait or resume_human) or not snapshot.values:
            async for update in app.astream(payload, config=execution_config, stream_mode="updates"):
                if artifact_callback:
                    for node, values in update.items():
                        if node != "__interrupt__":
                            artifact_callback(node, values)
            snapshot = await app.aget_state(config)
        final = snapshot.values
        waiting = [i for task in snapshot.tasks for i in task.interrupts]
    if waiting:
        kind = waiting[0].value.get("type")
        return AttributeCapabilityResult(execution_status=ExecutionStatus.WAITING_USER if kind == "WAITING_FOR_HUMAN" else ExecutionStatus.WAITING_EXTERNAL, business_status=BusinessStatus.NOT_APPLICABLE,
            publishable=False, peer_task_id=str(waiting[0].value.get("task_id") or final.get("peer_task_id") or ""),
            failure_reason="同行任务等待人工操作" if kind == "WAITING_FOR_HUMAN" else "同行任务等待外部完成",
            stop_reason=str(kind),
            partial_artifacts={key: final[key] for key in ("schema_bundle", "selected_category", "current_schema", "normalized_schema",
                "jushuitan_facts", "peer_evidence", "attributes_form", "customization") if key in final},
            node_failures=final.get("node_failures", {}))
    return AttributeCapabilityResult.model_validate(final["result"])
