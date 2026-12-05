# 1688 自动上架前端

前端使用 Vue 3 单文件组件、Vue Router 和 Vite，页面位于 `src/views/`：

- `TasksView.vue`：服务端任务列表、筛选、分页和安全删除。
- `CreateView.vue`：商品草稿、六类素材和 Session 助手。
- `WorkbenchView.vue`：流式执行节点、单能力恢复、人工确认和发布结果。
- `OperationsView.vue`：运营规则和 Excel 导入导出。
- `HelpView.vue`：使用教程与截图。

`src/components/` 维护导航、客服弹窗、素材管理、助手、执行节点和状态组件；
`src/composables/` 维护草稿与执行状态；`src/api/client.js` 统一同源 API 请求。
路由按页面加载组件，不使用 iframe、全局 DOM 脚本或 HTML 字符串渲染。

## 当前界面

正式前端采用已确认的“上架工作室”风格：森林绿侧栏、冷白工作区、浅绿选中态和珊瑚色异常提示。
桌面侧栏可收为图标栏，并保留用户的收起状态。任务页支持商品网格与列表，数量按自然数字显示；
创建页保留基础信息、商品素材和高级设置，素材卡片直接上传，发布策略统一在高级设置中选择。
工作台在运行中展示节点；结束后直接展示连续商品表单，运行记录和诊断信息默认折叠。
`shared.css` 提供设计基础，`studio.css` 适配真实业务组件，运营配置与教程使用各自的页面样式。

任务列表读取真实任务接口，再通过关联 Session 和素材接口补充商品名称、类目与主图；没有图片时显示占位。
已完成的独立设计预览不随正式前端分发。

创建页在站内切页时保留待上传文件，刷新后从服务端恢复成功上传的素材和对话。
工作台缓存仅保存任务定位，进入页面后重读最新 Task/Run 并按游标回放事件；离开时清理轮询。
`public/` 中的旧 HTML 地址仅用于兼容跳转，所有实际交互只有一套 Vue 实现。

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

## 云端同步

本次风格替换不修改后端接口。同步整个 `frontend/`（含 `package-lock.json` 和静态素材），
保留云端 `.env`，通过现有前端 Dockerfile 重建镜像：

```bash
docker compose build frontend
docker compose up -d --no-deps frontend
```

不要只上传 `src/`，也不要把本地 `node_modules/` 复制到服务器。直接托管时运行 `npm ci && npm run build`，
同步完整 `dist/`，保留现有同源 API 代理配置。此说明不代表此前的后端修改已同步。
本轮改动与验证明细见 `docs/audits/2026-10-19-listing-studio-ui.md`（项目根目录）。

## 验证

```bash
npm run build
```

项目根目录的 `tests/frontend/` 使用隔离 SQLite、素材目录和运营 Excel 验证真实接口，
不调用真实模型或正式发布商品：

```bash
RUN_BROWSER_TESTS=1 .venv/bin/python -m pytest tests/frontend/test_session_asset_management.py tests/frontend/test_workbench_recovery.py -q
node --test tests/frontend/session-assistant.test.mjs
```

## 服务市场物料

1688 服务详情海报源文件和导出图片位于项目根目录 `marketplace/`：

- `poster.html`：十二段 920px 海报源页面。
- `assets/`：海报制作时捕获的界面截图。
- `exports/`：十二张分段 PNG 和一张完整长图。

本次正式 UI 替换保留已认可的海报。教程截图单独位于 `frontend/public/help-assets/`，已更新为新风格；
其中工作台图是隔离 API 环境的操作示例。需要更新海报时，再启动前端并在项目根目录运行：

```bash
MARKETPLACE_CAPTURE_URL=http://127.0.0.1:4174 python scripts/capture_marketplace_screenshots.py
python scripts/export_marketplace_posters.py
```

脚本使用 Python Playwright。首次运行且本机没有可用的 Chrome/Chromium 时，先安装浏览器：

```bash
python -m playwright install chromium
```
