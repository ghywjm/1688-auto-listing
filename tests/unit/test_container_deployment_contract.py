"""生产容器必须保持单入口、服务端密钥和持久化边界。"""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
COMPOSE = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
NGINX = (ROOT / "deploy/nginx/default.conf.template").read_text(encoding="utf-8")
DOCKERIGNORE = (ROOT / ".dockerignore").read_text(encoding="utf-8")
BACKEND_DOCKERFILE = (ROOT / "Dockerfile").read_text(encoding="utf-8")
SERVER = (ROOT / "src/auto_listing/web/server.py").read_text(encoding="utf-8")


def test_only_frontend_publishes_a_host_port_and_backend_is_internal() -> None:
    """验证宿主机只暴露前端端口，后端仅在容器网络可见。"""
    assert '${WEB_PORT:-80}:80' in COMPOSE
    backend = COMPOSE.split("frontend:", 1)[0]
    assert "ports:" not in backend
    assert 'expose:\n      - "4060"' in backend


def test_nginx_injects_server_side_key_and_supports_spa_and_large_uploads() -> None:
    """验证代理注入密钥并支持单页路由与任务快照体积。"""
    assert 'X-API-Key "${AUTO_LISTING_API_KEY}"' in NGINX
    assert "try_files $uri $uri/ /index.html" in NGINX
    assert "client_max_body_size 320m" in NGINX
    assert "proxy_pass http://backend:4060" in NGINX


def test_nginx_allows_only_same_origin_workspace_frames() -> None:
    """保留现有同源嵌入策略，页面组件迁移不放宽生产响应头。"""
    assert 'X-Frame-Options "SAMEORIGIN"' in NGINX
    assert "frame-ancestors 'self'" in NGINX
    assert 'X-Frame-Options "DENY"' not in NGINX
    assert "frame-ancestors 'none'" not in NGINX


def test_state_directories_are_mounted_and_secrets_are_not_built() -> None:
    """验证持久化目录已挂载且秘密数据不会进入构建上下文。"""
    assert "./data/output:/app/output" in COMPOSE
    assert "./data/inputs:/app/inputs" in COMPOSE
    assert "./config:/app/config" in COMPOSE
    assert ".env" in DOCKERIGNORE
    assert "output/" in DOCKERIGNORE
    assert "inputs/" in DOCKERIGNORE
    assert 'allow_origins=["*"]' not in SERVER


def test_backend_image_uses_the_verified_python_runtime() -> None:
    """后端镜像必须与当前已跑通的 Python 3.12 运行时保持一致。"""
    assert BACKEND_DOCKERFILE.startswith("FROM python:3.12-slim\n")
