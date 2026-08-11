# 前端 API 集成指南

## 概述

前端已完成与后端 API 的完整对接，所有页面都调用真实的后端接口。

## API 配置

### 基础配置
- **Base URL**: `http://localhost:4060`
- **API Key**: `147258`
- **配置位置**: `frontend/src/api/client.js`

### 修改配置
如果需要修改 API 地址或 Key，编辑 `client.js` 中的 `API_CONFIG` 对象：

```javascript
const API_CONFIG = {
  baseURL: 'http://localhost:4060',
  apiKey: '147258',
  timeout: 30000,
};
```

## 已实现的 API 集成

### 1. 任务列表页 (`TaskList.js`)

**功能**：
- 自动轮询获取所有任务列表
- 按状态分组展示任务
- 点击任务跳转到详情页

**使用的 API**：
- `API.getTask(taskId)` - 获取每个任务的详情

**特性**：
- 每 5 秒自动刷新
- 任务状态实时更新
- 本地缓存任务 ID 列表

### 2. 任务详情页 (`TaskDetail.js`)

**功能**：
- 展示任务的完整状态
- 三路工作流进度追踪
- 事件历史记录

**使用的 API**：
- `API.getTask(taskId)` - 获取任务详情
- `API.getFullPipelineStatus(taskId)` - 查询三路工作流状态
- `API.getTaskEvents(taskId)` - 获取事件历史

**特性**：
- 每 3 秒自动轮询状态
- 显示三路工作流（标题/图片/属性）的实时进度
- 完整的状态时间线

### 3. 新建任务页 (`NewTask.js`)

**功能**：
- 创建新任务
- 一键提交三路工作流
- 上传 workflow.json 配置文件

**使用的 API**：
- `API.createTask(taskId)` - 创建任务
- `API.submitFullPipeline(input)` - 提交全流程

**工作流**：
1. 填写任务 ID 和商品名称
2. 上传参考图片
3. 上传 workflow.json（属性配置）
4. 点击"创建并启动任务"
5. 自动创建任务 + 并发提交三路工作流
6. 跳转到任务详情页查看进度

### 4. 图片审核页 (`ImageReview.js`)

**功能**：
- 查看任务的所有图片槽位
- 标记需要优化的图片
- 上传参考图片
- 提交优化请求或直接通过

**使用的 API**：
- `API.getTask(taskId)` - 获取任务草稿中的图片
- `API.uploadReferenceImage(taskId, file)` - 上传参考图
- `API.submitImageOptimization(taskId, targets)` - 提交优化请求
- `API.approveImages(taskId)` - 审核通过

**工作流**：
1. 加载任务，展示所有图片槽位
2. 点击图片可标记问题（模糊、角度问题等）
3. 可选上传参考图片
4. 提交优化请求或直接通过审核

### 5. 运营配置页 (`OperationsConfig.js`)

**功能**：
- 在线编辑物流配置和数量报价表
- 上传/下载 Excel 配置文件
- 实时保存到后端

**使用的 API**：
- `API.getOperationsConfig()` - 获取配置
- `API.updateOperationsConfig(config)` - 更新配置
- `API.uploadOperationsConfig(file)` - 上传 Excel
- `API.downloadOperationsConfig()` - 下载 Excel

**工作流**：
1. 页面加载时自动获取现有配置
2. 在线编辑表格数据
3. 点击保存实时更新到后端
4. 支持 Excel 上传/下载

### 6. API 测试页 (`TestApi.js`)

**功能**：
- 快速测试任何后端接口
- 显示请求/响应详情
- 支持所有 HTTP 方法

**使用**：
- 选择接口类型
- 填写参数
- 点击"执行"查看结果

## API 客户端封装

### 核心方法

```javascript
// 通用请求方法
apiRequest(method, path, options)

// 自动处理：
// - API Key 注入
// - JSON 序列化
// - 错误处理
// - 响应解析
```

### 错误处理

所有 API 调用都统一处理错误：

```javascript
try {
  const result = await API.getTask(taskId);
  // 处理成功结果
} catch (error) {
  // error.message 包含友好的错误信息
  console.error('操作失败:', error.message);
}
```

常见错误码：
- `400` - 请求参数错误
- `404` - 任务不存在
- `409` - 状态冲突
- `422` - 校验失败
- `502` - 外部服务错误
- `503` - 服务未配置

## 轮询机制

### 任务列表页轮询
```javascript
// 每 5 秒刷新任务列表
setInterval(() => {
  loadAllTasks();
}, 5000);
```

### 任务详情页轮询
```javascript
// 每 3 秒刷新任务状态和三路工作流进度
setInterval(() => {
  loadTaskStatus();
  loadPipelineStatus();
}, 3000);
```

### 停止轮询
```javascript
// 页面卸载时自动清理定时器
window.addEventListener('beforeunload', () => {
  clearInterval(pollingInterval);
});
```

## 本地存储

### 任务 ID 列表
```javascript
// 存储所有已知的任务 ID
localStorage.setItem('task_ids', JSON.stringify(['TEST-001', 'TEST-002']));
```

### API 配置
```javascript
// 未来可支持动态配置
localStorage.setItem('api_base_url', 'http://custom-server:4060');
localStorage.setItem('api_key', 'custom-key');
```

## 文件上传处理

### 图片上传
```javascript
const file = fileInput.files[0];
const result = await API.uploadReferenceImage(taskId, file);
// result.relative_path: "TEST-001/temp_references/abc123.jpg"
```

### Excel 上传
```javascript
const file = fileInput.files[0];
const config = await API.uploadOperationsConfig(file);
// 返回解析后的配置数据
```

### Excel 下载
```javascript
const blob = await API.downloadOperationsConfig();
const url = URL.createObjectURL(blob);
const a = document.createElement('a');
a.href = url;
a.download = 'operations_config.xlsx';
a.click();
```

## 开发建议

### 1. 错误提示
所有 API 调用都应该提供用户友好的错误提示：

```javascript
try {
  await API.submitFullPipeline(input);
  alert('提交成功！');
} catch (error) {
  alert(`提交失败: ${error.message}`);
}
```

### 2. 加载状态
长时间操作应显示加载指示器：

```javascript
loadingIndicator.style.display = 'block';
try {
  await API.preparePayload(taskId);
} finally {
  loadingIndicator.style.display = 'none';
}
```

### 3. 数据校验
提交前进行前端校验：

```javascript
if (!taskId || !/^[A-Za-z0-9_-]+$/.test(taskId)) {
  alert('任务 ID 格式不正确');
  return;
}
```

### 4. 防止重复请求
对于频繁触发的操作，使用防抖或节流：

```javascript
let saveTimeout;
function autoSave() {
  clearTimeout(saveTimeout);
  saveTimeout = setTimeout(async () => {
    await API.updateOperationsConfig(config);
  }, 1000);
}
```

## 测试检查清单

- [ ] 任务列表页能正常加载和展示任务
- [ ] 任务详情页能实时更新三路工作流状态
- [ ] 新建任务页能成功创建任务并提交工作流
- [ ] 图片审核页能加载图片并提交优化请求
- [ ] 运营配置页能加载、编辑、保存配置
- [ ] API 测试页能成功调用各个接口
- [ ] 错误情况下能显示友好的错误信息
- [ ] 轮询不会导致性能问题
- [ ] 文件上传/下载功能正常

## 故障排查

### API 请求失败
1. 检查后端服务是否启动（`http://localhost:4060`）
2. 检查 API Key 是否正确（`147258`）
3. 打开浏览器开发者工具查看网络请求
4. 检查后端日志中的错误信息

### CORS 问题
如果遇到跨域问题，确保后端已启用 CORS：
```python
# FastAPI 中间件配置
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)
```

### 轮询过于频繁
如果服务器压力过大，可以调整轮询间隔：
```javascript
// 从 3 秒改为 5 秒或 10 秒
setInterval(loadTaskStatus, 10000);
```

## 下一步扩展

1. **WebSocket 支持** - 替代轮询，实时推送状态更新
2. **批量操作** - 支持同时操作多个任务
3. **离线模式** - 缓存数据，支持离线查看
4. **性能优化** - 虚拟滚动、懒加载、请求合并
5. **用户认证** - 多用户支持、权限管理
