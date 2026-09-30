"""验证创建页使用 Agent Session 真实链路。"""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
PAGE = (ROOT / "frontend/public/sample.html").read_text(encoding="utf-8")
API = (ROOT / "frontend/public/sample-api.js").read_text(encoding="utf-8")


def test_api_bridge_exposes_session_asset_commit_and_run_lifecycle() -> None:
    """客户端必须覆盖 Session、素材、Commit、Run 和恢复读取。"""
    for method in (
        "createSession",
        "uploadAsset",
        "commitSession",
        "startRun",
        "getSession",
        "getRun",
        "getEvents",
        "getInteractions",
        "resolveInteraction",
    ):
        assert method + ": function" in API
    assert "form.append('slot', slot)" in API
    assert "form.append('file', file" in API


def test_create_page_submits_four_stages_in_order() -> None:
    """创建页按 Session、素材、Commit、Run 四阶段提交。"""
    calls = (
        "SampleAPI.createSession",
        "SampleAPI.uploadAsset",
        "SampleAPI.commitSession",
        "SampleAPI.startRun",
    )
    body = PAGE[PAGE.index("async function createTask()") :]

    assert all(call in body for call in calls)
    assert [body.index(call) for call in calls] == sorted(body.index(call) for call in calls)
    for obsolete in ("/api/jobs/", "submit-from-directory", "workflowJson"):
        assert obsolete not in body


def test_create_page_collects_required_context_and_separate_assets() -> None:
    """创建页只收集商品事实，并按槽位分别上传图片和视频。"""
    for field in ("product-name", "category", "sku-colors", "publish-policy", "album-name"):
        assert f'id="{field}"' in PAGE
    for slot in ("main", "sku", "detail_image", "moban", "main_video", "intro_video"):
        assert f'data-slot="{slot}"' in PAGE
    assert "function normalizeSkuColors" in PAGE
    assert "sku_colors: skuColors" in PAGE
    assert "执行要求" not in PAGE


def test_create_page_starts_empty_and_restores_short_lived_text_draft() -> None:
    """文字输入不预填，并可恢复 24 小时内未提交草稿。"""
    for field in ("product-name", "category", "sku-colors"):
        assert f'<input id="{field}" value=' not in PAGE
    assert "LISTING_DRAFT_CACHE_KEY" in PAGE
    assert "24 * 60 * 60 * 1000" in PAGE
    assert "localStorage.getItem(LISTING_DRAFT_CACHE_KEY)" in PAGE
    assert "localStorage.setItem(LISTING_DRAFT_CACHE_KEY" in PAGE
    assert "window.addEventListener('pagehide', persistDraft)" in PAGE
