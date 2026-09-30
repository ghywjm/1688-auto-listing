#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
ENV_FILE="$ROOT_DIR/.env"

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

cd "$(dirname "$0")"
if [[ ! -d node_modules ]]; then
  echo "首次启动需先执行: npm install" >&2
  exit 1
fi

echo "启动前端：http://127.0.0.1:8080/#/tasks"
exec npm run dev -- --host 127.0.0.1 --port 8080
