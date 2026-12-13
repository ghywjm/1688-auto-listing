# 上架工作台

使用 Node.js 24 和 npm，在 `frontend/` 中运行以下命令。

```sh
npm ci
npm run dev
```

开发地址为 `http://127.0.0.1:8080/`，业务请求由 Vite 代理至 `127.0.0.1:4060`。后端启动方式见[项目说明](../README.md)。开发代理读取仓库根目录 `.env` 的 `AUTO_LISTING_API_KEY`。生产环境由 Nginx 在服务端注入，切勿把密钥放到 `VITE_*` 变量中。

## 页面与数据

- `src/main.tsx` 和 `src/ui.tsx` 管理路由、任务编号和公共导航。`/` 与 `/01-tasks.html` 打开任务列表。原来的 `.html` 地址由 React Router 处理，支持直接访问和刷新。
- `src/tasks/` 展示列表、任务详情和各能力的恢复操作。未传 `task_id` 时优先选择飞书任务，生图审核优先选择已有生图轮次的任务。
- `src/review/` 保存标题、采用属性候选并确认商品资料。`src/images/` 处理整轮图片审核、草稿和换图。切换站点或端口前请先处理浏览器内未提交的图片决定。
- `src/publish/` 展示组装和发布结果。确认与正式发布受任务策略和审核资料版本约束。`src/Operations.tsx` 维护物流模板、阶梯报价和工作簿。

部署时请配套使用支持以下功能的后端。任务接口返回 `product_name`、`source` 和 `source_record_id`，以便识别飞书任务和同一商品的新任务。生图服务需要支持按图位上传替换图。仅草稿任务正式上架需要 `review/publish` 独立处理发布授权，旧版将它作为 `review/confirm` 的别名，无法完成这一步。

## 界面开发约定

- 七个页面由 React Router 按路由加载。站内链接和自动跳转使用 `usePageRoute()` 返回的 `href()`，保留任务编号和任务列表的状态筛选。
- 商品标题和运营配置共用 `useUnsavedChanges()`。离开、刷新或覆盖未保存内容前会提醒用户，取消后继续编辑。图片审核草稿按任务、生成版本、轮次和审核凭据保存在当前浏览器。
- 图片审核依据后台命令和当前轮次刷新进度。组装和发布结果共用 `src/publish/Progress.tsx`，依据当前资料版本、运行命令和发布策略决定提示及可用操作。
- 表格、表单、按钮和状态标签使用 HeroUI v3。上传入口由按钮唤起浏览器原生文件选择器。表格中的编辑控件和链接使用 `tableControlProps` 保留逐格 Tab 导航。
- `src/styles.css` 用 Tailwind CSS v4 的 `@theme` 管理工作台配色、字体和圆角，共用样式放在 `@layer components`，页面专用布局直接写在 TSX 中。工作台保留原有中文排版，未启用 Preflight 和 HeroUI 默认主题样式。

## 验证与构建

```sh
npm test
npm run build
npx playwright install chromium
npm run test:e2e
```

若已安装 Chrome，可跳过浏览器安装，使用 `PLAYWRIGHT_CHANNEL=chrome npm run test:e2e`。测试自动启动独立的 `127.0.0.1:18080` 服务，在浏览器中拦截业务接口，使用隔离的测试数据。生产构建输出至 `dist/`。在仓库根目录运行 `docker compose build api-gateway` 即可构建包含工作台的网关镜像。
