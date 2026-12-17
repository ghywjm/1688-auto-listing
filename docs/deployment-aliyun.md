# 阿里云 ECS API 服务部署

已有独立 1688 OAuth 服务的生产环境使用 `docker compose -p 1688-auto-listing-v2-prod -f docker-compose.yml -f docker-compose.oauth.yml` 执行下文的 Compose 操作。网关加入已有的 `oauth_default` 网络，将 `/entry` 和 `/callback` 转发给 `1688-oauth:3389`。本地仅用基础配置时无需这个网络，授权路径仍发给后端。

切换到本地 PostgreSQL 前先备份生产目录、挂载数据、运行镜像和本地 `listing_agent`。云端仅配置受限账号的 `AUTO_LISTING_DATABASE_URL`。确认加密链路、店铺和授权状态后再切换。旧 SQLite 任务及文件仍保留在原目录，切换后不会自动出现在新任务列表。不要同时启动两端的飞书自动接收。

生产 `.env` 使用 `LISTING_TUNNEL_ENDPOINT=172.17.0.1:25432`。生产机的 `listing-collect` 将此 Docker 网桥端口经中转机回环地址转到 Mac 的 `127.0.0.1:25432` 双向证书代理。数据库 TCP 已停用原花生壳地址，保留已有 HTTPS 映射。不要在公网开放 15432、25432 或 28088。在上述两个 Compose 文件之后追加 `-f compose.transport.yml`，并使用与本次发布相匹配的镜像。云端 `.db/ecs.env` 中的受限连接指向 `listing-db-client:15432`，启用 `sslmode=require`。`.db/client/` 只需要客户端证书、客户端私钥、CA 公钥证书和代理模板。CA 私钥留在本机。

先从云端完成数据库读写和事务回滚验证，再切换应用。`/health` 只表示进程正常，还要检查店铺任务接口和图搜服务访问新会话主图的结果。Mac 休眠或任一段 SSH 转发断开都会影响云端访问本地数据库。图片、视频及任务产物保存在运行应用的机器上，另一个工作台需要相应的 `output/listing_agent` 和 `inputs/listing_agent` 文件才能读取完整内容。

升级到业务库版本 3 时，先在本地使用有建视图权限的账号运行 `initialize_postgres`，再给云端受限账号授予 `GRANT SELECT ON listing_agent.listing_image_scope TO listing_ecs`。这是按调用方权限读取的普通视图，无需定时刷新。云端每个后端进程复用 2 至 8 条仓储连接。切换后要验证正确店铺可查看候选图，其他店铺无法读取同一张图。

基础 Compose 将飞书扫描间隔设为 600 秒，后台启动时会先扫描一次。生图任务每轮完成后默认等待 10 秒再查询。审核页面独立加载候选清单和资料版本。云端在任务的 `image-api/g{版本}/previews/` 保存原图和最长边 240 像素的 WebP 缩略图，浏览器私有缓存 5 分钟。导入成品只复用符合交付清单的原图。首次访问新图仍需从生图服务传输原图。

云服务器运行 Nginx API 网关和 FastAPI 上架后端。图搜、生意参谋、下拉词、同行属性及其浏览器登录资料只保留在运营电脑。独立中转机提供 SSH 转发和 Superset 的 HTTPS 反向代理。采集程序、数据库和 Superset 均运行在 Mac 上。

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
LISTING_MODEL=gpt-6-luna
LISTING_MODEL_BASE_URL=<主通道地址，含 /v1>
LISTING_MODEL_PROTOCOL=chat_completions
LISTING_MODEL_API_KEY=
LISTING_MODEL_HEADERS='{}'
# 星池备用通道使用独立的模型、协议和已授权请求头。
LISTING_MODEL_FALLBACK_BASE_URL=https://xingchiapi.com/v1
LISTING_MODEL_FALLBACK_API_KEY=
LISTING_MODEL_FALLBACK_MODEL=gpt-6.1-sol
LISTING_MODEL_FALLBACK_PROTOCOL=responses
LISTING_MODEL_FALLBACK_HEADERS='{}'
# 标题与属性第二备用，独立配置，密钥留空时跳过。
LISTING_MODEL_FALLBACK_2_BASE_URL=https://api.galaxydata.pro/v1
LISTING_MODEL_FALLBACK_2_API_KEY=
LISTING_MODEL_FALLBACK_2_MODEL=gpt-6-luna
LISTING_MODEL_FALLBACK_2_PROTOCOL=chat_completions
LISTING_MODEL_FALLBACK_2_HEADERS='{}'

# 会话助手独立使用以下模型通道。
OPENAI_API_KEY=
OPENAI_BASE_URL=
ASSISTANT_MODEL=qwen3.6-plus
MODEL_FALLBACK_BASE_URL=https://gpt.wlc-fyj.asia/v1
MODEL_FALLBACK_API_KEY=
MODEL_FALLBACK_MODEL=

# 生图客户端自动附加 /v2，源站地址不带路径。
AUTO_LISTING_IMAGE_SERVICE_BASE_URL=https://218.244.142.227:8088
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
AUTO_LISTING_FEISHU_POLL_SECONDS=600
AUTO_LISTING_FEISHU_MAX_ACTIVE_TASKS=3

# API 网关入口；可绑定指定内网地址。
WEB_PORT=80
AUTO_LISTING_PUBLIC_BASE_URL=https://<云端域名>

# 生产后端通过宿主机 Docker 网桥访问 SSH 转发端口。不要套用到 Mac 本地环境。
IMAGE_SEARCH_BASE_URL=http://172.17.0.1:23000
IMAGE_SEARCH_API_TOKEN=
SYCM_BASE_URL=http://172.17.0.1:25090
SYCM_API_TOKEN=
SUGGEST_BASE_URL=http://172.17.0.1:28000
SUGGEST_API_KEY=
PEER_ATTRIBUTE_BASE_URL=http://172.17.0.1:28500
PEER_ATTRIBUTE_API_KEY=

# 模型调用统一超时与重试。
MODEL_REQUEST_TIMEOUT_SECONDS=360
MODEL_RETRY_MAX_ATTEMPTS=3
```

不要把 `.env` 上传到 Git、镜像仓库、工单或聊天记录。修改 API Key 后需要同时重启后端与 API 网关容器，Compose 会把同一个值分别交给后端校验和 Nginx 注入。

`deploy/collect/` 中的 Mac LaunchAgent 将本机 3000、5090、8000、8500、25432、8088 分别反向转发到中转机回环端口 23000、25090、28000、28500、25432、28088。生产端 `listing-collect.service` 从 Docker 网桥接入前五个端口。双方独立连接到 `218.244.142.227` 并自动重连，中转机按 `92-listing-collect.conf` 限制两端账号。私钥单独保管。Mac 需保持用户登录、联网、唤醒，且本机服务正常运行。

上架和生图共用本机 PostgreSQL 的 `bi` 库，分别使用 `listing_agent` 和 `image_agent` 两个 schema。上架通过 25432 双向 TLS 证书代理访问。生图复用 Mac 的 `local.image-agent.collect-218`，由中转机回环端口 25433 经 SSH 接到本机 15432，另由 23020 接到本机采集服务 3020。不要重复绑定这些端口。

新机 `/opt/listing-relay/compose.yaml` 启动 `listing-superset-https`。宿主机 `/opt/listing-relay/superset.conf` 对应 `deploy/collect/superset-https.conf`。`https://218.244.142.227:8088/` 提供 Superset，回源到 `127.0.0.1:28088`。同一源站的 `/v2/` 直接连接新机上的生图服务 `127.0.0.1:8765`，使用 Bearer 令牌鉴权，不转发 BI Cookie。生图 API 无需 Mac 本地端口转发或 cpolar。更新生图源站后重建生产后端容器并重载网关，核验 `/v2/capabilities` 返回协议 `2.0` 并只读查询历史任务。

短期 IP 证书保存在 `/opt/listing-relay/letsencrypt`。系统定时器 `listing-superset-renew.timer` 每日检查两次，使用独立 HTTP 验证，续签成功后调用 `deploy-certificate` 检查并重载 Nginx。中转机安全组的 22 端口仅允许可信来源，保留 80 供证书验证，8088 提供 HTTPS。上述采集、数据库、回环转发端口和明文 8765 均无需向公网放行。通过外部网络检查 `/health` 和登录页及证书。

更换中转机时，先核对新机主机公钥，分别更新 Mac 和生产机的已知主机记录。用临时服务在生产机回环地址验证四个采集接口，并通过双向证书代理只读查询店铺。确认通过后再切换两端正式服务。生产应用仍使用 Docker 网桥地址，无需更换数据库连接串。

Mac 用 `launchctl print gui/$(id -u)/asia.binle.listing-collect` 检查进程，生产机用 `systemctl is-active listing-collect` 检查转发服务。生产机逐项验通后，还应从后端容器复核登录状态和实际查询。

```bash
curl --fail http://172.17.0.1:23000/health
curl --fail http://172.17.0.1:25090/health
curl --fail http://172.17.0.1:28000/health
curl --fail http://172.17.0.1:28500/healthz
```

清理旧机前，确认采集接口、店铺清单、飞书扫描和生图历史任务读取正常。回滚时先恢复目标中转机的专用账号、转发限制和 HTTPS 服务，核验主机公钥与证书，再恢复两端配置并重新加载转发服务。若生图源站也变更，需重新配置并验证可用的 HTTPS 地址。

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
