# 阿里云 ECS 首版部署

本方案面向混合部署：云服务器运行一个 Nginx 前端容器和一个 FastAPI 后端容器，浏览器自动化服务继续运行在运营电脑。云端与运营电脑必须先加入同一个 Tailscale、WireGuard 等私网，禁止把自动化服务端口直接暴露到公网。

用户打开同一个 Web 链接即可使用，不需要在浏览器输入 API Key；后端端口不对公网开放。

> 当前没有登录页面。Nginx 会代替浏览器给所有同源 API 请求注入密钥，因此任何能打开该网址的人都具备创建任务和正式发布能力。上线初期至少应通过 ECS 安全组只允许公司出口 IP；需要公开互联网访问时，应尽快在 SLB/应用网关或系统内补登录鉴权。

## 1. ECS 与目录准备

服务器需安装 Docker Engine 和 Docker Compose 插件。将代码放到固定目录后执行：

```bash
cd /opt/1688-auto-listing
cp .env.example .env
mkdir -p data/output data/inputs config
sudo chown -R 10001:10001 data config
chmod 600 .env
```

仓库中的 `config/operations.xlsx` 是当前运营工作簿；首次部署前确认它已存在。后续页面在线修改会直接写入这个挂载目录，升级镜像不会覆盖。

## 2. 填写生产环境变量

编辑 `.env`，至少填入以下能力对应的真实凭证：

```dotenv
AUTO_LISTING_API_KEY=<使用 openssl rand -hex 32 生成>
# 代码化标题与属性模型（OpenAI 兼容接口）。
OPENAI_API_KEY=
OPENAI_BASE_URL=
KEYWORD_PARSER_MODEL=qwen3.6-flash
KEYWORD_PLANNER_MODEL=deepseek-v3.2
TITLE_GENERATOR_MODEL=qwen3.6-plus
TITLE_SEMANTIC_REVIEWER_MODEL=qwen3.6-plus-2026-04-02
TITLE_SLOT_REPAIR_MODEL=qwen3.6-plus
IMAGE_KEYWORD_FILTER_MODEL=qwen3.6-plus

# 生图项目完整源码只读挂载及配置文件
AUTO_LISTING_IMAGE_AGENT_SOURCE_DIR=/opt/image-agent
AUTO_LISTING_IMAGE_AGENT_CONFIG=/etc/image-agent/config.yaml
ALIBABA_APP_KEY=
ALIBABA_APP_SECRET=
ALIBABA_ACCESS_TOKEN=

# 云端 Web 入口；若前面还有反向代理，可改为 127.0.0.1:8080。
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

# 模型调用统一重试与备用中转站。
MODEL_REQUEST_TIMEOUT_SECONDS=360
MODEL_RETRY_MAX_ATTEMPTS=3
MODEL_FALLBACK_BASE_URL=https://gpt.wlc-fyj.asia/v1
MODEL_FALLBACK_API_KEY=
MODEL_FALLBACK_MODEL=
```

不要把 `.env` 上传到 Git、镜像仓库、工单或聊天记录。修改 API Key 后需要同时重建/重启前后端容器，Compose 会把同一个值分别交给后端校验和 Nginx 注入。

云服务器应能通过私网访问上述本地服务。本机休眠、关机、断网或浏览器服务未启动时，依赖它们的能力会进入等待或失败状态，云端前端与任务历史仍可访问。

部署前从云服务器逐项检查私网连通性，路径按各服务真实健康接口填写：

```bash
curl --fail http://<运营电脑私网IP>:3000/health
curl --fail http://<运营电脑私网IP>:5090/health
curl --fail http://<运营电脑私网IP>:<同行属性服务端口>/healthz
```

标题图搜服务只接受图片 URL 或该服务机器上的本地路径。配置 `AUTO_LISTING_PUBLIC_BASE_URL` 后，标题节点会把云容器中的 Session 主图路径转换成同源素材 URL；本地图搜服务通过该 URL 下载图片。素材接口仍经过 Nginx 的服务端 API Key 注入，不在浏览器或 URL 中暴露密钥。

## 3. 校验并启动

```bash
AUTO_LISTING_API_KEY="$(sed -n 's/^AUTO_LISTING_API_KEY=//p' .env)" docker compose config >/dev/null
docker compose build --pull
docker compose up -d
docker compose ps
curl --fail http://127.0.0.1/health
```

浏览器访问 `http://<ECS 公网 IP>/#/tasks`。ECS 安全组只需要放行实际使用的 Web 端口（默认 TCP 80）；不要放行 4060。

若使用域名，建议在阿里云负载均衡或另一层受管网关终止 HTTPS，并将流量回源到本机 80。正式对公网开放前必须使用 HTTPS，避免运营数据在网络中明文传输。

## 4. 上线验收

按顺序完成一次非正式发布验收：

1. `/health` 返回 `200`，任务列表可打开且浏览器请求中看不到 API Key。
2. 创建测试任务，四类图片与两个视频都能形成同一份输入快照。
3. 三路工作流各自最多执行三次，状态和最后错误可见。
4. 组装草稿后确认运营配置摘要已锁定。
5. 智能详情页主动降级一次，确认仍可准备发布参数。
6. 检查结构化校验结果，但不要在验收环境输入正式发布确认词。
7. 重启容器后确认任务、输入、运营配置仍存在。

## 5. 日常操作与回滚

查看日志和状态：

```bash
docker compose ps
docker compose logs --tail=200 backend
docker compose logs --tail=200 frontend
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
docker compose up -d
curl --fail http://127.0.0.1/health
```

若新版本验收失败，切回已知可用提交，再重新构建启动；`data/` 和 `config/` 不随镜像回滚：

```bash
git switch --detach <已知可用提交>
docker compose build
docker compose up -d
```

`PUBLISHING` 或 `PUBLISH_UNKNOWN` 任务不得通过重启、回滚或重复点击来重新发布，必须先到 1688 后台核对远端结果。
