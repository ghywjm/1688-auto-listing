# 1688 自动上架 - 前端

Vue 3 + Element Plus 管理后台，无构建工具，纯静态加载。

## 📁 目录结构

```
frontend/
├── public/              # HTML 入口文件
│   └── index.html       # 任务列表页
├── src/
│   ├── api/             # API 客户端
│   │   └── client.js    # 统一请求封装
│   ├── components/      # 可复用组件
│   │   └── AppSidebar.js
│   ├── pages/           # 页面逻辑（每页一个文件）
│   │   └── TaskList.js
│   ├── utils/           # 工具函数
│   │   ├── format.js         # 时间/数字格式化
│   │   ├── state-meta.js     # 状态元数据
│   │   └── storage.js        # LocalStorage 管理
│   ├── assets/
│   │   └── styles/
│   │       └── shared.css    # 全局样式和 CSS 变量
│   └── lib/             # 第三方库
│       ├── vue.global.prod.js
│       ├── element-plus.js
│       └── element-plus.css
```

## 🚀 快速开始

```bash
# 在浏览器中打开
open frontend/public/index.html

# 或启动本地服务器（避免 CORS 问题）
cd frontend/public
python3 -m http.server 8080
# 访问 http://localhost:8080
```

## 🔌 后端配置

前端默认连接到：
- **后端地址**: `http://localhost:4060`
- **API Key**: `147258`

修改配置：编辑 `src/api/client.js` 中的 `API_CONFIG`

## 📄 已完成页面

- [x] **任务列表** (`index.html`) - 显示所有任务，支持状态筛选和刷新
- [ ] 任务详情
- [ ] 新建任务
- [ ] 图片审核
- [ ] 运营配置

## 🎯 设计原则

### 1. 无构建工具
- 纯静态 HTML + JS + CSS
- 直接通过 `<script>` 标签加载依赖
- 便于调试和快速迭代

### 2. 职责分离
- **pages/**: 页面级业务逻辑
- **components/**: 可复用组件
- **utils/**: 纯函数工具
- **api/**: 网络请求封装

### 3. 数据流
```
LocalStorage  →  TaskStorage.getAll()
     ↓
API.getTask() →  并发请求后端
     ↓
格式化展示   →  formatTime() / STATE_META
```

## 🔧 开发指南

### 添加新页面

1. **创建页面逻辑** `src/pages/MyPage.js`
```javascript
function createMyPageApp() {
  return {
    setup() {
      // Vue Composition API
    },
    template: `...`
  };
}
window.createMyPageApp = createMyPageApp;
```

2. **创建 HTML** `public/my-page.html`
```html
<script src="../src/pages/MyPage.js"></script>
<script>
  const app = createApp(window.createMyPageApp());
  app.mount('#app');
</script>
```

### 添加工具函数

在 `src/utils/` 下创建新文件，导出到 `window` 对象：
```javascript
function myUtil() { /* ... */ }
window.myUtil = myUtil;
```

### 调用后端 API

```javascript
// 获取任务详情
const task = await window.API.getTask('JOB-001');

// 创建任务
const newTask = await window.API.createTask('JOB-002');

// 错误处理自动包含，会抛出带 message 的 Error
```

## 🎨 样式规范

### CSS 变量（定义在 `shared.css`）
```css
--accent: #0369A1        /* 主题色 */
--fg: #020617            /* 主文字 */
--fg-muted: #64748B      /* 次要文字 */
--bg: #F8FAFC            /* 背景色 */
--border: #E2E8F0        /* 边框 */
--radius: 6px            /* 圆角 */
```

### 状态颜色
- `--s-blue`: 进行中
- `--s-green`: 成功/已发布
- `--s-amber`: 警告/待处理
- `--s-red`: 错误/失败

### 字体
- 默认: `Fira Sans`
- 等宽（ID/代码）: `Fira Code` + `.mono` class

## 📝 注意事项

1. **LocalStorage 管理**
   - 任务 ID 列表保存在 `localStorage`
   - 新建任务时调用 `TaskStorage.add(taskId)`
   - 失效任务自动清理

2. **错误处理**
   - API 错误自动显示 Element Plus Message
   - 404 任务从列表中移除

3. **时间格式**
   - 今天: `HH:mm`
   - 其他: `MM-DD HH:mm`

## 🔗 相关文档

- 后端 API: `../docs/API.md`
- 状态机: `../docs/specs/task-state-machine.md`
- 原型参考: `../docs/ui-preview/`（旧版静态原型）
