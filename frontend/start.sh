#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"
if [[ ! -d node_modules ]]; then
  echo "首次启动需先执行: npm install" >&2
  exit 1
fi
exec npm run dev
