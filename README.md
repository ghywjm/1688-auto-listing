# 1688 商品自动上架服务

当前生产主链以 Agent Session 为唯一创建入口。标题和属性由本地代码化能力执行；
商品图片可手动管理，也可通过独立生图 API 2.0 制作。生图任务单独持久化与后台查询，
在工作台整轮审核后导入成品，再确认商品资料、组装草稿和发布。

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
- 图片：`AUTO_LISTING_IMAGE_SERVICE_BASE_URL` 与 `AUTO_LISTING_IMAGE_SERVICE_API_TOKEN` 成对配置独立生图服务；后台间隔由 `AUTO_LISTING_IMAGE_SERVICE_POLL_SECONDS` 配置。留空时手动管理图片。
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
3. `POST /api/v2/agent/sessions/{session_id}/assets` 分槽位上传商品原图、SKU 图、细节图和视频；选择生图时确认正面图、原图用途及逐视觉规格依据。
4. `POST /api/v2/agent/sessions/{session_id}/commit` 固化输入并创建 v2 任务。
5. `POST /api/v2/agent/sessions/{session_id}/runs` 启动 Agent Run。
6. 工作台读取任务、Run、事件、标题与属性能力和待处理交互；独立生图任务在工作台审核、返工并导入成品，图片待审不阻断标题和属性。
7. 单能力失败或等待人工处理时，只恢复对应能力，不重跑已完成分支。
8. 自动处理后在商品表单确认完整资料并组装草稿，准备发布参数后明确发布。生图审核不等于商品发布。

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
POST /api/v2/agent/sessions/{session_id}/capabilities/{capability}/resume
POST /api/v2/agent/sessions/{session_id}/interactions/{interaction_id}/resolve
```

`capability` 只接受 `title`、`attributes`。生图使用独立版本与命令接口，查询不能代替恢复命令。

## 独立生图 API 2.0

```text
GET  /api/v2/image-service/capabilities
GET / POST /api/v2/tasks/{task_id}/image-generations
GET / POST /api/v2/tasks/{task_id}/image-generations/{revision}/review
POST /api/v2/tasks/{task_id}/image-generations/{revision}/stop
POST /api/v2/tasks/{task_id}/image-generations/{revision}/resume
POST /api/v2/tasks/{task_id}/image-generations/{revision}/manual
PUT  /api/v2/tasks/{task_id}/image-generations/{revision}/bindings
POST /api/v2/tasks/{task_id}/image-generations/{revision}/adopt
GET  /api/v2/tasks/{task_id}/image-generations/{revision}/images/{image_id}
GET  /api/v2/tasks/{task_id}/image-generations/{revision}/originals/{image_id}
```

创建意图和命令写入 Session SQLite；原始输入、成品及平台上传副本进入任务产物目录。
审核绑定当前 token、轮次与候选版本，一次提交覆盖全部未定稿图。SKU 映射明确选择稳定视觉规格，
支持一个视觉规格对应多个尺码，不能按颜色文本猜配。人工修改过的 images／skus 采用整组保护。
停止后的旧版本或历史成品保留查看，历史版本必须明确采用；新版本创建前旧任务需结束或停止确认。

生图内部允许未决请求切备用服务；同端点重发需要用户勾选费用确认。
网络重连只查询原任务，已持久接受的原命令按原键重提，不自动生成新的恢复命令。
原图下载和转换失败只重做本地导入。删除任务前必须确认远端生图不再执行。
品牌卡、Coze、嵌入源码和生图模型配置不在上架侧恢复。

接入与验证范围见 [上架侧实施记录](docs/plans/2026-12-07-image-api-listing-implementation.md)。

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

商品资料工作表单负责确认、草稿组装、参数准备及明确发布。下列 v2 接口保留给人工维护和故障排查：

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
1688 Token 和商品素材。

## 云端部署

云服务器部署使用 Docker Compose，Nginx 托管前端并在服务端注入 API Key，FastAPI 只暴露
在容器网络中。完整步骤见 [阿里云 ECS 部署](docs/deployment-aliyun.md)。

```bash
docker compose build
docker compose up -d
docker compose ps
```

详细设计：

- [图片生成回退与清理记录](docs/audits/2026-12-05-image-generation-cleanup.md)
- [标题、属性与图片能力](docs/ai-workflows.md)
- [代码化属性工作流](docs/attribute-workflow-v2.md)
- [任务与产物保留策略](docs/retention-policy.md)
