#!/bin/bash
# 全流程测试：创建任务 → 提交三路工作流 → 轮询完成 → 组装草稿
set -euo pipefail

BASE_URL="${BASE_URL:-http://127.0.0.1:4060}"
TASK_ID="${TASK_ID:-TEST-$(date +%Y%m%d-%H%M%S)}"
INPUT_REF="${INPUT_REF:-TEST-001-images}"
PRODUCT_CODE="${PRODUCT_CODE:-HAT-001}"
PRODUCT_NAME="${PRODUCT_NAME:-防晒帽}"
LIEU="${LIEU:-成人帽}"
POLL_INTERVAL="${POLL_INTERVAL:-5}"
MAX_POLLS="${MAX_POLLS:-480}"

if [ -f .env ]; then source .env; fi
API_KEY="${AUTO_LISTING_API_KEY:-}"
if [ -z "$API_KEY" ]; then echo "错误：未设置 AUTO_LISTING_API_KEY" >&2; exit 1; fi

H="-H X-API-Key:\ $API_KEY -H Content-Type:\ application/json"

api() {
  local method=$1 path=$2 body=${3:-}
  local args=(-s -X "$method" "$BASE_URL$path" -H "X-API-Key: $API_KEY")
  [ -n "$body" ] && args+=(-H "Content-Type: application/json" -d "$body")
  curl "${args[@]}"
}

poll_one() {
  local name=$1 path=$2 i=0 status resp
  while [ $i -lt "$MAX_POLLS" ]; do
    resp=$(api POST "$path")
    status=$(echo "$resp" | jq -r '.status // "ERROR"')
    printf "  %-8s %s  %s\n" "$name" "$(date '+%H:%M:%S')" "$status"
    [ "$status" = "COMPLETED" ] && return 0
    if [ "$status" = "FAILED" ] || [ "$status" = "ERROR" ]; then
      echo "  $name 失败: $resp" >&2; return 1
    fi
    i=$((i+1)); sleep "$POLL_INTERVAL"
  done
  echo "  $name 超时" >&2; return 1
}

echo "=== 全流程测试 | 任务: $TASK_ID ==="

echo ""
echo "[1/6] 创建任务..."
api POST "/api/v2/tasks" "{\"task_id\": \"$TASK_ID\"}" | jq '.'

echo ""
echo "[2/6] 提交标题工作流..."
api POST "/api/v2/tasks/$TASK_ID/workflows/title/submit-from-directory" \
  "{\"input_ref\": \"$INPUT_REF\"}" | jq '.'

echo ""
echo "[3/6] 提交图片工作流..."
api POST "/api/v2/tasks/$TASK_ID/workflows/images/submit-from-directory" \
  "{\"input_ref\": \"$INPUT_REF\"}" | jq '.'

echo ""
echo "[4/6] 提交属性工作流..."
api POST "/api/v2/tasks/$TASK_ID/workflows/attributes/submit-from-directory" \
  "{\"input_ref\": \"$INPUT_REF\", \"product_code\": \"$PRODUCT_CODE\", \"product_name\": \"$PRODUCT_NAME\", \"lieu\": \"$LIEU\"}" | jq '.'

echo ""
echo "[5/6] 轮询三路工作流（并发，每 ${POLL_INTERVAL}s 刷新，Ctrl+C 可中断）..."
echo "  工作流      时间      状态"
poll_one "标题"  "/api/jobs/$TASK_ID/workflows/title/refresh"   & PID_TITLE=$!
poll_one "图片"  "/api/jobs/$TASK_ID/workflows/images/refresh"  & PID_IMAGES=$!
poll_one "属性"  "/api/v2/tasks/$TASK_ID/workflows/attributes/refresh" & PID_ATTRS=$!
wait $PID_TITLE;  RET_TITLE=$?
wait $PID_IMAGES; RET_IMAGES=$?
wait $PID_ATTRS;  RET_ATTRS=$?

echo ""
echo "=== 轮询结果 ==="
[ $RET_TITLE  -eq 0 ] && echo "  ✓ 标题完成" || echo "  ✗ 标题失败/超时"
[ $RET_IMAGES -eq 0 ] && echo "  ✓ 图片完成" || echo "  ✗ 图片失败/超时"
[ $RET_ATTRS  -eq 0 ] && echo "  ✓ 属性完成" || echo "  ✗ 属性失败/超时"

if [ $RET_TITLE -ne 0 ] || [ $RET_IMAGES -ne 0 ] || [ $RET_ATTRS -ne 0 ]; then
  echo "三路工作流未全部完成，跳过草稿组装" >&2; exit 1
fi

echo ""
echo "[6/6] 组装草稿..."
api POST "/api/v2/tasks/$TASK_ID/assemble-draft" | jq '.'

echo ""
echo "=== 完成 | 输出: output/$TASK_ID/ ==="
