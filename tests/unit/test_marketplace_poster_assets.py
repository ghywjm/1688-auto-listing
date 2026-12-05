"""验证 1688 服务详情海报源文件与最终导出物。"""

import struct
import tomllib
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
MARKETPLACE = ROOT / "marketplace"


def _png_size(path: Path) -> tuple[int, int]:
    """从 PNG IHDR 读取尺寸，不引入额外图像依赖。"""
    with path.open("rb") as handle:
        signature = handle.read(24)
    assert signature[:8] == b"\x89PNG\r\n\x1a\n"
    return struct.unpack(">II", signature[16:24])


def test_poster_source_contains_twelve_review_sections() -> None:
    """海报使用十二段稳定结构，并锁定为 920px 宽。"""
    source = (MARKETPLACE / "poster.html").read_text(encoding="utf-8")

    assert "--poster-width: 920px" in source
    for index in range(1, 13):
        assert f'id="poster-{index:02d}"' in source
    assert source.count('class="poster-panel') == 12


def test_poster_uses_reference_style_and_real_screenshots() -> None:
    """详情页保留参考配色与真实界面截图。"""
    source = (MARKETPLACE / "poster.html").read_text(encoding="utf-8")

    for token in (
        "--market-green:",
        "--market-yellow:",
        "assets/create-page.png",
        "assets/workbench-page.png",
        "assets/operations-page.png",
        "assets/help-page.png",
        "assets/contact-dialog.png",
    ):
        assert token in source


def test_screenshots_are_complete_and_have_no_annotation_overlays() -> None:
    """截图完整呈现，不再叠加圈注、指示线、标签或圆形放大镜。"""
    source = (MARKETPLACE / "poster.html").read_text(encoding="utf-8")

    assert "aspect-ratio: 16 / 10" in source
    assert source.count('class="screen-frame full-screen') == 5
    for annotation in ("screen-callout", "callout-label", "zoom-detail"):
        assert annotation not in source
    for stale_transform in (
        ".feature-screen img { width: 790px; max-width: none; }",
        ".ability-screen img { width: 790px; max-width: none; }",
        ".status-screen img { width: 790px; max-width: none; transform:",
        ".operation-shot img { width: 790px; max-width: none; }",
    ):
        assert stale_transform not in source


def test_poster_copy_matches_confirmed_service_information() -> None:
    """海报必须展示已确认客服信息和三项审核入口。"""
    source = (MARKETPLACE / "poster.html").read_text(encoding="utf-8")

    for text in (
        "AI 商品发布指挥台",
        "使用教程",
        "联系客服",
        "更多工具",
        "18886004398",
        "09:00-18:30",
        "发布前确认",
        "仅生成草稿",
        "自动发布",
    ):
        assert text in source

    visible_copy = source.split("</style>", maxsplit=1)[1]
    for unsupported_claim in ("100%", "零失败", "全自动无人值守", "保证发布成功"):
        assert unsupported_claim not in visible_copy
    for unconditional_claim in (
        "不会绕过发布前人工确认",
        "发布前由操作人员查看草稿并明确确认",
    ):
        assert unconditional_claim not in visible_copy

    assert 'class="poster-number"' not in visible_copy


def test_poster_tooling_declares_playwright_dependency() -> None:
    """可复现的截图与海报导出流程必须声明浏览器自动化依赖。"""
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    development = (ROOT / "requirements.txt").read_text(encoding="utf-8")

    assert any(dependency.startswith("playwright>=") for dependency in project["project"]["optional-dependencies"]["dev"])
    assert "playwright>=1.55,<2" in development


def test_twelve_exported_posters_and_full_detail_are_920_pixels_wide() -> None:
    """提交目录必须包含十二张分段图和一张完整长图。"""
    exports = sorted((MARKETPLACE / "exports").glob("*.png"))

    assert [path.name for path in exports] == [
        *[f"{index:02d}-service-detail.png" for index in range(1, 13)],
        "service-detail-full.png",
    ]
    for path in exports:
        width, height = _png_size(path)
        assert width == 920
        assert height >= 600

    _, full_height = _png_size(MARKETPLACE / "exports" / "service-detail-full.png")
    segment_heights = [
        _png_size(MARKETPLACE / "exports" / f"{index:02d}-service-detail.png")[1]
        for index in range(1, 13)
    ]
    assert full_height == sum(segment_heights)
