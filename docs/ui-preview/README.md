# 1688 自动上架 UI 预览系统

静态前端预览，使用 Vue 3 + Element Plus，所有数据为示例，不发起网络请求。

## 📁 文件结构

```
docs/ui-preview/
├── index.html              # 任务列表页
├── index.app.js
├── new-task.html           # 新建任务页
├── new-task.app.js
├── task.html               # 任务详情页
├── task.app.js
├── image-review.html       # 图片审核页
├── image-review.app.js
├── operations-config.html  # 运营配置管理页
├── operations-config.app.js
├── sidebar.js              # 共享侧边栏组件
├── vendor/                 # 本地依赖
│   ├── vue.global.prod.js
│   ├── element-plus.js
│   ├── element-plus-icons.js
│   ├── element-plus.css
│   └── shared.css
└── README.md
```

## 🚀 快速开始

```bash
cd docs/ui-preview
open index.html
```

## 📋 完整流程

### 1. 新建任务 (new-task.html)

**用户填写表单：**

**基础信息：**
- 任务 ID（必填）
- 产品名称（必填）- 三个工作流共用
- 类目（必填）- 属性工作流用

**可选信息：**
- 品牌名称
- 当前标题（用于优化）
- 参数/规格（如：卡其色,黑色,粉色）
- 图片生成平台（1688/淘宝/天猫）
- 任务类型

**标题生成配置（高级选项）：**
- 同行标题最大采集数（默认 10）
- 生意参谋最大采集数（默认 10）
- 最多生成标题数（默认 3）

**图片上传：**
- 产品主图（必填，多张）
- 模板图（可选，单张）
- 详情图（可选，多张）

**视频上传：**
- 主图视频（可选）
- 介绍视频（可选）

**点击"一键生成草稿"后执行 6 步流程：**
1. 创建任务
2. 上传输入文件
3. 百炼标题工作流
4. Coze 图片工作流
5. 百炼属性工作流
6. **组装草稿** → DRAFT_READY

### 2. 任务详情页 (task.html)

**状态：DRAFT_READY**

显示完整草稿内容：
- 工作流卡片（标题、图片、属性、视频）
- 草稿预览：
  - 属性表格
  - SKU 表格
  - 图片按槽位分组（主图、详情图、SKU图）
  - 视频信息

**黄色警告提示：**
> 草稿已就绪，请审查标题、图片、属性、SKU
> 
> - **图片不满意**：点击"重新优化图片"，标记问题图片并提交优化请求
> - **标题或属性不满意**：重新运行对应的工作流
> - **草稿满意**：点击"生成发布参数"

**操作按钮（底部）：**
- 重新优化图片（DRAFT_READY 时可用）
- 生成发布参数（DRAFT_READY 时可用）
- 发布（READY_FOR_PUBLISH 时可用）

### 3. 图片审核页 (image-review.html)

**显示草稿中的所有图片：**
- 主图（5张）
- 详情图（8张）
- SKU图（3张）

**标记不满意的图片：**
1. 点击图片卡片
2. 选择不满意原因（标签）
3. 填写详细说明（可选）
4. 上传参考图（可选，最多3张）
5. 保存标记

**提交优化请求：**
- 生成 JSON payload，包含所有标记的槽位
- 后端会重新运行图片工作流，只生成标记的槽位
- 自动重新组装草稿

### 4. 运营配置管理页 (operations-config.html)

**功能概述：**
在线管理物流模板和数量报价配置，支持表格编辑和Excel批量导入导出。

**物流配置表格：**
- 款式编码
- 运费模板名称
- 支持新增、删除行

**数量报价表格：**
- 款式编码
- 起订量
- 单价（元）
- 支持新增、删除行
- 自动校验：同款式起订量增加时单价应递减

**操作功能：**
- 💾 保存配置：校验后写入 `config/operations.xlsx`
- 📥 下载Excel：下载当前配置文件模板
- 📤 上传Excel：批量导入运营配置

**数据校验：**
- 款式编码、模板名称不能为空
- 起订量、单价必须大于0
- 同款式的报价阶梯必须单价递减

**后端API对接：**
- `GET /api/v2/operations-config` - 读取配置
- `PUT /api/v2/operations-config` - 保存配置
- `POST /api/v2/operations-config/upload` - 上传Excel
- `GET /api/v2/operations-config/download` - 下载Excel

## 🔄 完整的后端流程

```
1. POST /api/v2/tasks
   创建任务 → CREATED

2. 上传文件到 inputs/{task_id}/

3. POST /api/v2/tasks/{task_id}/attribute-workflow/run
   运行三路工作流并组装草稿 → DRAFT_READY
   (包含 title、images、shuxing 三个工作流的输入)

4. 【人工审查草稿】
   - 查看标题、图片、属性、SKU
   - 如果不满意：标记问题 → 重新运行工作流 → 重新组装
   - 如果满意：继续下一步

5. POST /api/v2/tasks/{task_id}/videos (可选)
   设置主图视频和介绍视频

6. POST /api/v2/tasks/{task_id}/prepare-payload
   上传图片到1688相册 + 生成发布参数 → READY_FOR_PUBLISH

7. POST /api/v2/tasks/{task_id}/publish
   正式发布 → PUBLISHED
```

## 📝 workflow.json 字段映射

前端表单字段对应后端 `inputs/{task_id}/workflow.json` 的结构：

```json
{
  "title": {
    "product_info": "黑胶贝壳帽",        // form.productName
    "current_title": "",                // form.currentTitle
    "task_type": "",                   // form.taskType
    "max_results": 10,                 // form.maxResults
    "top_k": 10,                       // form.topK
    "candidate_count": 3,              // form.candidateCount
    "brand_name": ""                   // form.brandName
  },
  "images": {
    "Product_Name": "黑胶贝壳帽",       // form.productName (同一个)
    "parameters": "卡其色,黑色,粉色",   // form.parameters
    "platform": "1688"                 // form.platform
  },
  "shuxing": {
    "product_name": "黑胶贝壳帽",       // form.productName (同一个)
    "lieu": "成人帽"                    // form.lieu
  }
}
```

**图片文件映射（Coze）：**
- `main_image[]`: form.mainImages
- `moban`: form.templateImage[0]
- `detail_image[]`: form.detailImages

## 🎯 关键设计决策

### 1. 停止点在 DRAFT_READY
- ✅ 组装草稿后停止，用户审查完整草稿
- ✅ prepare-payload 才上传图片到相册
- ❌ ~~停在工作流完成，用户看不到完整草稿~~

### 2. 产品名称统一
- ✅ 一个字段，三个工作流共用
- ❌ ~~三个独立字段，用户需要填三次~~

### 3. 图片优化时机
- ✅ DRAFT_READY 时可以优化，按槽位精准替换
- ✅ 优化后自动重新组装草稿
- ✅ 其他槽位不受影响

### 4. 状态机
```
CREATED
  → CONTEXT_READY
  → WORKFLOWS_RUNNING
  → RESULTS_READY
  → DRAFT_READY ⚠️ 【停在这里人工审查】
  → ASSET_PREPARING
  → READY_FOR_PUBLISH
  → PUBLISHING
  → PUBLISHED
```

## 🔧 技术栈

- **Vue 3 Composition API** (CDN, 无构建工具)
- **Element Plus** UI 框架
- **CSS 自定义属性** 主题
- **共享组件架构** (AppSidebar)

## 🎨 样式规范

- 主色：`--accent: #0369A1`
- 侧边栏：220px 固定宽度
- 字体：系统默认 sans-serif
- 代码字体：Fira Code

## ✅ 已完成的功能

- [x] 5 个页面完整实现
- [x] 表单字段对齐后端真实结构
- [x] 6 步流程动画演示
- [x] 图片按槽位审核与标记
- [x] 运营配置在线编辑和Excel上传下载
- [x] 状态机正确流转
- [x] 侧边栏导航
- [x] 发布确认对话框
- [x] 响应式布局

## 📌 注意事项

1. **纯静态预览**：所有数据为示例，不发起真实网络请求
2. **槽位命名**：严格遵循 `主图N` / `详情图N` / `SKU图N` 格式
3. **图片优化**：按槽位名匹配，不依赖数组下标或URL
4. **视频转码**：prepare-payload 会检查转码状态，未完成会阻断

## 🚧 后续扩展

1. 连接真实后端 API
2. 添加轮询机制（工作流执行状态）
3. 实现图片预览放大
4. 添加历史版本对比
5. 支持批量任务创建
