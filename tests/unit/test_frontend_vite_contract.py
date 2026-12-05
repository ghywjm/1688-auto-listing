"""Vue 单入口、组件路由和生产构建边界。"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / 'frontend'


def test_frontend_builds_vue_single_file_components():
    package = json.loads((ROOT / 'package.json').read_text())
    assert set(package['dependencies']) == {'vue', 'vue-router', 'lucide-vue-next'}
    assert '@vitejs/plugin-vue' in package['devDependencies']
    config = (ROOT / 'vite.config.js').read_text()
    assert 'plugins: [vue()]' in config
    assert 'vue/dist/vue.esm-bundler.js' not in config


def test_all_routes_load_real_vue_views_without_frames():
    router = (ROOT / 'src/router.js').read_text()
    for name in ['Tasks', 'Create', 'Workbench', 'Operations', 'Help']:
        assert f'./views/{name}View.vue' in router
    assert 'createWebHashHistory' in router
    for path in ['/tasks', '/create', '/task/:taskId', '/workbench', '/operations', '/help']:
        assert path in router
    for path in (ROOT / 'src').rglob('*'):
        if path.suffix in ['.js', '.vue']:
            source = path.read_text()
            for obsolete in ['v-html', 'innerHTML', 'window.SampleAPI', 'window.SampleNavigation']:
                assert obsolete not in source, (path, obsolete)
            if '<iframe' in source:
                assert path.name == 'ListingReview.vue'
                assert 'sandbox=""' in source and ':srcdoc=' in source
                assert 'title="商品详情预览"' in source


def test_old_html_entries_only_redirect_to_the_single_application():
    for path in (ROOT / 'public').glob('*.html'):
        source = path.read_text()
        assert 'data-route=' in source
        assert '/legacy-entry.js' in source
        assert '<form' not in source
    legacy = (ROOT / 'public/legacy-entry.js').read_text()
    assert 'task_id' in legacy and 'encodeURIComponent' in legacy
    assert 'window.location.replace' in legacy


def test_vite_proxy_keeps_api_keys_on_the_server():
    source = (ROOT / 'vite.config.js').read_text()
    for token in ['loadEnv', 'AUTO_LISTING_API_KEY', 'X-API-Key', 'http://127.0.0.1:4060']:
        assert token in source
    assert 'X-API-Key' not in (ROOT / 'src/api/client.js').read_text()
