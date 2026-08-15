#!/bin/bash
# 完整测试流程：从创建任务到发布完成
# 使用统一入口 /api/v2/full-pipeline/submit

set -euo pipefail

# ==================== 配置 ====================
BASE_URL="http://127.0.0.1:4060"
API_KEY="${AUTO_LISTING_API_KEY:?请先设置 AUTO_LISTING_API_KEY}"
TASK_ID="TEST-$(date +%Y%m%d-%H%M%S)"
INPUT_REF="TEST-001-images"
# product_code 用于查询1688类目Schema，与任务ID相同即可
PRODUCT_CODE="${TASK_ID}"

# 轮询配置
MAX_POLLS=720        # 最多轮询次数 (720 * 5s = 60分钟)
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

log() {
  echo "[$(date '+%H:%M:%S')] $*"
}

# ==================== 主流程 ====================
log "📝 开始测试任务: $TASK_ID"
log "📁 使用输入目录: inputs/$INPUT_REF/"

# 1. 创建任务
log ""
log "1️⃣  创建任务..."
api POST "/api/v2/tasks" "{\"task_id\": \"$TASK_ID\"}" | jq '.'

# 2. 提交三路工作流（从目录）
log ""
log "2️⃣  提交三路工作流（标题+图片+属性）..."

# 2.1 提交标题工作流
log "   📝 提交标题工作流..."
title_response=$(api POST "/api/v2/tasks/$TASK_ID/workflows/title/submit-from-directory" "{
  \"input_ref\": \"$INPUT_REF\"
}")
title_remote_id=$(echo "$title_response" | jq -r '.remote_id // empty')
log "      远程ID: $title_remote_id"

# 2.2 提交图片工作流
log "   🖼️  提交图片工作流..."
image_response=$(api POST "/api/v2/tasks/$TASK_ID/workflows/images/submit-from-directory" "{
  \"input_ref\": \"$INPUT_REF\"
}")
image_remote_id=$(echo "$image_response" | jq -r '.remote_id // empty')
log "      远程ID: $image_remote_id"

# 2.3 提交属性工作流
log "   📊 提交属性工作流..."
attr_response=$(api POST "/api/v2/tasks/$TASK_ID/workflows/attributes/submit-from-directory" "{
  \"input_ref\": \"$INPUT_REF\",
  \"product_code\": \"$PRODUCT_CODE\"
}")
attr_status=$(echo "$attr_response" | jq -r '.status // empty')
log "      状态: $attr_status"

# 3. 轮询等待三路完成
log ""
log "3️⃣  等待三路工作流完成（最长 60 分钟）..."
log "   提示：标题工作流约 30-60 秒"
log "   提示：图片工作流约 3-40 分钟"
log "   提示：属性工作流约 10-30 分钟"
log ""

i=0
while [ $i -lt "$MAX_POLLS" ]; do
  # 查询标题状态
  title_status=$(api POST "/api/jobs/$TASK_ID/workflows/title/refresh" | jq -r '.status // "UNKNOWN"')

  # 查询图片状态
  images_status=$(api POST "/api/jobs/$TASK_ID/workflows/images/refresh" | jq -r '.status // "UNKNOWN"')

  # 查询属性状态（注意：用的是 /api/v2/tasks/ 前缀）
  attributes_status=$(api POST "/api/v2/tasks/$TASK_ID/workflows/attributes/refresh" | jq -r '.status // "UNKNOWN"')

  log "   标题: $title_status | 图片: $images_status | 属性: $attributes_status"

  # 检查是否全部完成或失败
  title_done=false
  images_done=false
  attributes_done=false

  [[ "$title_status" == "COMPLETED" || "$title_status" == "FAILED" ]] && title_done=true
  [[ "$images_status" == "COMPLETED" || "$images_status" == "FAILED" ]] && images_done=true
  [[ "$attributes_status" == "COMPLETED" || "$attributes_status" == "FAILED" ]] && attributes_done=true

  # 全部结束（不管成功或失败）才退出循环
  if $title_done && $images_done && $attributes_done; then
    log ""
    log "📊 三路工作流全部结束："
    log "   标题: $title_status"
    log "   图片: $images_status"
    log "   属性: $attributes_status"
    break
  fi

  sleep "$POLL_INTERVAL"
  i=$((i + 1))
done

if [ $i -eq "$MAX_POLLS" ]; then
  log "⏱️  超时：工作流未在 60 分钟内完成"
  log "   标题: $title_status"
  log "   图片: $images_status"
  log "   属性: $attributes_status"
  exit 1
fi

# 检查是否有失败的工作流
if [ "$title_status" = "FAILED" ] || \
   [ "$images_status" = "FAILED" ] || \
   [ "$attributes_status" = "FAILED" ]; then
  log ""
  log "❌ 有工作流失败，但其他已完成的工作流继续处理"
  exit 1
fi

log ""
log "✅ 三路工作流全部成功完成！"

# 4. 组装草稿
log ""
log "4️⃣  组装草稿..."
api POST "/api/v2/tasks/$TASK_ID/assemble-draft" | jq '.task_id, .product_name, .category'

# 5. 准备发布负载（上传图片、生成payload）
log ""
log "5️⃣  准备发布负载（上传图片到1688）..."
api POST "/api/v2/tasks/$TASK_ID/payload/prepare" | jq '.category, .subject' || {
  log "❌ 准备发布失败，查看错误信息"
  exit 1
}

# 6. 校验
log ""
log "6️⃣  校验发布负载..."
validation=$(api GET "/api/v2/tasks/$TASK_ID/payload/validation")
issue_count=$(echo "$validation" | jq 'length')

if [ "$issue_count" -gt 0 ]; then
  log "⚠️  发现 $issue_count 个校验问题："
  echo "$validation" | jq '.'
  log ""
  read -p "是否继续发布？[y/N] " -n 1 -r
  echo
  if [[ ! $REPLY =~ ^[Yy]$ ]]; then
    log "🛑 取消发布"
    exit 0
  fi
else
  log "✅ 校验通过，无问题"
fi

# 7. 确认并发布
log ""
log "7️⃣  准备发布到1688..."
log "📋 任务目录: data/tasks/$TASK_ID/"
log "📄 草稿文件: data/tasks/$TASK_ID/draft.json"
log "📄 发布参数: data/tasks/$TASK_ID/payload.json"
log ""
read -p "确认发布？请输入任务ID [$TASK_ID]: " confirmation

if [ "$confirmation" != "$TASK_ID" ]; then
  log "🛑 确认失败，取消发布"
  exit 0
fi

log ""
log "🚀 正在发布..."
publish_response=$(api POST "/api/v2/tasks/$TASK_ID/publish" "{\"confirmation\": \"$confirmation\"}")

product_id=$(echo "$publish_response" | jq -r '.product_id // empty')
if [ -n "$product_id" ]; then
  log ""
  log "🎉 发布成功！"
  log "   商品ID: $product_id"
  log "   查看商品: https://detail.1688.com/offer/$product_id.html"
else
  log ""
  log "❌ 发布失败："
  echo "$publish_response" | jq '.'
  exit 1
fi

log ""
log "✨ 测试完成！"
