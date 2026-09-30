#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENV_FILE="$ROOT_DIR/.env"
ACTION="${1:-start}"

if [[ "$ACTION" != "start" && "$ACTION" != "restart" ]]; then
  echo "用法: ./start_backend.sh [restart]" >&2
  exit 2
fi

if [[ ! -f "$ENV_FILE" ]]; then
  echo "缺少 $ENV_FILE，请先复制 .env.example 并填写配置。" >&2
  exit 1
fi

set -a
source "$ENV_FILE"
set +a

if [[ -z "${AUTO_LISTING_API_KEY:-}" ]]; then
  echo "${ENV_FILE} 缺少 AUTO_LISTING_API_KEY。" >&2
  exit 1
fi

cd "$ROOT_DIR"

existing_pid="$(lsof -tiTCP:4060 -sTCP:LISTEN 2>/dev/null | head -n 1 || true)"
if [[ -n "$existing_pid" ]]; then
  process_cwd="$(lsof -a -p "$existing_pid" -d cwd -Fn 2>/dev/null | sed -n 's/^n//p' | head -n 1)"
  process_command="$(ps -p "$existing_pid" -o command= 2>/dev/null || true)"
  owned_process=false
  if [[ "$process_cwd" == "$ROOT_DIR" && "$process_command" == *"auto_listing.app serve"* ]]; then
    owned_process=true
  fi

  auth_code="$(curl --silent --output /dev/null --write-out '%{http_code}' --max-time 2 \
    -H "X-API-Key: ${AUTO_LISTING_API_KEY}" \
    http://127.0.0.1:4060/api/v2/agent/sessions/__startup_probe__ 2>/dev/null || true)"

  if [[ "$ACTION" == "start" && "$auth_code" == "404" ]]; then
    echo "后端已在运行且已加载当前 .env：http://127.0.0.1:4060（PID ${existing_pid}）"
    exit 0
  fi
  if [[ "$owned_process" != true ]]; then
    echo "端口 4060 已被其他进程占用（PID ${existing_pid}），未启动后端。" >&2
    exit 1
  fi

  if [[ "$ACTION" == "restart" ]]; then
    echo "正在重启本项目后端（PID ${existing_pid}）..."
  elif [[ "$auth_code" == "401" ]]; then
    echo "检测到运行中的后端未加载当前 .env，正在重启（PID ${existing_pid}）..."
  else
    echo "本项目后端状态异常，正在重启（PID ${existing_pid}）..."
  fi
  kill "$existing_pid"
  for _ in {1..50}; do
    if ! kill -0 "$existing_pid" 2>/dev/null; then
      break
    fi
    sleep 0.1
  done
  if kill -0 "$existing_pid" 2>/dev/null; then
    echo "后端进程未在预期时间内退出（PID ${existing_pid}）。" >&2
    exit 1
  fi
fi

echo "启动后端：http://127.0.0.1:4060"

# 某些 macOS 环境的 NO_PROXY 含 IPv6 条目，旧版 httpx 会误解析端口。
exec env -u NO_PROXY -u no_proxy \
  "$ROOT_DIR/.venv/bin/python" -m auto_listing.app serve \
  --host 127.0.0.1 \
  --port 4060
