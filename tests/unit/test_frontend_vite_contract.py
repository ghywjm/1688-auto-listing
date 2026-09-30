"""验证正式前端只构建当前四页工作区。"""

from __future__ import annotations

import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
FRONTEND = ROOT / "frontend"


def test_frontend_declares_minimal_pinned_toolchain() -> None:
    """Vite 壳层只依赖 Vue 和路由，不再携带旧组件框架。"""
    package = json.loads((FRONTEND / "package.json").read_text(encoding="utf-8"))

    assert package["scripts"] == {
        "dev": "vite --host 0.0.0.0",
        "build": "vite build",
        "preview": "vite preview --host 0.0.0.0",
    }
    assert set(package["dependencies"]) == {"vue", "vue-router"}
    assert set(package["devDependencies"]) == {"vite"}


def test_frontend_entry_only_mounts_approved_static_workspaces() -> None:
    """单入口只装配任务、创建、工作台和运营配置四个正式页面。"""
    html = (FRONTEND / "index.html").read_text(encoding="utf-8")
    main = (FRONTEND / "src/main.js").read_text(encoding="utf-8")
    router = (FRONTEND / "src/router.js").read_text(encoding="utf-8")

    assert '<script type="module" src="/src/main.js"></script>' in html
    for page in (
        "/tasks-sample.html",
        "/sample.html",
        "/workbench-sample.html",
        "/operations-sample.html",
    ):
        assert page in main
    for dependency in ("createPinia", "element-plus", "src/pages"):
        assert dependency not in main
    assert "createWebHashHistory" in router
    for path in ("/tasks", "/create", "/task/:taskId", "/operations"):
        assert path in router


def test_frontend_has_one_physical_copy_of_each_page() -> None:
    """正式页面只存放在 public，避免样本副本再次分叉。"""
    pages = {path.name for path in (FRONTEND / "public").glob("*.html")}

    assert pages == {
        "tasks-sample.html",
        "sample.html",
        "workbench-sample.html",
        "operations-sample.html",
    }
    for duplicate in (
        "tasks-sample.html",
        "sample.html",
        "workbench-sample.html",
        "operations-sample.html",
    ):
        assert not (FRONTEND / duplicate).exists()


def test_vite_proxy_reads_project_api_key_without_browser_secret() -> None:
    """开发代理从项目环境读取密钥，并代理到固定后端端口。"""
    config = (FRONTEND / "vite.config.js").read_text(encoding="utf-8")

    assert "loadEnv" in config
    assert "AUTO_LISTING_API_KEY" in config
    assert "'X-API-Key'" in config
    assert "http://127.0.0.1:4060" in config
    assert "element-plus" not in config
    assert "pinia" not in config
