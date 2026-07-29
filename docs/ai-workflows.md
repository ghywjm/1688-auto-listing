# 百炼标题与 Coze 图片工作流

## 定位

百炼标题和 Coze 图片是自动上架主链的核心能力。v2 删除的是 YAML Runner、人工审核页和
永久图片缓存，不删除这两个平台能力。平台调用位于 `adapters/`，编排只依赖
`application/ports.py` 中的 `BailianGateway` 与 `CozeGateway`。

## 配置

百炼标题：

```dotenv
BAILIAN_API_KEY=
BAILIAN_APP_ID=
AUTO_LISTING_BAILIAN_PROMPT=根据我输入参数生成标题
```

Coze 图片：

```dotenv
COZE_ACCESS_TOKEN=
COZE_WORKFLOW_ID=
AUTO_LISTING_COZE_BASE_URL=https://api.coze.cn
AUTO_LISTING_COZE_BOT_ID=
AUTO_LISTING_COZE_APP_ID=
AUTO_LISTING_INPUT_DIR=inputs
```

百炼和 Coze 可以独立启用，但同一平台的必需配置必须完整。Coze 的 `bot_id` 与 `app_id`
不能同时配置。密钥只存在于进程配置，不写入任务产物。

## 本地图片目录

目录提交接口从 `AUTO_LISTING_INPUT_DIR` 下解析安全的相对 `input_ref`，并自动发现：

```text
<product>/
  main/          # 必需，至少一张
  detail_image/  # 必需，至少一张
  comimage/      # 必需，至少一张
  sku/           # 可选
  moban/         # 必需，恰好一张
```

支持 `.jpg`、`.jpeg`、`.png`、`.webp`，递归发现、忽略其他格式并按相对路径稳定排序。
空文件和缺失的必需分类会在上传前被拒绝。

百炼标题只读取 `main/`。本地主图经 Pillow 校验后，仅在当前请求内存中转换为
Base64 Data URL；不会上传 1688 相册，也不会把 Base64 写入任务产物或日志。Coze 会把
目录中的本地图片上传为平台文件对象后再提交工作流。

## 接口

先创建 v2 任务：

```http
POST /api/v2/tasks
Content-Type: application/json

{"task_id":"JOB-001"}
```

提交百炼标题：

```http
POST /api/jobs/JOB-001/workflows/title/submit
Content-Type: application/json

{
  "image_url": ["https://example.com/main.jpg"],
  "product_info": "不锈钢保温杯，500ml",
  "current_title": "",
  "task_type": "generate",
  "max_results": 10,
  "top_k": 8,
  "candidate_count": 8,
  "brand_name": ""
}
```

提交 Coze 图片：

```http
POST /api/jobs/JOB-001/workflows/images/submit
Content-Type: application/json

{
  "category": "保温杯",
  "main_image": ["/absolute/input/main/01.jpg"],
  "detail_image": ["/absolute/input/detail_image/01.jpg"],
  "parameters": "500ml，银色",
  "comimage": ["/absolute/input/comimage/01.jpg"],
  "sku_info": [],
  "platform": "1688",
  "Product_Name": "不锈钢保温杯",
  "filename": "cup-001",
  "moban": "/absolute/input/moban/template.jpg"
}
```

从目录提交百炼标题：

```http
POST /api/v2/tasks/JOB-001/workflows/title/submit-from-directory
Content-Type: application/json

{
  "input_ref": "TEST-001-images",
  "product_info": "不锈钢保温杯，500ml",
  "current_title": "",
  "task_type": "generate",
  "max_results": 10,
  "top_k": 8,
  "candidate_count": 8,
  "brand_name": ""
}
```

从同一目录提交 Coze 图片：

```http
POST /api/v2/tasks/JOB-001/workflows/images/submit-from-directory
Content-Type: application/json

{
  "input_ref": "TEST-001-images",
  "category": "保温杯",
  "parameters": "500ml，银色",
  "platform": "1688",
  "Product_Name": "不锈钢保温杯",
  "filename": "cup-001"
}
```

查询一次状态：

```text
POST /api/jobs/JOB-001/workflows/title/refresh
POST /api/jobs/JOB-001/workflows/images/refresh
```

接口不在单次请求中长时间轮询。调用方根据返回的 `QUEUED`、`RUNNING`、`COMPLETED`、
`FAILED` 或 `CANCELLED` 决定何时再次查询。

## 幂等与恢复

每个分支保存：

```text
title|images/
  input.json
  submission_intent.json
  submission.json
  status.json
  raw_response.json
  normalized.json | groups.json
```

- 相同输入重复提交会返回已保存远程 ID，不重复创建平台任务。
- 已保存输入与新输入不一致时拒绝覆盖。
- 目录提交的输入快照保存 `input_ref` 和业务字段，不保存 Base64 或机器相关绝对路径。
- 远程提交前先保存意图；若只有意图而没有远程 ID，结果视为不确定并禁止自动重发。
- 完成结果经过严格解析后保存，进程重启后继续复用。
- Coze 输出同时兼容三元素计数和逐图中文标签，至少必须包含一张主图。

## 进入属性和发布链

属性流水线会读取完成后的标题候选与图片分组：

1. 百炼候选写入草稿 `title_candidates`，首个候选成为 `selected_title`。
2. Coze 图片写入 `main_images`、`detail_images` 和 `sku_images`。
3. 图片语义标签进入属性工作流，用于销售属性图片绑定。
4. 已配置的平台没有完成时，属性流水线返回阻断错误，不使用商品名或占位图降级。
5. `prepare-payload` 只在临时工作区下载这些 URL，上传 1688 相册后立即释放本地文件。
