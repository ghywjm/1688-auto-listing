# 1688 自动上架前端

第一版前端是 Vue 3 + Vite 单页应用，使用 Hash Router 保证静态部署后刷新不会 404。页面仅保留任务列表、新建任务、任务详情和运营配置。

## 本地开发

```bash
cd frontend
npm install
npm run dev
```

默认访问 `http://localhost:8080/#/tasks`。Vite 将 `/api` 和 `/health` 代理到 `http://127.0.0.1:4060`；正式环境的 API Key 不写入浏览器，由后续 Nginx 代理层注入。

## 生产构建

```bash
cd frontend
npm ci
npm run build
```

构建输出位于 `frontend/dist/`，部署时必须由 Nginx 与 FastAPI 提供同源 `/api` 路径。
