"""用真实 LangGraph 验证嵌入子图，模型和图片仓储使用隔离替身。"""

import sys
from types import ModuleType, SimpleNamespace

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import START, END, StateGraph
from langgraph.types import Command, interrupt
from typing_extensions import TypedDict

from auto_listing.domain.ai_workflows import ImageGroups
from auto_listing.services.image_agent_integration import ImageAgentIntegration
from auto_listing.storage.artifact_store import ArtifactStore


@pytest.mark.asyncio
async def test_nested_review_resumes_same_checkpoint_without_repeating_sibling(monkeypatch):
    counts = {"prepare": 0, "generate": 0, "sibling": 0}
    class ChildState(TypedDict, total=False):
        result: dict

    def build_graph(runtime):
        graph = StateGraph(ChildState)
        def generate(state):
            counts["generate"] += 1
            return {}
        def review(state):
            decision = interrupt({"task_id": "image-1", "pending_image_keys": ["main_1"]})
            assert decision == ({"items": [{"decision": "approve"}]}, [])
            return {"result": {"approved": True}}
        graph.add_node("generate", generate)
        graph.add_node("review", review)
        graph.add_edge(START, "generate")
        graph.add_edge("generate", "review")
        graph.add_edge("review", END)
        return graph

    module = ModuleType("image_agent.flow.main_graph")
    module.build_graph = build_graph
    monkeypatch.setitem(sys.modules, "image_agent.flow.main_graph", module)
    expected = ImageGroups(image_urls=["main.png"], image_urls_id=["1", "0", "0"], main_images=["main.png"], detail_images=[], sku_images=[])
    class Integration(ImageAgentIntegration):
        def prepare(self, state):
            counts["prepare"] += 1
            return {}
        def collect(self, state):
            assert state["result"]["approved"]
            return {"image_result": expected}

    saver = InMemorySaver()
    def compile_parent():
        integration = Integration(None, None, None, None)
        class ParentState(TypedDict, total=False):
            task_id: str
            session_id: str
            image_result: ImageGroups
            sibling: bool
        async def images(state):
            return {"image_result": await integration(state)}
        def sibling(state):
            counts["sibling"] += 1
            return {"sibling": True}
        graph = StateGraph(ParentState)
        graph.add_node("images", images)
        graph.add_node("sibling", sibling)
        graph.add_edge(START, "images")
        graph.add_edge(START, "sibling")
        graph.add_edge("images", END)
        graph.add_edge("sibling", END)
        return graph.compile(checkpointer=saver)

    config = {"configurable": {"thread_id": "session-1"}}
    parent = compile_parent()
    paused = await parent.ainvoke({"task_id": "TASK-1", "session_id": "session-1"}, config)
    pending = paused["__interrupt__"][0]
    assert pending.value["pending_image_keys"] == ["main_1"]
    # 重建全部图实例，恢复数据来自父图 checkpoint。
    parent = compile_parent()
    result = await parent.ainvoke(Command(resume={pending.id: ({"items": [{"decision": "approve"}]}, [])}), config)
    assert result["image_result"] == expected
    assert counts == {"prepare": 1, "generate": 1, "sibling": 1}


def test_collect_preserves_bytes_and_maps_sku_identity(tmp_path):
    content = b"original-image-bytes"
    store = SimpleNamespace(
        targets=lambda _: [{"image_key": "sku_1", "plan": {"sku_index": 2}}],
        image_info=lambda ids: {key: {"mime": "image/png"} for key in ids},
        read_image=lambda _: content,
    )
    integration = ImageAgentIntegration.__new__(ImageAgentIntegration)
    integration.runtime = SimpleNamespace(store=store)
    integration.artifacts = ArtifactStore(tmp_path)
    result = integration.collect({
        "task_id": "image-1", "listing_task_id": "TASK-1",
        "inputs": {"skus": [{"color_name": "黑色"}, {"color_name": "白色"}]},
        "result": {"images": [{"image_key": "sku_1", "image_type": "sku", "image_id": "img-1"}], "complete": False, "dropped": ["main_1"]},
    })["image_result"]
    from pathlib import Path
    assert Path(result.sku_image_bindings["白色"]).read_bytes() == content
    assert result.main_images == []
    assert not result.complete
    assert result.issues == ["放弃图位：main_1"]
