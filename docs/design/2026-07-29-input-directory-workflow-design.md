# 输入目录工作流恢复设计

## 背景

清理提交 `1c123545436ec90ace101b9831d99eac45e63346` 把 `inputs/` 整体误判为历史测试产物，
删除了 `inputs/TEST-001-images/` 下的本地图片入参。当前代码虽然保留了
`discover_coze_input_images` 和 `discover_bailian_main_images`，但它们没有生产调用者，
因此本地目录输入能力并未真正恢复。

旧 YAML 运行器曾把标题主图上传到 1688 相册后再提交百炼。本次明确不恢复该中转方式：
HTTP 接口接收本地输入目录引用，服务在内存中读取图片并编码为 Base64 Data URL，随百炼请求
直接提交，不创建 1688 相册图片或其他远程中转资产。

## 目标

- 恢复 `inputs/TEST-001-images/**`，保留原有目录约定。
- 让百炼和 Coze 都可以通过受限的本地输入目录发起真实任务。
- 百炼目录输入把 `main/` 图片在内存中编码为 Data URL，再复用现有标题工作流。
- Coze 目录输入扫描本地图片后，复用现有图片上传和异步工作流。
- 保留现有直接 JSON 提交接口及其契约。
- 各层通过明确端口连接，避免 HTTP、文件系统和远程 AI 客户端互相渗透。

## 非目标

- 不恢复 `yaml_job_runner.py`、`job_input.py` 或 YAML 启动命令。
- 不恢复人工审核网页、旧状态机、旧 `JobStore` 或旧草稿编辑流程。
- 不恢复永久保存远程下载图片的逻辑。
- 不允许 API 调用方传入任意绝对路径。
- 不改变现有 `TitleWorkflowInput` 和 `ImageWorkflowInput` 契约。
- 不把本地标题图片上传到 1688 相册或其他图床。
- 不把 Base64 图片内容写入任务产物、数据库或日志。

## 方案比较

### 方案一：只恢复图片文件

改动最少，但目录扫描仍然只有测试调用者，真实入口仍要求调用方手工枚举所有文件路径，
无法恢复原有自动收集能力。

### 方案二：给现有工作流输入增加 `input_directory`

接口数量较少，但会把本地文件系统语义混入远程工作流领域契约，并产生
“目录和显式图片字段能否同时填写”的长期分支，耦合较高。

### 方案三：独立目录输入适配层

新增目录输入契约和编排服务，把输入引用解析、图片发现和标题主图相册准备完成后，
转换为现有远程工作流输入。现有 `AiWorkflow` 无需感知文件系统，是本次采用的方案。

## 目录与安全边界

`Settings` 新增 `input_dir`，默认值为项目内的 `inputs/`，对应环境变量
`AUTO_LISTING_INPUT_DIR`。`resolved_input_dir` 必须位于当前项目根目录内。

HTTP 请求只接收 `input_ref`，例如 `TEST-001-images`。解析器将它视为输入根目录下的相对引用：

- 拒绝空值、绝对路径和 Windows 盘符路径。
- 解析后的目录必须仍位于配置的输入根目录内。
- 符号链接解析后若逃逸输入根目录，同样拒绝。
- 引用必须指向真实目录。

目录结构保持：

```text
inputs/<input_ref>/
├── main/
├── detail_image/
├── comimage/
├── sku/
└── moban/
```

`main`、`detail_image`、`comimage` 至少各一张图片，`sku` 可为空，`moban` 必须恰好一张。
标题工作流只读取 `main/`。

## 分层组件

### 输入目录解析器

输入目录解析器只负责把安全的 `input_ref` 转换成项目内目录，并调用现有图片发现函数。
它不依赖 FastAPI、百炼、Coze 或 1688 客户端。

### 本地标题图片编码器

本地标题图片编码器读取 `main/` 图片，验证文件非空、格式和大小，在内存中转换成
`data:<MIME>;base64,<content>`。编码器不调用 1688、不访问百炼，也不写任何产物。

支持 JPEG、PNG 和 WebP；单张图片上限为 20 MiB，与百炼本地图片输入限制保持一致。
编码后的 Data URL 仅在当前提交调用的内存对象中存在。官方资料说明应用视觉输入支持
Base64 Data URL；若当前工作流自定义 `image_url` 参数拒绝 Data URL，适配器返回明确错误，
不会回退到 1688 相册上传。

### 目录 AI 编排服务

目录 AI 编排服务组合输入目录解析器、本地标题图片编码器和现有 `AiWorkflow`：

- 标题提交：解析输入目录 → 内存编码主图 → 构造 `TitleWorkflowInput` → 委托
  `AiWorkflow.submit_title`。
- 图片提交：解析并扫描输入目录 → 构造 `ImageWorkflowInput` → 委托
  `AiWorkflow.submit_images`。

为避免把 Data URL 持久化，`AiWorkflow.submit_title` 增加可选的审计输入快照参数。
普通 URL 提交继续保存原 `TitleWorkflowInput`；目录提交保存目录请求模型，只把 Data URL
用于本次远程调用。

### HTTP 接口

新增两个 v2 接口：

- `POST /api/v2/tasks/{task_id}/workflows/title/submit-from-directory`
- `POST /api/v2/tasks/{task_id}/workflows/images/submit-from-directory`

标题请求包含 `input_ref` 和现有标题输入中的非图片字段。图片请求包含 `input_ref` 和
现有 Coze 输入中的非图片字段。接口返回现有 `RemoteRunResult`。

已有接口保持不变：

- `POST /api/jobs/{job_id}/workflows/title/submit`
- `POST /api/jobs/{job_id}/workflows/title/refresh`
- `POST /api/jobs/{job_id}/workflows/images/submit`
- `POST /api/jobs/{job_id}/workflows/images/refresh`

## 错误语义

- 非法或逃逸的 `input_ref`：HTTP 400。
- 输入目录不存在、必填目录为空、模板数量错误：HTTP 400。
- 百炼或 Coze 能力未配置：HTTP 503。
- 本地图片格式或大小不符合要求：HTTP 400。
- 远程 AI 平台调用失败：沿用现有外部工作流错误映射。
- 同一任务已锁定不同输入：HTTP 400，继续沿用现有输入快照保护。

## 数据与保留时间

用户提供的 `inputs/` 是源数据，不由任务清理服务删除。任务运行生成的以下审计产物继续放在
`output/<task_id>/`，按任务 `retention_until` 统一清理：

- `title/input.json`
- `title/submission.json`
- `images/input.json`
- 工作流状态、原始响应和规范化结果

目录标题提交的 `title/input.json` 只包含 `input_ref` 和业务字段，不包含 Data URL。
远程图片下载仍使用 `TemporaryImageWorkspace`，退出本轮上下文后释放。

## 测试策略

1. 恢复输入图片后执行目录发现测试，确认原目录结构可被识别。
2. 为安全引用解析编写路径逃逸、绝对路径、缺失目录和正常目录测试。
3. 为本地标题图片编码器编写格式、大小、Data URL 和不落盘测试。
4. 为目录 AI 编排服务验证两类输入转换及对现有 `AiWorkflow` 的委托。
5. 为两个 v2 接口验证成功、400、503 和认证行为。
6. 每层测试通过后提交，最终运行全量 pytest、覆盖率、Ruff 和 MyPy。

## 参考资料

- [百炼工作流应用调用说明](https://help.aliyun.com/zh/model-studio/invoke-workflow-application/)
- [百炼应用本地图片 Base64 Data URL 示例](https://help.aliyun.com/en/model-studio/new-agent-application-api-reference)
