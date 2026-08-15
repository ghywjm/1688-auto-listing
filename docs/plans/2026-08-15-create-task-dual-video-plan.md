# 单页创建任务与双视频实施计划

> **执行方式：** 当前任务内按 TDD 执行，不使用子代理或 Superpowers；阶段末独立提交。

**目标：** 使前端一次调用不可变输入快照接口，同时上传原有参数、四类图片、主视频和介绍视频，失败后使用同一任务 ID 幂等恢复。

**架构：** 浏览器不再先创建任务或使用旧 `/inputs/upload`。`PUT /tasks/{taskId}/input-snapshot` 负责任务、参数和素材的原子快照，成功后前端并行启动三路工作流；任一步中断均可重放。

### Task 1：锁定前端契约

- 新建 `tests/unit/test_frontend_create_task_contract.py`。
- 先断言 API 包含 `putTaskInputSnapshot`、`main_video`、`intro_video`，且页面不再调用 `createTask`、`uploadInputs`、`TaskStorage`。
- 运行测试确认在旧实现上失败。

### Task 2：接入不可变输入快照

- 修改 `frontend/src/api/client.js`，用 multipart PUT 提交 `album_name`、`workflow_json`、四类图片和两个视频槽位。
- 修改 `frontend/src/pages/NewTask.js`，删除前端单独创建任务和浏览器任务存储。
- 把流程改为“保存快照→启动三路工作流”，同一表单可重试继续。

### Task 3：表单约束和验证

- 主图与 SKU 图都为必填，两个视频各最多一个。
- 视频仅允许 MP4/MOV/AVI，单个不超过 50 MiB，与后端校验一致。
- 运行静态契约、Node 语法检查、Vite 生产构建和相关后端输入快照测试。
- 提交 `feat: create tasks from immutable inputs`。
