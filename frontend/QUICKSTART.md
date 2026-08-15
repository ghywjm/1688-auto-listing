# 前端快速启动

1. 启动 FastAPI，默认监听 `127.0.0.1:4060`。
2. 启动 Vite：

```bash
cd frontend
npm install
npm run dev
```

3. 打开 `http://localhost:8080/#/tasks`。

第一版路由：

- `#/tasks`：服务端任务列表
- `#/create`：单页新建任务
- `#/task/<taskId>`：任务详情
- `#/operations`：运营配置

浏览器只请求同源 `/api`，不保存 API Key。本地 Vite 会把 `/api` 代理到 4060 端口；正式部署由 Nginx 代理并在服务端注入凭证。
