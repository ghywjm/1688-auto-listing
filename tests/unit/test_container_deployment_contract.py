"""生产容器必须保持单入口、服务端密钥和持久化边界。"""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
COMPOSE = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
NGINX = (ROOT / "deploy/nginx/default.conf.template").read_text(encoding="utf-8")
GATEWAY_DOCKERFILE = (ROOT / "deploy/nginx/Dockerfile").read_text(encoding="utf-8")
DOCKERIGNORE = (ROOT / ".dockerignore").read_text(encoding="utf-8")
BACKEND_DOCKERFILE = (ROOT / "Dockerfile").read_text(encoding="utf-8")
SERVER = (ROOT / "src/auto_listing/web/server.py").read_text(encoding="utf-8")


def test_only_api_gateway_publishes_a_host_port_and_backend_is_internal() -> None:
    """工作台与 API 共用一个网关，后端保持内部监听。"""
    assert "${WEB_PORT:-80}:80" in COMPOSE
    backend = COMPOSE.split("api-gateway:", 1)[0]
    assert "ports:" not in backend
    assert 'expose:\n      - "4060"' in backend
    assert 'AUTO_LISTING_FEISHU_POLL_SECONDS: "600"' in backend


def test_nginx_serves_workbench_and_preserves_api_proxy() -> None:
    """仅工作台页面回落到入口文件，缺失资源和错误 API 保留错误码。"""
    assert 'X-API-Key "${AUTO_LISTING_API_KEY}"' in NGINX
    assert "location ^~ /api/" in NGINX
    assert "try_files $uri $uri/ =404;" in NGINX
    assert "try_files /index.html =404;" in NGINX
    assert "root /usr/share/nginx/workbench;" in NGINX
    for page in (
        "01-tasks",
        "03-detail",
        "04-product-review",
        "05-image-review",
        "06-operations",
        "07-assembly",
        "08-publish-result",
    ):
        assert page in NGINX
    assert "frontend:" not in COMPOSE
    assert "dockerfile: deploy/nginx/Dockerfile" in COMPOSE
    assert "/etc/nginx/templates/default.conf.template" in GATEWAY_DOCKERFILE
    assert "npm ci" in GATEWAY_DOCKERFILE
    assert "npm run build" in GATEWAY_DOCKERFILE
    assert "COPY --from=build /frontend/dist/ /usr/share/nginx/workbench/" in GATEWAY_DOCKERFILE
    assert "AUTO_LISTING_API_KEY" not in GATEWAY_DOCKERFILE
    assert "client_max_body_size 320m" in NGINX
    assert "proxy_pass http://backend:4060" in NGINX


def test_nginx_limits_embedding_to_self_and_1688() -> None:
    """允许 1688 工作台嵌入，避免响应头相互冲突。"""
    assert "frame-ancestors 'self' https://1688.com https://*.1688.com;" in NGINX
    assert "X-Frame-Options" not in NGINX


def test_external_oauth_uses_production_overlay_only() -> None:
    """本地无需外部网络，生产授权入口和回调发往同一独立服务。"""
    overlay = (ROOT / "docker-compose.oauth.yml").read_text(encoding="utf-8")
    assert "OAUTH_UPSTREAM: backend:4060" in COMPOSE
    assert "oauth_default" not in COMPOSE
    assert "networks: [default, oauth]" in overlay
    assert "name: oauth_default" in overlay
    assert "OAUTH_UPSTREAM: 1688-oauth:3389" in overlay
    for location in ("= /entry", "^~ /callback"):
        block = NGINX.split(f"location {location} {{", 1)[1].split("\n    }", 1)[0]
        assert "proxy_pass http://${OAUTH_UPSTREAM};" in block
        assert "X-API-Key" not in block


def test_gateway_forwards_load_balancer_head_as_backend_health_get() -> None:
    """云端负载均衡用 HEAD 探活，状态仍由后端 GET /health 决定。"""
    assert "map $request_method $health_method {" in NGINX
    assert "HEAD GET;" in NGINX
    assert "default $request_method;" in NGINX
    health = NGINX.split("location = /health {", 1)[1].split("}", 1)[0]
    assert "proxy_method $health_method;" in health
    assert "proxy_pass http://backend:4060;" in health
    assert NGINX.count("proxy_method ") == 1


def test_state_directories_are_mounted_and_secrets_are_not_built() -> None:
    """验证持久化目录已挂载且秘密数据不会进入构建上下文。"""
    assert "./data/output:/app/output" in COMPOSE
    assert "./data/inputs:/app/inputs" in COMPOSE
    assert "./config:/app/config" in COMPOSE
    assert ".env" in DOCKERIGNORE
    assert ".db/" in DOCKERIGNORE.splitlines()
    assert "/.db/" in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "output/" in DOCKERIGNORE
    assert "inputs/" in DOCKERIGNORE
    assert 'allow_origins=["*"]' not in SERVER


def test_backend_image_uses_the_verified_python_runtime() -> None:
    """后端镜像必须与当前已跑通的 Python 3.12 运行时保持一致。"""
    assert BACKEND_DOCKERFILE.startswith("FROM python:3.12-slim\n")
