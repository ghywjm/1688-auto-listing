# 1688 商品自动上架服务

本项目通过百炼生成标题、通过 Coze 处理商品图片，再由版本化属性工作流生成商品草稿，
使用 1688 实时 Schema 校验和组装发布参数，并在显式确认后执行正式发布。任务状态保存
在 SQLite，远程工作流 ID 和规范化结果按任务隔离保存；不再依赖 YAML、人工编辑等待或
本地审核页面。

## 环境要求

- Python 3.11+
- 可访问的属性工作流 HTTP 端点
- 生成标题时需要百炼 API Key 与应用 ID
- 处理图片时需要 Coze Access Token 与 Workflow ID
- 需要查询 Schema、上传图片或发布时，配置完整的 1688 开放平台凭证
- 可选：聚水潭开放平台凭证

安装开发环境：

```bash
python -m pip install -e ".[dev]"
cp .env.example .env
```

`.env` 至少需要 API 访问密钥：

```dotenv
AUTO_LISTING_API_KEY=replace-me
AUTO_LISTING_ATTRIBUTE_WORKFLOW_URL=https://workflow.example.com/attributes
ATTRIBUTE_WORKFLOW_API_KEY=
BAILIAN_API_KEY=
BAILIAN_APP_ID=
COZE_ACCESS_TOKEN=
COZE_WORKFLOW_ID=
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

标题和图片工作流保持原有异步接口，提交后按业务调度频率查询一次状态：

```text
POST /api/jobs/JOB-001/workflows/title/submit
POST /api/jobs/JOB-001/workflows/title/refresh
POST /api/jobs/JOB-001/workflows/images/submit
POST /api/jobs/JOB-001/workflows/images/refresh
```

如果图片位于服务端项目内的输入目录，可让服务自动扫描文件；调用方只传相对于
`AUTO_LISTING_INPUT_DIR` 的安全引用：

```text
POST /api/v2/tasks/JOB-001/workflows/title/submit-from-directory
POST /api/v2/tasks/JOB-001/workflows/images/submit-from-directory
```

百炼主图只在请求内存中编码为 Base64 Data URL，不上传 1688 相册，也不会把 Base64
写入任务产物。Coze 继续通过官方文件接口上传目录图片。

两条分支完成后继续调用：

```text
POST /api/v2/tasks/JOB-001/attribute-workflow/run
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

百炼标题和 Coze 图片可以独立启用。只要某个分支已经配置，属性流水线就要求该分支完成，
不会静默退化为商品名或占位图片。Coze 本地输入目录结构、请求字段和状态恢复规则见
[标题与图片工作流](docs/ai-workflows.md)。

属性接口请求体必须严格符合
[`AttributeWorkflowInputV1`](src/auto_listing/application/contracts.py)，外部端点响应必须严格
符合 `AttributeWorkflowOutputV1`。输入、输出或 Schema 摘要不一致时流程会阻断，不猜测字段。

`prepare-payload` 会在任务级临时目录中下载远程图片，完成上传计划和相册写入后立即释放；
最终发布必须提供与任务绑定的确认词：

```json
{"confirmation":"PUBLISH-JOB-001"}
```

该调用会执行真实的 1688 商品写入。发布前会校验草稿 revision、Schema hash 和 Payload
SHA-256；远程结果不确定时任务进入 `PUBLISH_UNKNOWN`，禁止自动重试。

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
- [属性工作流 v1 接入](docs/attribute-workflow-v1.md)
- [任务与中间产物保留策略](docs/retention-policy.md)
