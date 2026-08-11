# 后端 API 接口文档

## 基础信息

- **Base URL**: `http://localhost:4060`
- **API Key**: `147258` (通过 `X-API-Key` header 传递)

## 任务管理接口 (`/api/v2`)

### 1. 创建任务
```
POST /api/v2/tasks
Content-Type: application/json

{
  "task_id": "TEST-001"
}

Response: ListingTask (201)
```

### 2. 获取任务详情
```
GET /api/v2/tasks/{task_id}

Response: ListingTask
{
  "task_id": "TEST-001",
  "state": "DRAFT_READY",
  "created_at": "2024-01-01T00:00:00",
  "last_error": null,
  ...
}
```

### 3. 获取任务事件历史
```
GET /api/v2/tasks/{task_id}/events

Response: TaskStateEvent[]
```

## 全流程接口

### 4. 一键提交三路工作流
```
POST /api/v2/full-pipeline/submit
Content-Type: application/json

{
  "task_id": "TEST-001",
  "title_input": {
    "product_name": "商品名称",
    "reference_urls": []
  },
  "image_input": {
    "image_urls": ["url1", "url2"],
    "image_urls_id": "123"
  },
  "attribute_input": {
    "category_id": "123",
    "input_attributes": {...}
  }
}

Response: FullPipelineResponse
```

### 5. 查询三路工作流状态
```
GET /api/v2/full-pipeline/{task_id}/status

Response:
{
  "task_id": "TEST-001",
  "task_state": "DRAFT_READY",
  "title_status": "COMPLETED",
  "image_status": "COMPLETED",
  "last_error": null,
  "all_completed": true
}
```

## 属性工作流接口

### 6. 运行属性工作流
```
POST /api/v2/tasks/{task_id}/attribute-workflow/run
Content-Type: application/json

{
  "category_id": "123456",
  "input_attributes": {...}
}

Response: ProductDraft
```

## 草稿汇编接口

### 7. 汇编草稿
```
POST /api/v2/tasks/{task_id}/assemble-draft
Content-Type: application/json

{
  "operations_profile_id": "profile-001"
}

Response: ProductDraft
```

## 图片优化接口

### 8. 提交图片优化请求
```
POST /api/v2/tasks/{task_id}/images/optimize
Content-Type: application/json

{
  "targets": [
    {
      "slot": "primary_1",
      "reason_tags": ["模糊", "角度问题"],
      "reason_text": "图片不清晰",
      "reference_images": ["path/to/ref.jpg"]
    }
  ]
}

Response: ProductDraft
```

### 9. 审核通过图片
```
POST /api/v2/tasks/{task_id}/images/approve

Response: ProductDraft
```

### 10. 上传参考图
```
POST /api/v2/tasks/{task_id}/images/upload-reference
Content-Type: multipart/form-data

file: <binary>

Response:
{
  "relative_path": "TEST-001/temp_references/abc123.jpg"
}
```

## 视频接口

### 11. 设置任务视频
```
POST /api/v2/tasks/{task_id}/videos
Content-Type: application/json

{
  "main_video_url": "https://...",
  "main_video_local_path": null,
  "intro_video_url": null,
  "intro_video_local_path": "inputs/TEST-001/intro.mp4"
}

Response: ProductDraft
```

## 智能详情页接口

### 12. 初始化智能详情页
```
POST /api/v2/tasks/{task_id}/intelligent-detail/initialize

Response:
{
  "page_id": "page_123",
  "recognise_id": "rec_456",
  "editor_url": "https://..."
}
```

### 13. 提交智能详情页内容
```
POST /api/v2/tasks/{task_id}/intelligent-detail/submit
Content-Type: application/json

{
  "page_id": "page_123",
  "recognise_id": "rec_456",
  "page_content": "<html>...</html>"
}

Response: ProductDraft
```

## 发布接口

### 14. 准备发布参数
```
POST /api/v2/tasks/{task_id}/payload/prepare

Response: PublishPayload
```

### 15. 获取发布参数
```
GET /api/v2/tasks/{task_id}/payload

Response: PublishPayload
```

### 16. 获取校验结果
```
GET /api/v2/tasks/{task_id}/payload/validation

Response: PayloadValidationIssue[]
```

### 17. 正式发布
```
POST /api/v2/tasks/{task_id}/publish
Content-Type: application/json

{
  "confirmation": "PUBLISH_PRODUCT"
}

Response:
{
  "product_id": "123456",
  "message": "发布成功"
}
```

## 运营配置接口

### 18. 获取运营配置
```
GET /api/v2/operations-config

Response:
{
  "logistics_profiles": [
    {
      "style_code": "ABC-001",
      "freight_template_name": "江浙沪包邮"
    }
  ],
  "pricing_rules": [
    {
      "style_code": "ABC-001",
      "begin_amount": 10,
      "unit_price": 99.00
    }
  ]
}
```

### 19. 更新运营配置
```
PUT /api/v2/operations-config
Content-Type: application/json

{
  "logistics_profiles": [...],
  "pricing_rules": [...]
}

Response: OperationsConfig
```

### 20. 上传运营配置Excel
```
POST /api/v2/operations-config/upload
Content-Type: multipart/form-data

file: <excel binary>

Response: OperationsConfig
```

### 21. 下载运营配置Excel
```
GET /api/v2/operations-config/download

Response: Excel file (application/vnd.openxmlformats...)
```

## 维护接口

### 22. 清理过期任务
```
POST /api/maintenance/cleanup
Content-Type: application/json

{
  "confirmation": "DELETE_EXPIRED_TASKS",
  "dry_run": true
}

Response: TaskCleanupReport
```

## 任务状态说明

- `CREATED` - 任务已创建
- `TITLE_SUBMITTED` - 标题工作流已提交
- `IMAGE_SUBMITTED` - 图片工作流已提交
- `DRAFT_READY` - 草稿已准备完成
- `PAYLOAD_PREPARED` - 发布参数已准备
- `READY_FOR_PUBLISH` - 准备发布
- `PUBLISHED` - 已发布

## 错误码说明

- `400` - 请求参数错误
- `404` - 任务不存在
- `409` - 状态冲突（任务已存在、状态转换非法）
- `422` - 校验失败（草稿校验、参数校验）
- `502` - 外部服务错误（百炼/Coze工作流、阿里API）
- `503` - 服务未配置
