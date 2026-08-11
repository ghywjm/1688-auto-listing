# 1688 自动上架 - 前端工程

工程化的前端目录，基于 Vue 3 + Element Plus，采用模块化架构。

## 目录结构

```
frontend/
├── public/              # 静态资源和 HTML 入口
│   ├── index.html      # 任务列表页
│   ├── task.html       # 任务详情页
│   ├── new-task.html   # 新建任务页
│   ├── image-review.html    # 图片审核页
│   ├── operations-config.html  # 运营配置页
│   └── test-api.html   # API 测试页
│
├── src/
│   ├── assets/
│   │   └── styles/
│   │       └── shared.css    # 全局共享样式
│   │
│   ├── components/
│   │   └── AppSidebar.js     # 侧边栏导航组件
│   │
│   ├── pages/          # 页面逻辑（每页一个 JS 文件）
│   │   ├── TaskList.js
│   │   ├── TaskDetail.js
│   │   ├── NewTask.js
│   │   ├── ImageReview.js
│   │   ├── OperationsConfig.js
│   │   └── TestApi.js
│   │
│   ├── utils/          # 工具函数
│   │   ├── state-meta.js     # 任务状态元数据
│   │   ├── storage.js        # LocalStorage 封装
│   │   └── format.js         # 格式化工具
│   │
│   ├── api/
│   │   └── client.js         # 后端 API 客户端
│   │
│   └── lib/            # 第三方库（CDN 本地化）
│       ├── vue.global.prod.js
│       ├── element-plus.js
│       ├── element-plus.css
│       └── element-plus-icons.js
│
└── README.md           # 本文档
```

## 技术栈

- **Vue 3** - 响应式前端框架
- **Element Plus** - UI 组件库
- **原生 JavaScript** - 无构建工具，直接在浏览器运行

## 架构特点

### 1. 纯静态架构
- 所有依赖通过 CDN 或本地 JS 文件加载
- 无需 npm、Webpack、Vite 等构建工具
- 直接用浏览器打开 HTML 即可运行

### 2. 模块化设计
- 页面逻辑（pages/）与 HTML 分离
- 组件可复用（如 AppSidebar）
- 工具函数统一管理（utils/）

### 3. 统一样式系统
- CSS 变量定义设计 token
- 深色主题友好
- 响应式布局

### 4. 状态管理
- LocalStorage 持久化任务 ID 列表
- 页面间通过 URL 参数传递状态
- 无需 Vuex/Pinia

## 快速开始

### 本地开发

1. 启动后端服务（见根目录 README）
2. 用浏览器打开 `frontend/public/index.html`
3. 或使用本地服务器：
   ```bash
   cd frontend/public
   python3 -m http.server 8080
   # 访问 http://localhost:8080
   ```

### 配置 API 地址

编辑 `src/api/client.js`：

```javascript
const API_CONFIG = {
  BASE_URL: 'http://127.0.0.1:4060/api/v2',  // 后端地址
  API_KEY: '147258',                          // API Key
};
```

## 页面说明

### 任务列表页 (index.html)
- 展示所有任务
- 按状态分组（运行中 / 已完成 / 错误）
- 快速跳转到任务详情或新建任务

### 任务详情页 (task.html)
- 显示任务完整信息
- 三路工作流进度追踪
- 状态转换按钮（重试、进入图片审核等）

### 新建任务页 (new-task.html)
- 结构化表单录入产品信息
- 文件上传（图片、视频）
- 三步创建流程可视化

### 图片审核页 (image-review.html)
- 逐槽位审核 AI 生成的图片
- 标记不合格项并上传参考图
- 提交优化请求或直接通过审核

### 运营配置页 (operations-config.html)
- 管理物流配置和数量报价规则
- 表格编辑（添加/删除/修改行）
- 支持 Excel 导入导出（待实现）

### API 测试页 (test-api.html)
- 快速测试后端接口
- 预设常用请求
- 响应结果实时显示

## 开发规范

### 添加新页面

1. 创建 `src/pages/YourPage.js`：
   ```javascript
   function createYourPageApp() {
     return {
       components: { AppSidebar: window.AppSidebar },
       setup() {
         // 页面逻辑
         return { /* ... */ };
       },
       template: `<div>...</div>`,
     };
   }
   window.createYourPageApp = createYourPageApp;
   ```

2. 创建 `public/your-page.html`：
   ```html
   <!DOCTYPE html>
   <html lang="zh-CN">
   <head>
     <meta charset="UTF-8">
     <title>Your Page</title>
     <link rel="stylesheet" href="../src/lib/element-plus.css">
     <link rel="stylesheet" href="../src/assets/styles/shared.css">
   </head>
   <body>
     <div id="app"></div>
     <!-- 依次加载：Vue -> Element Plus -> 工具 -> 组件 -> 页面 -->
     <script src="../src/lib/vue.global.prod.js"></script>
     <script src="../src/lib/element-plus.js"></script>
     <script src="../src/lib/element-plus-icons.js"></script>
     <script src="../src/utils/state-meta.js"></script>
     <script src="../src/components/AppSidebar.js"></script>
     <script src="../src/pages/YourPage.js"></script>
     <script>
       const app = Vue.createApp(window.createYourPageApp());
       app.use(ElementPlus);
       for (const [key, component] of Object.entries(ElementPlusIconsVue)) {
         app.component(key, component);
       }
       app.mount('#app');
     </script>
   </body>
   </html>
   ```

3. 更新 `src/components/AppSidebar.js` 添加导航项

### 样式编写

遵循 `shared.css` 中的设计 token：

```css
/* 颜色 */
var(--surface)       /* 主背景 */
var(--surface-2)     /* 次级背景 */
var(--fg)            /* 主文字 */
var(--fg-muted)      /* 次要文字 */
var(--border)        /* 边框 */

/* 语义色 */
var(--s-green)       /* 成功 */
var(--s-blue)        /* 信息 */
var(--s-amber)       /* 警告 */
var(--s-red)         /* 错误 */

/* 间距 */
var(--radius)        /* 圆角半径 */
var(--shadow)        /* 阴影 */

/* 字体 */
var(--font-mono)     /* 等宽字体 */
```

### API 调用

使用 `window.API` 统一封装：

```javascript
// 获取任务详情
const task = await window.API.getTask(taskId);

// 创建任务
await window.API.createTask(taskId);

// 启动工作流
await window.API.startWorkflows(taskId);
```

## 待实现功能

- [ ] 实际图片加载和预览（目前只有占位符）
- [ ] 文件上传到后端的完整实现
- [ ] Excel 导入/导出功能
- [ ] workflow.json 可视化编辑
- [ ] 实时 WebSocket 推送（任务状态变更通知）
- [ ] 更详细的错误信息展示
- [ ] 草稿预览页（对接百炼接口）

## 与原型的关系

`docs/ui-preview/` 目录保留了最初的静态原型（单文件 HTML），本工程基于原型重构为工程化结构：

- ✅ 模块化拆分（页面/组件/工具分离）
- ✅ 代码复用（共享组件和样式）
- ✅ 更清晰的目录结构
- ✅ 更易维护和扩展

原型可作为参考，但实际开发应基于本工程目录。

## 部署

### 静态托管
直接将 `frontend/` 目录部署到任何静态文件服务器：

```bash
# Nginx 配置示例
server {
  listen 80;
  root /path/to/1688-auto-listing/frontend/public;
  index index.html;
  
  location / {
    try_files $uri $uri/ /index.html;
  }
  
  # API 代理（避免跨域）
  location /api/ {
    proxy_pass http://127.0.0.1:4060/api/;
  }
}
```

### Docker
```dockerfile
FROM nginx:alpine
COPY frontend/public /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf
```

## 注意事项

1. **API Key 安全性**：当前 API Key 硬编码在 `client.js`，生产环境应改为环境变量或后端认证
2. **跨域问题**：如果前后端不在同一域名，需配置 CORS 或使用 Nginx 反向代理
3. **浏览器兼容性**：需要现代浏览器（支持 ES6+ 和 CSS 变量）

## 许可证

与主项目保持一致
