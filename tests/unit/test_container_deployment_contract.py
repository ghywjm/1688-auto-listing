"""生产容器必须保持单入口、服务端密钥和持久化边界。"""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
COMPOSE = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
NGINX = (ROOT / "deploy/nginx/default.conf.template").read_text(encoding="utf-8")
DOCKERIGNORE = (ROOT / ".dockerignore").read_text(encoding="utf-8")
SERVER = (ROOT / "src/auto_listing/web/server.py").read_text(encoding="utf-8")


def test_only_frontend_publishes_a_host_port_and_backend_is_internal() -> None:
    assert '${WEB_PORT:-80}:80' in COMPOSE
    backend = COMPOSE.split("frontend:", 1)[0]
    assert "ports:" not in backend
    assert 'expose:\n      - "4060"' in backend


def test_nginx_injects_server_side_key_and_supports_spa_and_large_uploads() -> None:
    assert 'X-API-Key "${AUTO_LISTING_API_KEY}"' in NGINX
    assert "try_files $uri $uri/ /index.html" in NGINX
    assert "client_max_body_size 320m" in NGINX
    assert "proxy_pass http://backend:4060" in NGINX


def test_state_directories_are_mounted_and_secrets_are_not_built() -> None:
    assert "./data/output:/app/output" in COMPOSE
    assert "./data/inputs:/app/inputs" in COMPOSE
    assert "./config:/app/config" in COMPOSE
    assert ".env" in DOCKERIGNORE
    assert "output/" in DOCKERIGNORE
    assert "inputs/" in DOCKERIGNORE
    assert 'allow_origins=["*"]' not in SERVER
