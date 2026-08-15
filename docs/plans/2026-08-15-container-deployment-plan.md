# 阿里云首版容器部署计划

## 拓扑

浏览器只访问 Nginx。Nginx 提供 Vite 静态资源，并将 `/api/`、`/workflow/` 和 `/health` 转发到不暴露宿主机端口的 FastAPI 容器。浏览器不保存 API Key；Nginx 从容器环境变量注入请求头。

## 持久化与边界

- `./data/output`：SQLite、任务草稿、发布意图、回执和上传缓存。
- `./data/inputs`：不可变任务输入快照和视频。
- `./config`：可在线编辑的 `operations.xlsx`。
- 仅发布 `${WEB_PORT:-80}`；后端只在 Compose 内网监听 4060。
- `.env`、任务输入、输出、Node 依赖和构建产物不得进入镜像上下文。

## 验证

1. 静态部署契约测试检查端口、密钥注入、持久化挂载和 SPA fallback。
2. 构建前端并运行 Python 相关测试。
3. 若本机 Docker 可用，运行 `docker compose config` 和镜像构建；否则明确记录未执行项。
4. 完成 ECS 安全组、目录权限、启动、健康检查、升级与回滚文档后独立提交。
