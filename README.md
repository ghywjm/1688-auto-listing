# 1688 商品自动上架服务

## 生产部署

首版生产环境使用 Docker Compose：Nginx 提供 Vue 页面并在服务端注入 API Key，FastAPI
只暴露在容器内网，SQLite、任务输入、任务产物和运营工作簿均挂载到宿主机。完整步骤见
[阿里云 ECS 首版部署](docs/deployment-aliyun.md)。

```bash
cp .env.example .env
# 填写 .env 后
docker compose build
docker compose up -d
```

## 快速测试

./test_full_pipeline.sh

### 服务管理

```bash
# 启动服务
./manage_service.sh start

# 查看状态
./manage_service.sh status

# 停止服务
./manage_service.sh stop

# 重启服务
./manage_service.sh restart

# 清理所有相关进程
./manage_service.sh clean



pkill -f "auto-listing serve"

python -m auto_listing.app serve


npm --prefix frontend run dev
```

./start_backend.sh restart

./frontend/start.sh


### 运行测试

```bash
# 完整测试流程（新终端）
./test_full_pipeline.sh
```

详细说明见 [测试流

📝 标题工作流测试（完全正确版本）

  1. 创建任务（已完成）✅

  TASK_ID="TEST-TITLE-002"

  curl -X POST "http://127.0.0.1:4060/api/v2/tasks" \
    -H "X-API-Key: $AUTO_LISTING_API_KEY" \
    -H "Content-Type: application/json" \
    -d "{\"task_id\": \"$TASK_ID\"}" | jq '.'

  2. 提交标题工作流

  curl -X POST "http://127.0.0.1:4060/api/v2/tasks/$TASK_ID/workflows/title/submit-from-directory" \
    -H "X-API-Key: $AUTO_LISTING_API_KEY" \
    -H "Content-Type: application/json" \
    -d '{"input_ref": "TEST-001-images"}' | jq '.'

  3. 查询标题状态（注意路径变化！）

  # 等待 30-60 秒后查询
  curl -X POST "http://127.0.0.1:4060/api/jobs/$TASK_ID/workflows/title/refresh" \
    -H "X-API-Key: $AUTO_LISTING_API_KEY" | jq '.'

  4. 查看标题结果

  cat "data/tasks/$TASK_ID/title_result.json" | jq '.'



📊 属性工作流测试（正确版本）

  1. 创建任务

  TASK_ID="TEST-ATTR-002"

  curl -X POST "http://127.0.0.1:4060/api/v2/tasks" \
    -H "X-API-Key: $AUTO_LISTING_API_KEY" \
    -H "Content-Type: application/json" \
    -d "{\"task_id\": \"$TASK_ID\"}" | jq '.'

  2. 提交属性工作流（从目录）

  curl -X POST "http://127.0.0.1:4060/api/v2/tasks/$TASK_ID/workflows/attributes/submit-from-directory" \
    -H "X-API-Key: $AUTO_LISTING_API_KEY" \
    -H "Content-Type: application/json" \
    -d "{
      \"input_ref\": \"TEST-001-images\",
      \"product_code\": \"$TASK_ID\"
    }" | jq '.'

  3. 查询属性状态（每30秒查询一次）

  curl -X POST "http://127.0.0.1:4060/api/v2/tasks/$TASK_ID/workflows/attributes/refresh" \
    -H "X-API-Key: $AUTO_LISTING_API_KEY" | jq '.'

  4. 查看属性结果

  cat "data/tasks/$TASK_ID/attribute_result.json" | jq '.'


# 图片：
  TASK_ID="TEST-IMAGE-001"

  # 直接重新提交（幂等操作）
  curl -X POST "http://127.0.0.1:4060/api/v2/tasks/$TASK_ID/workflows/images/submit-from-directory" \
    -H "X-API-Key: $AUTO_LISTING_API_KEY" \
    -H "Content-Type: application/json" \
    -d '{"input_ref": "TEST-001-images"}' | jq '.'

  然后继续查询状态：

  # 每30秒查询一次
  curl -X POST "http://127.0.0.1:4060/api/jobs/$TASK_ID/workflows/images/refresh" \
    -H "X-API-Key: $AUTO_LISTING_API_KEY" | jq '.'






## 项目简介

## 项目简介

本项目并行调用百炼标题应用、Coze 图片工作流和百炼属性应用，在三路结果全部完成后读取
运营 Excel，使用最新 1688 Schema 合并商品草稿。图片上传到 1688 相册后，系统会携带正式
图片 URL 再次调用 `getSubSchema`，只有最终 Schema 稳定且 Payload 校验通过才允许发布。
任务状态保存在 SQLite，远程工作流 ID、运营快照和规范化结果按任务隔离保存。

## 环境要求

- Python 3.11+
- 标题百炼应用的 API Key 与应用 ID
- 属性百炼应用的独立 API Key 与应用 ID
- 处理图片时需要 Coze Access Token 与 Workflow ID
- 需要查询 Schema、上传图片或发布时，配置完整的 1688 开放平台凭证
- 运营维护的 `config/operations.xlsx`
- 可选：聚水潭开放平台凭证

安装开发环境：

```bash
python -m pip install -e ".[dev]"
cp .env.example .env
```

主工作区和其下所有 Git worktree 自动共享主项目根目录的同一份 `.env`，无需复制配置或创建
软链接。

`.env` 至少需要 API 访问密钥：

```dotenv
AUTO_LISTING_API_KEY=replace-me
BAILIAN_API_KEY=
BAILIAN_APP_ID=
BAILIAN_ATTRIBUTE_API_KEY=
BAILIAN_ATTRIBUTE_APP_ID=
COZE_ACCESS_TOKEN=
COZE_WORKFLOW_ID=
AUTO_LISTING_OPERATIONS_WORKBOOK=config/operations.xlsx
AUTO_LISTING_INPUT_DIR=inputs
```

1688 能力要求以下三项同时存在，缺少任意一项时服务会拒绝以半配置状态启动：

```dotenv
ALIBABA_APP_KEY=
ALIBABA_APP_SECRET=
ALIBABA_ACCESS_TOKEN=
```

## 启动与验证

```bash
python -m auto_listing.app serve
curl http://127.0.0.1:4060/health
```

除健康检查外，请求必须携带下列任一认证头：

```text
Authorization: Bearer <AUTO_LISTING_API_KEY>
X-API-Key: <AUTO_LISTING_API_KEY>
```

服务默认不公开 OpenAPI、Swagger 或审核页面。

## v2 主流程

创建任务：

```http
POST /api/v2/tasks
Content-Type: application/json

{"task_id":"JOB-001"}
```

三个工作流都使用异步提交/单次刷新模式。服务端请求内不睡眠轮询：

```text
POST /api/jobs/JOB-001/workflows/title/submit
POST /api/jobs/JOB-001/workflows/title/refresh
POST /api/jobs/JOB-001/workflows/images/submit
POST /api/jobs/JOB-001/workflows/images/refresh
POST /api/v2/tasks/JOB-001/workflows/attributes/submit-from-directory
POST /api/v2/tasks/JOB-001/workflows/attributes/refresh
```

如果图片位于服务端项目内的输入目录，可让服务自动扫描文件；调用方只传相对于
`AUTO_LISTING_INPUT_DIR` 的安全引用：

```text
POST /api/v2/tasks/JOB-001/workflows/title/submit-from-directory
POST /api/v2/tasks/JOB-001/workflows/images/submit-from-directory
POST /api/v2/tasks/JOB-001/workflows/attributes/submit-from-directory
```

百炼主图只在请求内存中编码为 Base64 Data URL，不上传 1688 相册，也不会把 Base64
写入任务产物。标题和属性分支复用同一 `main/` 目录；属性分支将图片映射为
`image: {"url": [...]}`，并补充 `lieu` 与 `product_name`。Coze 继续通过官方文件接口上传
目录图片。

三条分支都返回 `COMPLETED` 且完成规范化后继续调用：

```text
POST /api/v2/tasks/JOB-001/assemble-draft
POST /api/v2/tasks/JOB-001/prepare-payload
POST /api/v2/tasks/JOB-001/publish
GET  /api/v2/tasks/JOB-001
GET  /api/v2/tasks/JOB-001/events
GET  /api/v2/tasks/JOB-001/payload
GET  /api/v2/tasks/JOB-001/validation
```

仍在迁移的调用方可以使用下列兼容路径；它们只委托给同一套 v2 服务，不会恢复旧
`JobStore`、人工草稿或审核页面：

```text
GET  /api/jobs/JOB-001
POST /api/jobs/JOB-001/prepare-payload
GET  /api/jobs/JOB-001/payload
GET  /api/jobs/JOB-001/validation
```

V2 草稿汇合只有在标题、图片、属性和 1688 凭证全部装配时启用；任何分支缺失都不会静默
退化为商品名、占位图片或旧同步属性端点。Coze 本地输入目录结构、请求字段和状态恢复规则见
[标题与图片工作流](docs/ai-workflows.md)。

属性开始节点输入必须严格符合 `AttributeWorkflowTaskInputV2`，百炼 Responses API 的
`output_text` 必须是单一 JSON 对象并符合 `AttributeWorkflowOutputV2`。详情见
[属性工作流 V2 接入](docs/attribute-workflow-v2.md)。

## 运营 Excel

`AUTO_LISTING_OPERATIONS_WORKBOOK` 指向一份固定两表工作簿，前端“运营配置”页可直接维护：

- `pricing_rules`：数量报价阶梯，数量递增时单价不得上升；
- `logistics_profiles`：按款式编码匹配 1688 店铺中的运费模板名称。

生产部署挂载并持久化 `config/operations.xlsx`。工作簿必须且只能包含上述两张表。

表头必须完全匹配，未知列会阻断。运营表不允许保存重量、长度、宽度或高度；这些值始终来自
属性结果 `sku_table`，并被解释为每个 SKU 最终打包后的发货件重尺。匹配成功后会锁定工作簿
SHA-256 和有效 profile，同一任务恢复时不采用后来修改的 Excel。

报价方式只认属性结果中的 `quotation_type.value`：

- `1` 按规格报价：最终提交 `skuTable`，不提交 `priceRange`；
- `2` 按数量报价：最终提交运营 `priceRange` 和 `totalSales`，不提交 `skuTable`。

`prepare-payload` 会在任务级临时目录中下载远程图片，完成上传计划和相册写入后立即释放；
最终发布必须提供与任务绑定的确认词：

```json
{"confirmation":"PUBLISH-JOB-001"}
```

该调用会执行真实的 1688 商品写入。发布前会校验草稿 revision、图片绑定后的最终 Schema
hash、运营工作簿 SHA-256 和 Payload SHA-256；远程结果不确定时任务进入
`PUBLISH_UNKNOWN`，禁止自动重试。

## 无状态工作流辅助接口

外部属性工作流可调用：

```text
POST /workflow/1688/category/search
POST /workflow/1688/schema/get
POST /workflow/1688/schema/subschema
POST /workflow/1688/logistics/addresses/list
POST /workflow/1688/logistics/freight-templates/list
POST /workflow/1688/logistics/freight-templates/details
POST /workflow/jushuitan/sku/query
```

这些接口不维护任务状态，只负责把受控的外部查询结果转换为稳定契约。

## 生命周期清理

默认先预演：

```bash
python -m auto_listing.app cleanup
```

确认后实际清理：

```bash
python -m auto_listing.app cleanup \
  --execute \
  --confirmation DELETE_EXPIRED_TASKS \
  --limit 100
```

`PUBLISHING` 和 `PUBLISH_UNKNOWN` 不会自动删除。完整规则见
[任务与中间产物保留策略](docs/retention-policy.md)。

## 质量门禁

```bash
ruff format --check src tests
ruff check src tests
mypy src
pytest --cov=auto_listing --cov-report=term-missing --cov-fail-under=80
```

测试使用假客户端和 `MockTransport`，不调用真实工作流或 1688 写接口。

## 文档

- [v2 架构与依赖规则](docs/architecture-v2.md)
- [从旧版迁移到 v2](docs/migration-v2.md)
- [百炼标题与 Coze 图片工作流](docs/ai-workflows.md)
- [属性工作流 V2 接入](docs/attribute-workflow-v2.md)
- [任务与中间产物保留策略](docs/retention-policy.md)
