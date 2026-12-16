"""验证跨机器图搜和标题产物沿用会话所属店铺与应用运行目录。"""

from io import BytesIO
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from auto_listing.agent import title_capability_graph as title_graph
from auto_listing.agent.checkpoint_config import CheckpointConfig
from auto_listing.agent.listing_agent_graph import run_listing_agent
from auto_listing.config import Settings
from auto_listing.domain.agent_session import AgentSession
from auto_listing.domain.listing_shop import ListingShop
from auto_listing.services.title_result_store import TitleResultStore
from auto_listing.storage.artifact_store import ArtifactStore
from auto_listing.storage.session_asset_store import SessionAssetStore
from auto_listing.storage.sqlite_agent_session_repository import SQLiteAgentSessionRepository
from auto_listing.web.agent_routes import router


@pytest.mark.asyncio
@pytest.mark.parametrize("shop_id", ["jumiao", "second-shop"])
async def test_title_graph_reuses_shop_asset_url_and_runtime_artifacts(
    tmp_path, monkeypatch, shop_id
):
    """真实父子图使用本地模拟图搜，校验取图、重试和运行目录未被默认配置覆盖。"""
    settings = Settings(
        _env_file=None,
        project_root=tmp_path,
        database_url="postgresql://localhost/isolated-not-connected",
    )
    defaults = Settings(
        _env_file=None,
        project_root=tmp_path,
        database_url="",
        public_base_url="https://listing.example.test/",
    )
    monkeypatch.setattr(title_graph, "Settings", lambda: defaults)
    adapter = MagicMock()
    collect = adapter.return_value.__enter__.return_value.collect_raw
    collect.return_value = {"success": False, "failure_reason": "模拟图搜暂停"}
    monkeypatch.setattr(title_graph, "ImageSearchCollectorHttpAdapter", adapter)
    session = AgentSession(session_id="SHOP-SOURCE", shop_id=shop_id, active_task_id="SHOP-TASK")
    assets = SessionAssetStore(settings.resolved_session_asset_dir)
    raw = BytesIO()
    Image.new("RGB", (2, 2), "red").save(raw, format="PNG")
    main = assets.add(session.session_id, slot="main", filename="main.png", content=raw.getvalue())
    artifacts = ArtifactStore(settings.resolved_output_dir)
    args = dict(
        checkpoint_config=CheckpointConfig(tmp_path / "checkpoints.sqlite3"),
        asset_store=assets,
        attribute_executor=lambda _: {
            "execution_status": "COMPLETED",
            "business_status": "SUCCESS",
            "publishable": True,
        },
        review_service=SimpleNamespace(artifacts=artifacts),
    )
    await run_listing_agent(session, "", **args)
    await run_listing_agent(session, "", resume_capability="title", **args)

    source_url = f"https://listing.example.test/api/v2/agent/sessions/SHOP-SOURCE/assets/{main.asset_id}/content"
    scoped_url = source_url if shop_id == "jumiao" else source_url + "?shop_id=second-shop"
    assert [call.kwargs["image_url"] for call in collect.call_args_list] == [scoped_url, scoped_url]
    app = FastAPI()
    app.include_router(router)
    app.state.listing_shop_service = SimpleNamespace(
        get_shop=lambda identifier: ListingShop(shop_id=identifier, shop_name=identifier)
    )
    app.state.session_asset_store = assets
    app.state.agent_session_repository = SQLiteAgentSessionRepository(tmp_path / "sessions.sqlite3")
    app.state.agent_session_repository.save(session)
    client = TestClient(app)
    assert client.get(scoped_url).content == raw.getvalue()
    if shop_id != "jumiao":
        assert client.get(source_url).status_code == 404
    result = TitleResultStore(artifacts).load_result("SHOP-TASK")
    assert result is not None and "模拟图搜暂停" in result.failure_reason
    assert not (defaults.resolved_output_dir / "SHOP-TASK").exists()


def test_external_image_urls_are_not_rewritten_with_shop_id(monkeypatch):
    """已有远程图像链接保持原样，避免更改已有查询参数。"""
    url = "https://cdn.example.test/main.png?image=123"
    adapter = MagicMock()
    collect = adapter.return_value.__enter__.return_value.collect_raw
    collect.return_value = {"success": True}
    monkeypatch.setattr(title_graph, "ImageSearchCollectorHttpAdapter", adapter)
    monkeypatch.setattr(
        title_graph,
        "Settings",
        lambda: Settings(_env_file=None, public_base_url="https://listing.example.test/"),
    )
    result = title_graph.collect_image_search_node({"shop_id": "second-shop", "image_urls": [url]})
    assert result["error"] is None
    collect.assert_called_once_with(image_url=url, local_image_path=None)
