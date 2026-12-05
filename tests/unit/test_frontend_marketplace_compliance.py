"""验证服务市场审核要求在所有正式页面中持续可用。"""

from pathlib import Path
import re
import struct


ROOT = Path(__file__).resolve().parents[2]
FRONTEND = ROOT / "frontend"
PUBLIC = FRONTEND / "public"
SOURCE = FRONTEND / "src"
PAGES = (
    "tasks-sample.html",
    "sample.html",
    "workbench-sample.html",
    "operations-sample.html",
    "help.html",
)


def test_all_pages_load_shared_marketplace_support() -> None:
    """每个用户可见页面都必须加载同一套审核入口。"""
    source = (SOURCE / 'App.vue').read_text(encoding='utf-8')
    assert '<AppHeader />' in source
    assert "support.css" in (SOURCE / 'assets/styles/shared.css').read_text()


def test_marketplace_support_exposes_confirmed_contact_and_links() -> None:
    """客服信息和官方市场地址必须保持为已确认值。"""
    source = (SOURCE / "components/AppHeader.vue").read_text(encoding="utf-8")

    for text in (
        "使用教程",
        "联系客服",
        "更多工具",
        "18886004398",
        "09:00-18:30",
        "tel:18886004398",
        "https://app.1688.com/",
    ):
        assert text in source

    assert "target=\"_blank\"" in source
    assert "rel=\"noopener noreferrer\"" in source


def test_marketplace_support_remains_visible_on_mobile() -> None:
    """主导航折叠后，审核入口仍固定显示在移动端底部。"""
    source = (SOURCE / "assets/styles/support.css").read_text(encoding="utf-8")

    assert "@media (max-width: 760px)" in source
    assert "position: fixed" in source
    assert "grid-template-columns: repeat(3, minmax(0, 1fr))" in source


def test_help_route_works_in_spa_and_standalone_pages() -> None:
    """教程既能由父级 SPA 打开，也能作为独立页面打开。"""
    router = (FRONTEND / "src/router.js").read_text(encoding="utf-8")
    assert '/help' in router and './views/HelpView.vue' in router
    assert 'data-route="/help"' in (PUBLIC / 'help.html').read_text()
    assert 'legacy-entry.js' in (PUBLIC / 'help.html').read_text()


def test_help_page_covers_real_operator_workflow() -> None:
    """教程内容覆盖当前正式工作流，不只是一张联系方式页面。"""
    source = (SOURCE / "views/HelpView.vue").read_text(encoding="utf-8")

    for text in (
        "创建任务",
        "准备商品素材",
        "标题和属性独立执行",
        "查看执行状态",
        "从断点恢复",
        "运营配置",
        "发布前确认",
        "仅生成草稿",
        "自动发布",
    ):
        assert text in source

    assert "选择发布前确认策略时" in source
    assert "选择自动发布时" in source
    assert "仍需在发布前确认环节明确同意" not in source


def test_create_page_visually_hidden_uploads_do_not_expand_mobile_canvas() -> None:
    """隐藏文件输入不得因负外边距在窄屏上扩大页面滚动宽度。"""
    source = (SOURCE / "assets/styles/shared.css").read_text(encoding="utf-8")
    rule = re.search(r"\.sr-only\s*\{([^}]*)\}", source)

    assert rule is not None
    declarations = rule.group(1)
    assert "position: fixed" in declarations
    assert "clip-path: inset(50%)" in declarations


def test_help_body_text_meets_wcag_aa_contrast() -> None:
    """教程正文的次级文字在纸张底色上至少达到 4.5:1。"""
    source = (SOURCE / "assets/styles/help.css").read_text(encoding="utf-8")
    match = re.search(r"--muted:\s*(#[0-9a-fA-F]{6})", source)
    assert match is not None

    def luminance(hex_color: str) -> float:
        channels = [int(hex_color[index:index + 2], 16) / 255 for index in (1, 3, 5)]
        linear = [value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4 for value in channels]
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

    foreground = luminance(match.group(1))
    background = luminance("#f1f0ec")
    ratio = (max(foreground, background) + 0.05) / (min(foreground, background) + 0.05)

    assert ratio >= 4.5


def test_help_status_text_meets_wcag_aa_contrast() -> None:
    """发布策略的绿色状态文字在纸张底色上至少达到 4.5:1。"""
    source = (SOURCE / "assets/styles/help.css").read_text(encoding="utf-8")
    match = re.search(r"--green:\s*(#[0-9a-fA-F]{6})", source)
    assert match is not None

    def luminance(hex_color: str) -> float:
        channels = [int(hex_color[index:index + 2], 16) / 255 for index in (1, 3, 5)]
        linear = [value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4 for value in channels]
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

    foreground = luminance(match.group(1))
    background = luminance("#f1f0ec")
    ratio = (max(foreground, background) + 0.05) / (min(foreground, background) + 0.05)

    assert ratio >= 4.5


def test_help_page_avoids_decorative_kicker_and_thick_side_accent() -> None:
    """教程页标题直接表达内容，联系方式不使用粗侧边色条。"""
    source = (SOURCE / "views/HelpView.vue").read_text(encoding="utf-8")

    assert 'class="eyebrow"' not in source
    assert "border-left:3px" not in source


def test_help_page_is_a_detailed_illustrated_manual() -> None:
    """教程必须按章节提供真实截图、步骤、完成标志和问题处理。"""
    source = (SOURCE / "views/HelpView.vue").read_text(encoding="utf-8")

    for chapter_id, label in (
        ("quick-start", "快速开始"),
        ("create-and-assets", "创建任务与素材"),
        ("execution-and-recovery", "执行与恢复"),
        ("operations-and-publish", "运营配置与发布"),
        ("support-and-market", "客服与更多工具"),
    ):
        assert f'href="#/help#{chapter_id}"' in source
        assert f'id="{chapter_id}"' in source
        assert label in source

    for image in (
        "create-page.png",
        "workbench-page.png",
        "operations-page.png",
        "contact-dialog.png",
        "mobile-support.png",
    ):
        assert f'/help-assets/{image}' in source

    assert source.count('class="manual-step"') >= 12
    assert source.count("完成标志") >= 4
    assert source.count("遇到问题") >= 4
    assert 'loading="lazy"' in source
    assert 'decoding="async"' in source


def test_help_screenshot_assets_are_real_png_files() -> None:
    """教程引用的截图必须存在且具备可读尺寸。"""
    assets = PUBLIC / "help-assets"
    expected = (
        "create-page.png",
        "workbench-page.png",
        "operations-page.png",
        "contact-dialog.png",
        "mobile-support.png",
    )

    for name in expected:
        path = assets / name
        assert path.exists()
        with path.open("rb") as handle:
            signature = handle.read(24)
        assert signature[:8] == b"\x89PNG\r\n\x1a\n"
        width, height = struct.unpack(">II", signature[16:24])
        assert width >= 390
        assert height >= 800
