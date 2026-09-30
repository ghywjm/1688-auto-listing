"""验证前端创建任务使用 Agent Session 真实链路。"""

from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_api_client_exposes_agent_session_lifecycle() -> None:
    """客户端必须覆盖 Session、素材、Commit、Run 和恢复读取接口。"""
    source = (PROJECT_ROOT / "frontend/src/api/client.js").read_text(encoding="utf-8")

    for method in (
        "createAgentSession",
        "getAgentSession",
        "uploadSessionAsset",
        "listSessionAssets",
        "deleteSessionAsset",
        "commitAgentSession",
        "startAgentRun",
        "getAgentRun",
        "getAgentEvents",
        "getPendingInteractions",
        "resolveAgentInteraction",
    ):
        assert method in source
    assert "formData.append('slot', slot)" in source
    assert "formData.append('file', raw" in source


def test_create_page_runs_agent_session_stages_in_order() -> None:
    """创建页按 Session、素材、Commit、Run 四阶段提交。"""
    source = (PROJECT_ROOT / "frontend/src/pages/NewTask.js").read_text(encoding="utf-8")

    calls = [
        "API.createAgentSession",
        "API.uploadSessionAsset",
        "API.commitAgentSession",
        "API.startAgentRun",
    ]
    assert all(call in source for call in calls)
    submit_source = source[source.index("async function submit()") :]
    assert [submit_source.index(call) for call in calls if call != "API.uploadSessionAsset"] == sorted(
        submit_source.index(call) for call in calls if call != "API.uploadSessionAsset"
    )
    assert "API.putTaskInputSnapshot" not in source
    assert "API.createTask" not in source
    assert "API.uploadInputs" not in source
    assert "workflowJson" not in source


def test_create_page_only_collects_real_session_inputs() -> None:
    """创建页不得继续暴露迁移前参数和人工报价意图。"""
    source = (PROJECT_ROOT / "frontend/src/pages/NewTask.js").read_text(encoding="utf-8")

    for field in (
        "productName",
        "productCode",
        "categoryIntent",
        "skuColors",
        "publishPolicy",
        "albumName",
    ):
        assert field in source
    assert "SKU 颜色" in source
    for obsolete in (
        "pricingIntent",
        "taskType",
        "maxResults",
        "topK",
        "candidateCount",
        "执行要求",
    ):
        assert obsolete not in source


def test_create_page_has_recoverable_stages_and_real_status_copy() -> None:
    """失败后必须按阶段恢复，页面状态不能使用静态占位数据。"""
    source = (PROJECT_ROOT / "frontend/src/pages/NewTask.js").read_text(encoding="utf-8")
    state_source = (PROJECT_ROOT / "frontend/src/features/new-task-state.js").read_text(encoding="utf-8")

    for stage in (
        "creating_session",
        "uploading_assets",
        "committing",
        "starting_run",
        "redirecting",
        "failed",
    ):
        assert stage in state_source
    assert "API.getAgentSession" in source
    assert "API.listSessionAssets" in source
    assert "remoteAssets" in source
    assert "uploadProgress" in source


def test_static_create_page_collects_and_submits_sku_colors() -> None:
    """生产路由使用的静态创建页也必须提交真实 SKU 颜色输入。"""
    source_path = PROJECT_ROOT / "frontend/sample.html"
    public_path = PROJECT_ROOT / "frontend/public/sample.html"
    source = source_path.read_text(encoding="utf-8")
    public_source = public_path.read_text(encoding="utf-8")

    assert public_source == source
    assert 'for="sku-colors">SKU 颜色 <span>03 / 04</span>' in source
    assert 'id="sku-colors"' in source
    assert "function normalizeSkuColors" in source
    assert "const skuColors = normalizeSkuColors" in source
    assert "!skuColors.length" in source
    assert "sku_colors: skuColors" in source
    assert 'id="completion-count">输入完整度 0 / 4' in source
    assert "'输入完整度 ' + readyCount + ' / 4'" in source


def test_static_create_page_starts_empty_and_restores_text_draft() -> None:
    """静态创建页不得预填商品数据，并应恢复 24 小时内的文字草稿。"""
    source = (PROJECT_ROOT / "frontend/public/sample.html").read_text(encoding="utf-8")

    assert '<input id="product-name" value=' not in source
    assert '<input id="category" value=' not in source
    assert '<input id="sku-colors" value=' not in source
    assert "LISTING_DRAFT_CACHE_KEY" in source
    assert "24 * 60 * 60 * 1000" in source
    assert "localStorage.getItem(LISTING_DRAFT_CACHE_KEY)" in source
    assert "localStorage.setItem(LISTING_DRAFT_CACHE_KEY" in source
    assert "restoreDraft()" in source
    assert "persistDraft()" in source
    assert "window.addEventListener('pagehide', persistDraft)" in source
