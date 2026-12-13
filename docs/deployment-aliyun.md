# 阿里云 ECS API 服务部署

本方案面向混合部署：云服务器运行一个 Nginx API 网关容器和一个 FastAPI 后端容器，浏览器自动化服务继续运行在运营电脑。云端与运营电脑必须先加入同一个 Tailscale、WireGuard 等私网，禁止把自动化服务端口直接暴露到公网。

网关镜像在 Node 构建阶段从 `frontend/` 安装锁定依赖、执行类型检查并构建工作台。运行时由 Nginx 提供页面和转发 API，后端端口不对公网开放。

> 网关会注入 API Key，能够访问网关的人具有业务操作权限。保留现有 ECS 安全组与私网限制；不要将网关公开给未授权访问者。

## 1. ECS 与目录准备

服务器需安装 Docker Engine 和 Docker Compose 插件。将代码放到固定目录后执行：

```bash
cd /opt/1688-auto-listing
cp .env.example .env
mkdir -p data/output data/inputs config
sudo chown -R 10001:10001 data config
chmod 600 .env
```

仓库中的 `config/operations.xlsx` 是当前运营工作簿；首次部署前确认它已存在。后续接口修改会直接写入这个挂载目录，升级镜像不会覆盖。

## 2. 填写生产环境变量

编辑 `.env`，至少填入以下能力对应的真实凭证：

```dotenv
AUTO_LISTING_API_KEY=<使用 openssl rand -hex 32 生成>
# 标题和属性共用模型名称。主通道须允许后端 SDK 接入。
LISTING_MODEL=gpt-6.3-astra
LISTING_MODEL_BASE_URL=https://xingchiapi.com/v1
LISTING_MODEL_PROTOCOL=responses
LISTING_MODEL_API_KEY=
# 星池要求特定客户端请求头时，按实际授权配置填写；空对象表示未配置。
LISTING_MODEL_HEADERS='{}'
# 主通道密钥留空时直接调用 Galaxy Data 的 Chat Completions。
LISTING_MODEL_FALLBACK_BASE_URL=https://api.galaxydata.pro/v1
LISTING_MODEL_FALLBACK_API_KEY=

# 会话助手独立使用以下模型通道。
OPENAI_API_KEY=
OPENAI_BASE_URL=
ASSISTANT_MODEL=qwen3.6-plus
MODEL_FALLBACK_BASE_URL=https://gpt.wlc-fyj.asia/v1
MODEL_FALLBACK_API_KEY=
MODEL_FALLBACK_MODEL=

# 独立生图 API 配置；不使用时可留空。
AUTO_LISTING_IMAGE_SERVICE_BASE_URL=
AUTO_LISTING_IMAGE_SERVICE_API_TOKEN=
ALIBABA_APP_KEY=
ALIBABA_APP_SECRET=
ALIBABA_ACCESS_TOKEN=

# 飞书自动入队默认关闭；启用前配置有权限访问来源表的应用凭证。
AUTO_LISTING_FEISHU_ENABLED=false
AUTO_LISTING_FEISHU_APP_ID=
AUTO_LISTING_FEISHU_APP_SECRET=
AUTO_LISTING_FEISHU_BASE_TOKEN=
AUTO_LISTING_FEISHU_TABLE_ID=
AUTO_LISTING_FEISHU_READY_FIELD=复选框
AUTO_LISTING_FEISHU_POLL_SECONDS=120
AUTO_LISTING_FEISHU_MAX_ACTIVE_TASKS=3

# API 网关入口；可绑定指定内网地址。
WEB_PORT=80
AUTO_LISTING_PUBLIC_BASE_URL=https://<云端域名>

# 运营电脑的私网地址和各自动化服务密钥。
IMAGE_SEARCH_BASE_URL=http://<运营电脑私网IP>:3000
IMAGE_SEARCH_API_TOKEN=
SYCM_BASE_URL=http://<运营电脑私网IP>:5090
SYCM_API_TOKEN=
SUGGEST_BASE_URL=http://<运营电脑私网IP>:8000
SUGGEST_API_KEY=
PEER_ATTRIBUTE_BASE_URL=http://<运营电脑私网IP>:<同行属性服务端口>
PEER_ATTRIBUTE_API_KEY=

# 模型调用统一超时与重试。
MODEL_REQUEST_TIMEOUT_SECONDS=360
MODEL_RETRY_MAX_ATTEMPTS=3
```

不要把 `.env` 上传到 Git、镜像仓库、工单或聊天记录。修改 API Key 后需要同时重启后端与 API 网关容器，Compose 会把同一个值分别交给后端校验和 Nginx 注入。

云服务器应能通过私网访问上述本地服务。本机休眠、关机、断网或浏览器服务未启动时，依赖它们的能力会进入等待或失败状态，云端任务查询接口仍可访问。

部署前从云服务器逐项检查私网连通性，路径按各服务真实健康接口填写：

```bash
curl --fail http://<运营电脑私网IP>:3000/health
curl --fail http://<运营电脑私网IP>:5090/health
curl --fail http://<运营电脑私网IP>:<同行属性服务端口>/healthz
```

标题图搜服务只接受图片 URL 或该服务机器上的本地路径。配置 `AUTO_LISTING_PUBLIC_BASE_URL` 后，标题节点会把云容器中的 Session 主图路径转换成同源素材 URL；本地图搜服务通过该 URL 下载图片。素材接口仍经过 API 网关 的服务端 API Key 注入，不在浏览器或 URL 中暴露密钥。

## 3. 校验并启动

```bash
AUTO_LISTING_API_KEY="$(sed -n 's/^AUTO_LISTING_API_KEY=//p' .env)" docker compose config >/dev/null
docker compose build --pull
docker compose up -d
docker compose ps
curl --fail http://127.0.0.1/health
```

工作台入口为 `http://<ECS 地址>/`，API 入口为同源的 `/api/v2/`。ECS 安全组只需向授权私网放行实际使用的网关端口（默认 TCP 80），不要放行 4060。

若使用域名，建议在阿里云负载均衡或另一层受管网关终止 HTTPS，并将流量回源到本机 80。正式对公网开放前必须使用 HTTPS，避免运营数据在网络中明文传输。

## 4. 上线验收

按顺序完成一次非正式发布验收：

1. `/health` 返回 `200`，`GET /api/v2/tasks` 可读取。打开 `/` 进入任务列表，在任务详情刷新后仍显示同一任务。不存在的静态资源返回 404。
2. 创建 `DRAFT_ONLY` 测试任务，验证素材上传、Session 提交与 Run 创建。
3. 标题、属性的状态和最后错误可通过接口读取，独立生图审核接口可用。
4. 组装草稿后确认运营配置摘要已锁定。
5. 智能详情页主动降级一次，确认仍可准备发布参数。
6. 检查结构化校验结果，但不要调用正式发布接口。
7. 重启容器后确认任务、输入、运营配置仍存在。

## 5. 日常操作与回滚

查看日志和状态：

```bash
docker compose ps
docker compose logs --tail=200 backend
docker compose logs --tail=200 api-gateway
```

升级前先做一致性备份。为了避免复制 SQLite 写入中的中间状态，先短暂停止服务：

```bash
docker compose stop
tar -czf "backup-$(date +%Y%m%d-%H%M%S).tar.gz" data config .env
docker compose up -d
```

升级：

```bash
git pull --ff-only
docker compose build
docker compose up -d --remove-orphans
curl --fail http://127.0.0.1/health
```

从旧 UI 版本升级时，`--remove-orphans` 用于移除原 `frontend` 容器，避免旧容器继续占用网关端口或提供历史页面。

若新版本验收失败，切回已知可用提交，再重新构建启动；`data/` 和 `config/` 不随镜像回滚：

```bash
git switch --detach <已知可用提交>
docker compose build
docker compose up -d
```

`PUBLISHING` 或 `PUBLISH_UNKNOWN` 任务不得通过重启、回滚或重复点击来重新发布，必须先到 1688 后台核对远端结果。
