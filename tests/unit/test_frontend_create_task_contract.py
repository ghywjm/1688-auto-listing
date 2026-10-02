"""验证创建页使用 Agent Session 真实链路。"""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
PAGE = (ROOT / "frontend/public/sample.html").read_text(encoding="utf-8")
API = (ROOT / "frontend/public/sample-api.js").read_text(encoding="utf-8")


def test_api_bridge_exposes_session_assistant_and_draft_lifecycle() -> None:
    """客户端必须覆盖 Session、素材、Commit、Run 和恢复读取。"""
    for method in (
        "createSession",
        "patchSessionDraft",
        "uploadAsset",
        "getAssets",
        "getMessages",
        "getAssistantActions",
        "sendAssistantTurn",
        "confirmAssistantAction",
        "cancelAssistantAction",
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


def test_create_page_reuses_draft_session_commit_and_run_controller() -> None:
    """原按钮和对话动作必须复用同一草稿 Session 与创建控制器。"""
    body = PAGE[PAGE.index("async function createTask(") :]

    assert "ensureDraftSession()" in body
    assert "syncDraftSession()" in body
    assert "SampleAPI.commitSession" in body
    assert "SampleAPI.startRun" in body
    assert "SampleAPI.createSession" not in body[: body.index("taskForm.addEventListener")]
    assert "async function executeConfirmedAction" in PAGE
    assert "return createTask(action)" in PAGE
    for obsolete in ("/api/jobs/", "submit-from-directory", "workflowJson"):
        assert obsolete not in body


def test_create_page_collects_required_context_and_separate_assets() -> None:
    """创建页只收集商品事实，并按槽位分别上传图片和视频。"""
    for field in ("product-name", "category", "sku-colors", "publish-policy", "album-name"):
        assert f'id="{field}"' in PAGE
    for slot in ("main", "sku", "detail_image", "moban", "main_video", "intro_video"):
        assert f'data-slot="{slot}"' in PAGE
    assert "function normalizeSkuColors" in PAGE
    assert "sku_colors: normalizeSkuColors(skuColorsInput.value)" in PAGE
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


def test_assistant_uses_existing_panel_without_static_sample_messages() -> None:
    """现有助手容器保持不变，静态演示回复替换为真实 Session API。"""
    assert 'class="side-panel assistant-panel"' in PAGE
    assert 'id="assistant-messages"' in PAGE
    assert "这是界面样本" not in PAGE
    assert "SampleAPI.sendAssistantTurn" in PAGE
    assert "SampleAPI.confirmAssistantAction" in PAGE
    assert "assistantMessages.scrollTop = assistantMessages.scrollHeight" in PAGE


def test_asset_selection_creates_session_and_uploads_immediately() -> None:
    """浏览器不能跨刷新恢复 File，因此选中素材后必须立即写入草稿 Session。"""
    assert "async function uploadSelectedAssets" in PAGE
    handler = PAGE[PAGE.index("input.addEventListener('change'") :]
    assert "await ensureDraftSession()" in handler
    assert "await uploadSelectedAssets(slot)" in handler
    assert "draftSessionId" in PAGE
    assert "restoreAssistantSession" in PAGE


def test_assistant_turn_flushes_debounced_draft_before_creating_action() -> None:
    """待确认动作创建后不能再被旧的延迟同步意外推进 revision。"""
    body = PAGE[
        PAGE.index("async function sendAssistantTurn") : PAGE.index(
            "async function createTask("
        )
    ]
    assert "window.clearTimeout(draftSyncTimer)" in body
    assert body.index("window.clearTimeout(draftSyncTimer)") < body.index(
        "await syncDraftSession()"
    )
