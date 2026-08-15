# API 集成说明

## 生产边界

- 浏览器仅访问当前域名下的 `/api`。
- Nginx 把 `/api` 转发到 FastAPI，并在服务器内部注入 API Key。
- 前端不使用 `localStorage` 保存任务列表、任务状态或凭证。
- 列表或详情临时加载失败时保留最后一份成功数据。

## 错误语义

`ApiError` 包含 `status`、`detail`、`issues` 和 `retryable`。只有限流、5xx、超时或连接中断可标记为可重试；参数、权限和其它确定性 4xx 不应在前端自动重试。

## 本地代理

`npm run dev` 根据 `vite.config.js` 把 `/api` 转发到 `http://127.0.0.1:4060`。如后端开启了 API Key 中间件，应使用后续 Docker/Nginx 本地配置验证完整同源链路，不把凭证写回前端。
