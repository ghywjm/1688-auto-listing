#!/bin/bash
# 完整测试流程：从创建任务到准备发布（不自动发布）
# 基于项目实际的 API 设计

set -euo pipefail

# ==================== 配置 ====================
BASE_URL="http://127.0.0.1:4060"
API_KEY="${AUTO_LISTING_API_KEY:?请先设置 AUTO_LISTING_API_KEY}"
TASK_ID="TEST-$(date +%Y%m%d-%H%M%S)"
INPUT_REF="TEST-001-images"
PRODUCT_CODE="TEST-001"

# 轮询配置
MAX_POLLS=720        # 最多轮询次数 (720 * 5s = 1小时)
POLL_INTERVAL=5      # 轮询间隔（秒）

# ==================== 辅助函数 ====================
api() {
  local method=$1
  local path=$2
  local body=${3:-}

  local args=(-s -X "$method" "$BASE_URL$path" -H "X-API-Key: $API_KEY")

  if [ -n "$body" ]; then
    args+=(-H "Content-Type: application/json" -d "$body")
  fi

  curl "${args[@]}"
}

poll_workflow() {
  local name=$1
  local path=$2
  local i=0
  local status

  echo "  开始轮询 $name..."

  while [ $i -lt "$MAX_POLLS" ]; do
    status=$(api POST "$path" 2>/dev/null | jq -r '.status // "ERROR"')

    if [ "$status" = "COMPLETED" ]; then
      echo "  ✓ $name 完成"
      return 0
    elif [ "$status" = "FAILED" ]; then
      echo "  ✗ $name 失败"
      api POST "$path" | jq '.'
      return 1
    fi

    # 每30秒输出一次状态
    if [ $((i % 6)) -eq 0 ]; then
      echo "  [$((i * POLL_INTERVAL))s] $name: $status"
    fi

    i=$((i + 1))
    sleep "$POLL_INTERVAL"
  done

  echo "  ✗ $name 超时"
  return 1
}

# ==================== 主流程 ====================
echo "================================================"
echo "1688 商品自动上架完整测试流程"
echo "================================================"
echo "任务 ID: $TASK_ID"
echo "输入目录: inputs/$INPUT_REF"
echo "================================================"

# 检查输入目录
if [ ! -d "inputs/$INPUT_REF" ]; then
  echo "错误: 输入目录 inputs/$INPUT_REF 不存在"
  exit 1
fi

# 1. 创建任务
echo -e "\n[1/7] 创建任务"
response=$(api POST "/api/v2/tasks" "{\"task_id\": \"$TASK_ID\"}")
echo "$response" | jq '.'

state=$(echo "$response" | jq -r '.state')
if [ "$state" != "CREATED" ]; then
  echo "错误: 任务创建失败"
  exit 1
fi

# 2. 提交三路工作流
echo -e "\n[2/7] 提交三路工作流"

echo "  提交标题工作流..."
title_response=$(api POST "/api/v2/tasks/$TASK_ID/workflows/title/submit-from-directory" \
  "{\"input_ref\": \"$INPUT_REF\"}")
title_remote_id=$(echo "$title_response" | jq -r '.remote_id // "ERROR"')
echo "    remote_id: $title_remote_id"

echo "  提交图片工作流..."
image_response=$(api POST "/api/v2/tasks/$TASK_ID/workflows/images/submit-from-directory" \
  "{\"input_ref\": \"$INPUT_REF\"}")
image_remote_id=$(echo "$image_response" | jq -r '.remote_id // "ERROR"')
echo "    remote_id: $image_remote_id"

echo "  提交属性工作流..."
attr_response=$(api POST "/api/v2/tasks/$TASK_ID/workflows/attributes/submit-from-directory" \
  "{\"input_ref\": \"$INPUT_REF\", \"product_code\": \"$PRODUCT_CODE\"}")
attr_remote_id=$(echo "$attr_response" | jq -r '.remote_id // "ERROR"')
echo "    remote_id: $attr_remote_id"

# 检查提交是否成功
if [ "$title_remote_id" = "ERROR" ] || [ "$image_remote_id" = "ERROR" ] || [ "$attr_remote_id" = "ERROR" ]; then
  echo "错误: 工作流提交失败，请检查上述错误信息"
  exit 1
fi

# 3. 并发轮询三路工作流
echo -e "\n[3/7] 并发轮询工作流状态（最长 $((MAX_POLLS * POLL_INTERVAL / 60)) 分钟）"

poll_workflow "标题" "/api/jobs/$TASK_ID/workflows/title/refresh" &
PID1=$!

poll_workflow "图片" "/api/jobs/$TASK_ID/workflows/images/refresh" &
PID2=$!

poll_workflow "属性" "/api/v2/tasks/$TASK_ID/workflows/attributes/refresh" &
PID3=$!

# 等待所有轮询完成
if ! wait $PID1 || ! wait $PID2 || ! wait $PID3; then
  echo -e "\n错误: 至少一个工作流失败或超时"
  exit 1
fi

echo -e "\n✓ 三路工作流全部完成！"

# 4. 汇合草稿
echo -e "\n[4/7] 汇合商品草稿"
draft_response=$(api POST "/api/v2/tasks/$TASK_ID/assemble-draft" '{}')
echo "$draft_response" | jq '.'

revision=$(echo "$draft_response" | jq -r '.revision // "ERROR"')
if [ "$revision" = "ERROR" ]; then
  echo "错误: 草稿汇合失败"
  exit 1
fi

echo "  revision: $revision"

# 5. 准备发布负载（上传图片到1688）
echo -e "\n[5/7] 准备发布负载（上传图片到1688相册）"
payload_response=$(api POST "/api/v2/tasks/$TASK_ID/prepare-payload")
echo "$payload_response" | jq '.'

cat_id=$(echo "$payload_response" | jq -r '.cat_id // "ERROR"')
if [ "$cat_id" = "ERROR" ]; then
  echo "错误: 准备发布负载失败"
  exit 1
fi

echo "  类目ID: $cat_id"

# 6. 检查 Payload 校验结果
echo -e "\n[6/7] 检查 Payload 校验"
validation=$(api GET "/api/v2/tasks/$TASK_ID/validation")
echo "$validation" | jq '.'

is_valid=$(echo "$validation" | jq -r '.is_valid')
if [ "$is_valid" != "true" ]; then
  echo -e "\n✗ Payload 校验失败，请检查上述错误信息"
  exit 1
fi

echo -e "\n✓ Payload 校验通过！"

# 7. 显示任务状态和发布命令
echo -e "\n[7/7] 任务准备完成"
task_status=$(api GET "/api/v2/tasks/$TASK_ID")
echo "$task_status" | jq '.'

echo -e "\n================================================"
echo "✓ 所有准备工作已完成！"
echo "================================================"
echo "任务 ID: $TASK_ID"
echo "任务状态: READY_FOR_PUBLISH"
echo "草稿版本: $revision"
echo "类目 ID: $cat_id"
echo ""
echo "任务产物目录: output/$TASK_ID/"
echo "  - draft.json       草稿内容"
echo "  - payload.json     发布参数"
echo "  - validation.json  校验结果"
echo ""
echo "如需发布到1688，请手动执行："
echo ""
echo "curl -X POST \"$BASE_URL/api/v2/tasks/$TASK_ID/publish\" \\"
echo "  -H \"X-API-Key: $API_KEY\" \\"
echo "  -H \"Content-Type: application/json\" \\"
echo "  -d '{\"confirmation\": \"PUBLISH-$TASK_ID\"}' | jq '.'"
echo ""
echo "查看任务详情："
echo "curl -s \"$BASE_URL/api/v2/tasks/$TASK_ID\" -H \"X-API-Key: $API_KEY\" | jq '.'"
echo "================================================"
