# 1688 商品自动上架服务

当前生产主链以 Agent Session 为唯一创建入口。标题和属性以原生 LangGraph 子图接入上架父图，共用持久化并隔离内部状态；
商品图片可手动管理，也可通过独立生图 API 2.0 制作。生图任务单独持久化与后台查询，
通过接口整轮审核后导入成品，再确认商品资料、组装草稿和发布。

运营工作台在 [frontend/](frontend/)，使用 React 19、TypeScript、Vite、HeroUI、Tailwind CSS 和 TanStack Query。
顶部导航保留任务、任务详情、商品资料、生图审核、组装、发布结果和运营配置七个入口。

## 本地启动

首次安装：

```bash
cd "/absolute/path/to/1688上架"
python -m venv .venv
.venv/bin/pip install -r requirements.txt
```

启动后端：

```bash
cd "/absolute/path/to/1688上架"
./start_backend.sh
```

后端默认监听 `127.0.0.1:4060`，健康检查为 `GET /health`。启动脚本读取项目根目录 `.env`。
业务请求使用 `X-API-Key` 或 Bearer Token 鉴权。工作台开发代理在服务端读取同一份 `.env` 并注入密钥。

另开终端，在项目根目录使用 Node.js 24 启动工作台。

```bash
cd frontend
npm ci
npm run dev
```

打开 `http://127.0.0.1:8080/`。原有七个 `.html` 地址和 `?task_id=...` 链接仍可使用。
正式工程独立构建，不需要运行原静态页面的代理。浏览器审核草稿按来源隔离，切换端口前请先处理原页面未提交的图片决定。

### 本地 PostgreSQL 与多店铺

`AUTO_LISTING_DATABASE_URL` 留空时继续使用 SQLite 和原有数据。使用本机已有的 PostgreSQL 账号时，在本地 `.env` 中设置 `AUTO_LISTING_DATABASE_URL=postgresql://已有用户:密码@127.0.0.1:15432/bi`。连接信息只保留在本地，用户名和密码中的特殊字符需做 URL 编码。

首次启动会在 `bi` 的 `listing_agent` 中创建 16 张业务表和 4 张图检查点表。所有应用连接的 `search_path` 只包含该 Schema。初始化需要建 Schema 和表的权限，不创建角色，不修改数据库或角色的默认搜索路径。结构已就绪时，启动只检查版本并保留店铺设置。日常运行的已有账号需要能连接 `bi`、使用 `listing_agent`，并能读写该 Schema 中的表、使用其中的序列。

结构版本 2 会为 `listing_agent`、全部业务表、检查点表及其字段写入中文注释。已有版本 1 的库首次升级时需要使用有权为这些对象添加注释的账号。升级完成后重启不会重复写入注释。

历史 SQLite 数据不迁移、不删除。新任务的输入、输出文件分别保存在 `inputs/listing_agent/` 和 `output/listing_agent/` 下。备份时需同时保留数据库和文件，数据库内含店铺密钥。

1. 首次启动登记「巨妙」(`jumiao`)，从环境读取原飞书来源，自动接收默认暂停。飞书按 Base Token 和数据表 ID 定位，表名变更不影响来源。
2. 在顶部「店铺管理」添加店铺，填写固定编号、名称、飞书 Base Token、表 ID 和已接收复选框列名。新商品保持未勾选，成功建任务后由后台勾选。应用 ID 和密钥同时留空可共用环境中的飞书应用。更换独立应用时需要同时填写新密钥，清空应用 ID 可恢复共享。同一来源表不能重复绑定，新增店铺无需建表或重启。
3. 店铺目录使用 `/api/v2/listing-shops`。使用独立 OAuth 服务时，巨妙沿用 `ALIBABA_MEMBER_ID`，其他已登记店铺在生产环境设置 `ALIBABA_SHOP_MEMBER_IDS='{"shop_two":"member-2"}'`，更新后重建后端容器。映射键为固定的 `shop_id`，值为授权服务中的 1688 会员编号。每次 1688 请求均按店铺向授权服务读取当前令牌。独立录入的 `POST /api/v2/shops` 凭证优先，停用后不会自动回退。巨妙沿用 `config/operations.xlsx`，其他店铺独立保存到 `config/shops/<shop_id>/operations.xlsx`，可下载空模板。
4. B 模式下，切店只改变当前工作台查看和操作的范围。后台在 `AUTO_LISTING_FEISHU_ENABLED=true` 时轮询已启用接收、来源配置完整并已关联账号的店铺，共享并发额度。**同一张飞书表请只启用一个接收实例**，云端使用期间保持本地接收关闭。

工作台为业务请求自动附加 `?shop_id=...`，未传时默认巨妙。跨店资源返回 404，停用店铺返回 409。店铺选择用于业务隔离，API Key 仍为整个工作台共用的管理权限。网页批量清理只作用于当前店，命令行 `cleanup` 覆盖所有店铺。

### 本机 Docker 图搜读取产品图

上架后端和 `1688-worker` 在同一台 Mac 上运行时，标题图搜使用会话主图的绝对路径。在图搜项目 `1688_AItitle` 的 `.env` 中配置只读挂载，使这个路径在容器内也指向同一张图。

```dotenv
COMPOSE_FILE="docker-compose.yml:/absolute/path/to/1688上架/deploy/compose.image-search-local.yml"
LISTING_SESSION_ASSET_DIR="/absolute/path/to/1688上架/output/.state/session_assets"
```

将两处 `/absolute/path/to/1688上架` 替换为项目的实际绝对路径。PostgreSQL 模式将挂载路径改为 `output/listing_agent/.state/session_assets`。自定义输出目录时替换其中的 `output`。启动上架后端后，在图搜项目目录执行 `docker compose up -d 1688-worker` 即可应用挂载。跨机器部署使用素材下载地址。[云端部署说明](docs/deployment-aliyun.md)

## 必要配置

复制示例并填写真实配置：

```bash
cp .env.example .env
```

主要配置分组：

- 服务：`AUTO_LISTING_API_KEY`、输出目录、输入目录和请求体上限。
- 代码化标题使用图搜、生意参谋和搜索建议服务。
- 代码化属性使用同行属性异步服务、聚水潭、1688 类目与 Schema 凭证。
- `LISTING_MODEL` 统一设置关键词解析、视觉审词、关键词规划、标题生成与质检、槽位修复及同行属性筛选的模型。超时、限流等通道故障依次切到 `LISTING_MODEL_FALLBACK_*`（星池）、`LISTING_MODEL_FALLBACK_2_*`（GalaxyData），跳过缺少地址或密钥的通道。会话助手仍独立使用 `MODEL_FALLBACK_*`。
- 图片：`AUTO_LISTING_IMAGE_SERVICE_BASE_URL` 与 `AUTO_LISTING_IMAGE_SERVICE_API_TOKEN` 成对配置独立生图服务；后台间隔由 `AUTO_LISTING_IMAGE_SERVICE_POLL_SECONDS` 配置。留空时手动管理图片。
- 飞书自动入队默认关闭。将 `AUTO_LISTING_FEISHU_ENABLED` 设为 `true` 并配置来源表后，后端启动时立即检查一次，之后默认每 10 分钟检查一次。运营填齐名称（也支持列名「名称（聚水潭款式编码）」）、产品图、细节图、SKU、SKU 图片、类目、参数规格，并留空「复选框」。飞书领取不读取或上传视频。有名额时每店每轮最多接收一件商品，成功创建任务后自动勾选该行。缺资料的行等待补齐，「文本」列可空。[飞书自动入队方案](docs/design/2026-12-10-feishu-auto-intake.md)
- 发布：1688 App Key、App Secret、Access Token、相册和运营工作簿。
- 模型重试：统一超时、指数退避和备用 OpenAI 兼容中转站。

浏览器自动化服务运行在运营电脑时，云端通过 Tailscale、WireGuard 等私网访问这些服务；
不要直接把自动化端口暴露到公网。

## Session 与任务接口

商品资料与 AI 助手共用同一个草稿 Session。文字草稿使用 revision 做 CAS 更新，
素材、消息、待确认动作和执行状态持久化到服务端，供后续客户端恢复。

调用顺序：

1. `POST /api/v2/agent/sessions` 创建 Session。
2. `PATCH /api/v2/agent/sessions/{session_id}/draft` 同步商品事实和发布策略。
3. `POST /api/v2/agent/sessions/{session_id}/assets` 分槽位上传商品原图、SKU 图、细节图和视频；选择生图时确认正面图、原图用途及逐视觉规格依据。
4. `POST /api/v2/agent/sessions/{session_id}/commit` 固化输入并创建 v2 任务。
5. `POST /api/v2/agent/sessions/{session_id}/runs` 启动 Agent Run。
6. 读取任务、Run、事件、标题与属性能力和待处理交互；独立生图任务通过接口审核、返工并导入成品，图片待审不阻断标题和属性。
7. 单能力失败或等待人工处理时，只恢复对应能力，不重跑已完成分支。
8. 自动处理后在草稿组装前统一补全、编辑和确认完整商品资料；确认后父图继续组装、准备与发布。生图审核不等于商品发布。

AI 助手第一版可以检查输入缺口、查询任务进度和错误、修改草稿、创建任务，以及在服务端允许时
恢复或重试单能力、停止任务。查询直接返回；修改、创建、恢复、重试和停止会先持久化为待确认
动作，用户确认后才调用命令服务。模型只解析白名单意图，不能直接执行业务；
发布、删除任务和修改运营配置使用各自的业务接口。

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

任务读取与恢复接口：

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

创建意图和命令写入会话数据库，原始输入、成品及平台上传副本进入任务产物目录。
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

商品资料和父图推进使用下列 v2 接口：

```text
GET   /api/v2/tasks/{task_id}/review
PATCH /api/v2/tasks/{task_id}/review
POST  /api/v2/tasks/{task_id}/review/media
POST  /api/v2/agent/sessions/{session_id}/capabilities/{capability}/resume
POST  /api/v2/tasks/{task_id}/review/candidates/{capability}/adopt
POST  /api/v2/tasks/{task_id}/review/confirm
POST  /api/v2/tasks/{task_id}/review/publish
```

`resume` 每个失败能力最多人工发起一次，重试成功步骤复用，结果仅存候选；采用候选需携带
`expected_revision`。重试期间可保存资料，不能确认继续。
`review/confirm` 携带 `expected_revision` 与 `confirmed=true`，返回 202 和 Run ID。仅草稿任务会停在发布准备完成，其他策略可继续正式发布。
点击“发布到 1688”调用 `review/publish`，明确授权正式发布，并将仅草稿任务切换为确认后发布。版本变化或平台校验失败时返回商品资料处理。
维护用组装、准备、视频、参数读取接口保留，不能绕过商品资料确认授权。
标题与属性断点由父图统一保存，旧独立图断点不自动迁移或重跑，已有任务资料和素材保留。

发布成功后任务返回 `published_item_id` 和 `product_url`。`PUBLISH_UNKNOWN` 表示远端结果
不确定，必须先到 1688 后台核对，不能自动重试发布。

## 运营配置

`config/operations.xlsx` 通过运营配置接口维护：

- `pricing_rules`：按款式编码配置数量报价阶梯。
- `logistics_profiles`：按款式编码匹配运费模板。

通过 `/api/v2/operations-config` 读取和保存，也支持 Excel 导入导出。任务汇合时锁定
工作簿摘要，恢复任务不会静默换用后来修改的配置。

## 测试

```bash
.venv/bin/python -m compileall -q src
.venv/bin/pytest -q
git diff --check
```

单元测试成功只证明代码契约；真实发布验收仍需要可用的本地自动化登录态、模型额度、
1688 Token 和商品素材。

## 云端部署

云服务器部署使用 Docker Compose，Nginx 提供工作台构建产物、转发 API 并在服务端注入 API Key，FastAPI 只暴露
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
