"""旧供应商与同进程接入保持删除；独立生图 API 不改变主图发布门禁。"""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from auto_listing.agent.checkpoint_config import CheckpointConfig
from auto_listing.agent.listing_agent_graph import create_listing_agent_graph, run_listing_agent
from auto_listing.config import Settings
from auto_listing.domain.agent_session import (
    AgentSession,
    ListingAction,
    ListingGoal,
    PublishPolicy,
)
from auto_listing.domain.attribute_capability import AttributeCapabilityResult
from auto_listing.domain.draft import DraftImages
from auto_listing.domain.title_capability import TitleCapabilityResult
from auto_listing.storage.sqlite_task_repository import SQLiteTaskRepository
from auto_listing.web.server import create_app


def test_no_automatic_image_node_or_provider_configuration(tmp_path):
    """主图无嵌入生图节点，配置不恢复供应商或源码导入字段。"""
    graph = create_listing_agent_graph()
    assert {"execute_title", "execute_attributes"} <= graph.nodes.keys()
    assert "execute_images" not in graph.nodes
    fields = Settings.model_fields
    assert not any(name.startswith(("coze_", "image_agent_")) for name in fields)
    root = Path(__file__).resolve().parents[2] / "src/auto_listing"
    for relative in (
        "adapters/coze_client.py",
        "orchestration/ai_workflow.py",
        "orchestration/directory_ai_workflow.py",
        "orchestration/image_optimization_workflow.py",
        "services/image_agent_integration.py",
        "web/image_agent_routes.py",
    ):
        assert not (root / relative).exists()


def test_image_generation_routes_are_absent(tmp_path):
    """退役的生图、优化和错误子图接口保持删除，使用新 API 版本入口。"""
    tasks = SQLiteTaskRepository(tmp_path / "tasks.db")
    tasks.create("task")
    app = create_app(task_repository=tasks)
    paths = {route.path for route in app.routes if hasattr(route, "path")}
    assert not any(
        "image-agent" in path
        or "/capabilities/{capability}/refresh" in path
        or "/capabilities/{capability}/retry" in path
        for path in paths
    )
    client = TestClient(app)
    assert client.get("/api/v2/tasks/task/image-generations").json() == []
    for path in (
        "/api/v2/tasks/task/images/optimize",
        "/api/v2/tasks/task/images/approve",
        "/api/v2/tasks/task/images/upload-reference",
        "/api/v2/tasks/task/image-agent/review",
    ):
        assert client.post(path, json={}).status_code == 404


def test_product_images_have_no_provider_transport_fields():
    """发布图片只保存素材分类和明确绑定，不保存生成服务返回标签。"""
    assert "image_urls" not in DraftImages.model_fields
    assert "image_urls_id" not in DraftImages.model_fields


@pytest.mark.asyncio
async def test_title_and_attributes_finish_without_image_generation(tmp_path):
    """两个自动分支完成后停在商品表单，禁止顺带准备或发布。"""
    calls = {"title": 0, "attributes": 0}

    def title(_state):
        """隔离标题模型，返回可用的规范结果。"""
        calls["title"] += 1
        return TitleCapabilityResult(
            execution_status="COMPLETED",
            business_status="SUCCESS",
            publishable=True,
            selected_title="已生成商品标题",
            all_candidates=["已生成商品标题"],
            valid_count=1,
        )

    def attributes(_state):
        """隔离外部属性服务，返回可用的规范结果。"""
        calls["attributes"] += 1
        return AttributeCapabilityResult(
            execution_status="COMPLETED",
            business_status="SUCCESS",
            publishable=True,
            selected_attributes={},
            final_schema_stable=True,
        )

    captures = []

    def review(state, force=False):
        """记录汇合后的人工确认要求。"""
        captures.append((state, force))
        return force

    session = AgentSession(
        session_id="no-image-generation",
        active_task_id="task",
        goal=ListingGoal(action=ListingAction.CREATE_LISTING, publish_policy=PublishPolicy.AUTO),
    )
    result = await run_listing_agent(
        session,
        "执行",
        checkpoint_config=CheckpointConfig(tmp_path / "checkpoint.db"),
        title_executor=title,
        attribute_executor=attributes,
        review_handler=review,
    )
    assert calls == {"title": 1, "attributes": 1}
    assert result["session_status"] == "REVIEW_REQUIRED"
    assert result["publish_decision"] == "REVIEW"
    assert any(force for _, force in captures)
