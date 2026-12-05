# 1688 商品自动上架服务

当前生产主链以 Agent Session 为唯一创建入口。标题和属性由本地代码化能力执行，图片引用
独立 image-agent 项目构建同进程 LangGraph 子图，由上架父图保存断点并接收逐图审核。
三路汇合后生成草稿，进入发布确认。

浏览器使用一套 Web 工作区：任务列表、创建任务、执行工作台和运营配置。旧 `/api/jobs/*`、
目录提交、同步属性、full-pipeline、旧 Vue 页面和静态预览均已下线。

## 本地启动

首次安装：

```bash
cd "/Users/bln/1688商品发布/1688上架"
python -m venv .venv
.venv/bin/pip install -r requirements.txt
cd frontend && npm ci
```

后端和前端分别启动：

```bash
cd "/Users/bln/1688商品发布/1688上架"
./start_backend.sh
```

```bash
cd "/Users/bln/1688商品发布/1688上架"
./frontend/start.sh
```

访问 `http://127.0.0.1:8080/#/tasks`。后端默认监听 `127.0.0.1:4060`，健康检查为
`GET /health`。启动脚本读取项目根目录 `.env`，浏览器不保存 API Key。

![当前工作区](img.png)

## 必要配置

复制示例并填写真实配置：

```bash
cp .env.example .env
```

主要配置分组：

- 服务：`AUTO_LISTING_API_KEY`、输出目录、输入目录和请求体上限。
- 代码化标题：图搜、生意参谋、搜索建议服务以及模型配置。
- 代码化属性：同行属性异步服务、聚水潭、1688 类目与 Schema 凭证、相关性模型。
- 图片：`AUTO_LISTING_IMAGE_AGENT_SOURCE_DIR`、`AUTO_LISTING_IMAGE_AGENT_CONFIG`，以及生图模块自身的模型和 PostgreSQL 配置。
- 发布：1688 App Key、App Secret、Access Token、相册和运营工作簿。
- 模型重试：统一超时、指数退避和备用 OpenAI 兼容中转站。

浏览器自动化服务运行在运营电脑时，云端通过 Tailscale、WireGuard 等私网访问这些服务；
不要直接把自动化端口暴露到公网。

## Web 主流程

创建页左侧表单和右侧 AI 助手共用同一个草稿 Session。首次填写、上传素材或发送消息时按需
创建 Session；文字草稿用 revision 做 CAS 更新，素材选择后立即上传，因此刷新页面可以恢复
表单、素材、消息和待确认动作。

创建页面依次执行：

1. `POST /api/v2/agent/sessions` 创建 Session。
2. `PATCH /api/v2/agent/sessions/{session_id}/draft` 同步商品事实和发布策略。
3. `POST /api/v2/agent/sessions/{session_id}/assets` 分槽位上传主图、SKU 图、详情图、模板图和视频。
4. `POST /api/v2/agent/sessions/{session_id}/commit` 固化输入并创建 v2 任务。
5. `POST /api/v2/agent/sessions/{session_id}/runs` 启动 Agent Run。
6. 工作台读取任务、Run、事件、三路能力和待处理交互。
7. 单能力失败或等待人工处理时，只恢复对应能力，不重跑已完成分支。
8. 发布前确认通过 interaction 解析接口恢复同一个 Run。

AI 助手第一版可以检查输入缺口、查询任务进度和错误、修改草稿、创建任务，以及在服务端允许时
恢复或重试单能力、停止任务。查询直接返回；修改、创建、恢复、重试和停止会先持久化为待确认
动作，用户确认后才调用与页面按钮相同的命令服务。模型只解析白名单意图，不能直接执行业务；
发布、删除任务和修改运营配置仍使用原页面操作。

助手接口：

```text
GET  /api/v2/agent/sessions/{session_id}/messages
GET  /api/v2/agent/sessions/{session_id}/assistant/actions
POST /api/v2/agent/sessions/{session_id}/assistant/turns
POST /api/v2/agent/sessions/{session_id}/assistant/actions/{action_id}/confirm
POST /api/v2/agent/sessions/{session_id}/assistant/actions/{action_id}/cancel
```

创建 Session 的最小请求：

```json
{
  "action": "CREATE_LISTING",
  "product_name": "贝雷帽",
  "category_intent": "成人帽",
  "sku_colors": ["黑色", "米色"],
  "publish_policy": "CONFIRM_BEFORE_PUBLISH"
}
```

工作台读取与恢复接口：

```text
GET  /api/v2/tasks/{task_id}
GET  /api/v2/agent/sessions/{session_id}
GET  /api/v2/agent/runs/{run_id}
GET  /api/v2/agent/sessions/{session_id}/events
GET  /api/v2/agent/sessions/{session_id}/interactions
GET  /api/v2/agent/sessions/{session_id}/capabilities
POST /api/v2/agent/sessions/{session_id}/capabilities/{capability}/refresh
POST /api/v2/agent/sessions/{session_id}/capabilities/{capability}/resume
POST /api/v2/agent/sessions/{session_id}/capabilities/{capability}/retry
POST /api/v2/agent/sessions/{session_id}/interactions/{interaction_id}/resolve
```

`capability` 只接受 `title`、`attributes` 或 `images`。恢复操作复用已保存的远端任务 ID 和
checkpoint，禁止重复提交同一外部任务。

## 任务和发布接口

任务管理：

```text
GET    /api/v2/tasks
GET    /api/v2/tasks/{task_id}
PATCH  /api/v2/tasks/{task_id}/draft
POST   /api/v2/tasks/{task_id}/stop
DELETE /api/v2/tasks/{task_id}
GET    /api/v2/tasks/{task_id}/events
```

Agent 正常运行会自动完成草稿汇合、发布参数准备和发布确认。下列 v2 接口保留给人工维护和
故障排查：

```text
POST /api/v2/tasks/{task_id}/assemble-draft
POST /api/v2/tasks/{task_id}/videos
POST /api/v2/tasks/{task_id}/prepare-payload
GET  /api/v2/tasks/{task_id}/payload
GET  /api/v2/tasks/{task_id}/validation
POST /api/v2/tasks/{task_id}/publish
```

发布成功后任务返回 `published_item_id` 和 `product_url`。`PUBLISH_UNKNOWN` 表示远端结果
不确定，必须先到 1688 后台核对，不能自动重试发布。

## 运营配置

`config/operations.xlsx` 由运营配置页维护：

- `pricing_rules`：按款式编码配置数量报价阶梯。
- `logistics_profiles`：按款式编码匹配运费模板。

页面通过 `/api/v2/operations-config` 读取和保存，也支持 Excel 导入导出。任务汇合时锁定
工作簿摘要，恢复任务不会静默换用后来修改的配置。

## 测试

```bash
.venv/bin/python -m compileall -q src
.venv/bin/pytest -q
cd frontend && npm run build
git diff --check
```

单元测试和构建成功只证明代码契约；真实发布验收仍需要可用的本地自动化登录态、模型额度、
1688 Token 和生图原始响应。

## 云端部署

云服务器部署使用 Docker Compose，Nginx 托管前端并在服务端注入 API Key，FastAPI 只暴露
在容器网络中。完整步骤见 [阿里云 ECS 部署](docs/deployment-aliyun.md)。

```bash
docker compose build
docker compose up -d
docker compose ps
```

详细设计：

- [生产链路迁移说明](docs/migration-v2.md)
- [标题、属性与图片能力](docs/ai-workflows.md)
- [代码化属性工作流](docs/attribute-workflow-v2.md)
- [任务与产物保留策略](docs/retention-policy.md)
