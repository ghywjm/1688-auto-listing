"""验证第一版前端是可构建的 Vue 单页应用。"""

from __future__ import annotations

import json
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]
FRONTEND_ROOT = PROJECT_ROOT / "frontend"


def test_frontend_declares_pinned_spa_toolchain_and_build_scripts() -> None:
    """Vite 工程必须显式声明运行时和可重复构建命令。"""
    package = json.loads((FRONTEND_ROOT / "package.json").read_text(encoding="utf-8"))

    assert package["private"] is True
    assert package["scripts"] == {
        "dev": "vite --host 0.0.0.0",
        "build": "vite build",
        "preview": "vite preview --host 0.0.0.0",
    }
    assert set(package["dependencies"]) == {
        "@element-plus/icons-vue",
        "element-plus",
        "pinia",
        "vue",
        "vue-router",
    }
    assert set(package["devDependencies"]) == {"vite"}


def test_frontend_uses_single_vite_entry_and_hash_router_for_v1_pages() -> None:
    """第一版只暴露确认范围内的四个页面，并允许静态部署后直接刷新。"""
    html = (FRONTEND_ROOT / "index.html").read_text(encoding="utf-8")
    main = (FRONTEND_ROOT / "src/main.js").read_text(encoding="utf-8")
    router = (FRONTEND_ROOT / "src/router.js").read_text(encoding="utf-8")

    assert '<script type="module" src="/src/main.js"></script>' in html
    assert "createPinia" in main
    assert "createWebHashHistory" in router
    for path in ("/tasks", "/create", "/task/:taskId", "/operations"):
        assert path in router
    assert "image-review" not in router
    assert "diagnostic" not in router


def test_frontend_public_directory_contains_only_approved_page_samples() -> None:
    """生产入口只允许当前确认的四个页面样本，避免混入旧测试页面。"""
    actual = {path.name for path in (FRONTEND_ROOT / "public").glob("*.html")}
    assert actual == {
        "tasks-sample.html",
        "sample.html",
        "workbench-sample.html",
        "operations-sample.html",
    }


def test_vite_uses_vue_build_with_runtime_template_compiler() -> None:
    """页面工厂使用模板字符串时必须加载包含模板编译器的 Vue 构建。"""
    config = (FRONTEND_ROOT / "vite.config.js").read_text(encoding="utf-8")

    assert "vue/dist/vue.esm-bundler.js" in config


def test_frontend_registers_element_plus_loading_directive() -> None:
    """页面使用 v-loading 时必须安装 Element Plus 加载指令。"""
    main = (FRONTEND_ROOT / "src/main.js").read_text(encoding="utf-8")

    assert "ElLoading" in main
    assert "app.use(ElLoading)" in main


def test_vite_dev_proxy_injects_api_key_from_project_env() -> None:
    """本地代理必须服务端读取项目密钥，避免浏览器弹出认证框。"""
    config = (FRONTEND_ROOT / "vite.config.js").read_text(encoding="utf-8")

    assert "loadEnv" in config
    assert "AUTO_LISTING_API_KEY" in config
    assert "'X-API-Key'" in config
