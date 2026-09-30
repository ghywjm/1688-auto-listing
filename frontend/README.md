# 1688 自动上架前端

前端是 Vue 3 + Vite 的轻量路由壳层，正式页面位于 `public/`：

- `tasks-sample.html`：服务端任务列表。
- `sample.html`：Agent Session 创建与素材上传。
- `workbench-sample.html`：运行状态、单能力恢复、人工交互和发布结果。
- `operations-sample.html`：运营配置与 Excel 导入导出。

仓库只保留这一套页面，不再维护旧 Vue 页面或重复静态样本。

## 本地启动

```bash
cd frontend
npm ci
npm run dev
```

访问 `http://127.0.0.1:8080/#/tasks`。Vite 将 `/api` 和 `/health` 代理到
`http://127.0.0.1:4060`，并从项目根目录 `.env` 读取开发代理所需 API Key。

## 生产构建

```bash
npm run build
```

输出位于 `frontend/dist/`。生产环境由 Nginx 托管静态文件、转发同源 `/api`，并在服务端注入
API Key。
