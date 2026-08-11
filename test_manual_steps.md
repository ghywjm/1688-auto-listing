# 手动分步测试流程

API Key: `147258`  
Base URL: `http://127.0.0.1:4060`

## 准备工作

```bash
# 1. 启动服务
conda activate 1688_zdsj
cd /Users/bln/自动上架/1688-auto-listing
python -m auto_listing.app serve
```

在另一个终端执行测试：

## 步骤1：一键提交三路工作流

```bash
TASK_ID="TEST-001"

curl -X POST "http://127.0.0.1:4060/api/v2/full-pipeline/submit" \
  -H "X-API-Key: 147258" \
  -H "Content-Type: application/json" \
  -d '{
    "task_id": "'"$TASK_ID"'",
    "title_input": {
      "directory_ref": "TEST-001-images"
    },
    "image_input": {
      "directory_ref": "TEST-001-images"
    },
    "attribute_input": {
      "title": {
        "product_info": "黑胶贝壳帽",
        "current_title": "",
        "task_type": "",
        "max_results": 10,
        "top_k": 10,
        "candidate_count": 1,
        "brand_name": ""
      },
      "images": {
        "parameters": "卡其色,黑色,粉色,藏青色,米色",
        "platform": "1688",
        "Product_Name": "黑胶贝壳帽"
      },
      "shuxing": {
        "lieu": "成人帽",
        "product_name": "黑胶贝壳帽"
      }
    }
  }'
```

## 步骤2：轮询状态（每10秒查询一次）

```bash
# 查询综合状态
curl -s "http://127.0.0.1:4060/api/v2/full-pipeline/$TASK_ID/status" \
  -H "X-API-Key: 147258" | jq '.'

# 或者分别查询
curl -s "http://127.0.0.1:4060/api/jobs/$TASK_ID/workflows/title/refresh" \
  -H "X-API-Key: 147258" | jq '.status'

curl -s "http://127.0.0.1:4060/api/jobs/$TASK_ID/workflows/images/refresh" \
  -H "X-API-Key: 147258" | jq '.status'

curl -s "http://127.0.0.1:4060/api/v2/tasks/$TASK_ID/workflows/attributes/refresh" \
  -H "X-API-Key: 147258" | jq '.status'
```

等待直到 `all_completed: true`（约5-40分钟）

## 步骤3：组装草稿

```bash
curl -X POST "http://127.0.0.1:4060/api/v2/tasks/$TASK_ID/assemble-draft" \
  -H "X-API-Key: 147258" \
  -H "Content-Type: application/json" \
  -d '{}'
```

## 步骤4：准备发布负载（上传图片）

```bash
curl -X POST "http://127.0.0.1:4060/api/v2/tasks/$TASK_ID/prepare-payload" \
  -H "X-API-Key: 147258" \
  -H "Content-Type: application/json" \
  -d '{}'
```

## 步骤5：检查校验结果

```bash
# 查看完整校验报告
curl -s "http://127.0.0.1:4060/api/v2/tasks/$TASK_ID/validation" \
  -H "X-API-Key: 147258" | jq '.'

# 查看最终 Payload
curl -s "http://127.0.0.1:4060/api/v2/tasks/$TASK_ID/payload" \
  -H "X-API-Key: 147258" | jq '.'
```

## 步骤6：发布到1688

```bash
curl -X POST "http://127.0.0.1:4060/api/v2/tasks/$TASK_ID/publish" \
  -H "X-API-Key: 147258" \
  -H "Content-Type: application/json" \
  -d '{"confirmation": "PUBLISH-'"$TASK_ID"'"}'
```

## 步骤7：查看最终状态

```bash
curl -s "http://127.0.0.1:4060/api/v2/tasks/$TASK_ID" \
  -H "X-API-Key: 147258" | jq '.'
```

## 查看任务事件日志

```bash
curl -s "http://127.0.0.1:4060/api/v2/tasks/$TASK_ID/events" \
  -H "X-API-Key: 147258" | jq '.'
```

## 常见问题排查

### 查看服务器日志
服务启动的终端会实时输出日志

### 查看任务产物
```bash
ls -la data/tasks/$TASK_ID/
cat data/tasks/$TASK_ID/draft.json | jq '.'
cat data/tasks/$TASK_ID/payload.json | jq '.'
```

### 重新测试
如果需要重新测试，使用新的 TASK_ID：
```bash
TASK_ID="TEST-002"
# 重新执行从步骤1开始
```
