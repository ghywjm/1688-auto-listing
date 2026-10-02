# 生产链路收敛说明

## 当前唯一入口

新商品从 `POST /api/v2/agent/sessions` 开始，经素材上传、Commit 和 Agent Run 进入标题、属性、
图片三路并行能力。前端只访问 Agent Session 和 `/api/v2/tasks/*`，所有任务事实由 SQLite、
Agent Run 和任务产物保存。

创建页表单与 AI 助手使用同一个草稿 Session。表单通过 revision CAS 更新，素材即时写入
SessionAsset，消息和待确认动作写入 SQLite；刷新页面不会创建第二个 Session。助手确认创建时
复用正式 Commit 和 Scheduler，因此同一操作只产生一个 Task 和一个 Run。

标题与属性已经代码化，图片仍使用 Coze。Coze 属于当前图片能力的内部实现，不对浏览器暴露
旧工作流提交接口。

## 已删除入口

以下路径不再注册，调用会返回 `404`：

- 全部 `/api/jobs/*` 兼容路径。
- `/api/v2/tasks/{id}/workflows/*/submit-from-directory`。
- `/api/v2/tasks/{id}/attribute-workflow/run`。
- `/api/v2/tasks/{id}/workflows/refresh-all`。
- `/api/v2/full-pipeline/*`。
- `/api/v2/inputs/upload` 和旧输入快照入口。
- `/live/*`、`/preview/*` 和旧审核页面。

旧 `JobStore`、YAML Runner、人工 `attributes.yaml`、旧 Vue 页面和 Element Plus 假数据预览
不再属于生产系统。

## 调用方迁移

| 旧行为 | 当前替代 |
| --- | --- |
| 直接创建 v2 任务后逐路提交 | 创建 Session、上传素材、Commit、启动 Run |
| 浏览器轮询各外部工作流 | 后端 Scheduler 推进，前端读取能力状态 |
| 全量 refresh-all | 分别刷新 `title`、`attributes` 或 `images` |
| 全流程失败后从头运行 | 对失败能力调用 `resume` 或 `retry` |
| 单独调用同步属性端点 | Agent 内部执行代码化属性图 |
| 旧详情页手动准备和发布 | 工作台解析待处理发布确认 interaction |
| 静态助手消息或另建对话任务 | Session 消息、事实快照、持久化确认动作 |

## 历史任务

生产读取器仍能读取当前 SQLite 中已有 v2 任务和 Agent Session。删除任务必须使用服务端返回的
`can_delete`、任务 ID 确认词和 revision；删除本地任务不会删除已经发布的 1688 商品。

旧目录或旧数据库不会自动迁移为 Agent Session。需要继续处理的旧商品，应从当前创建页面创建
新 Session 并重新上传真实素材。

## 部署检查

1. 确认前端构建只包含四个正式页面。
2. 确认旧接口返回 `404`。
3. 确认 Session 创建、素材上传、Commit 和 Run 均可用。
4. 确认三路能力可独立显示并独立恢复。
5. 确认发布确认会恢复原 Run，发布结果能显示商品链接。
6. 确认浏览器自动化仅通过私网从云端访问。
7. 确认助手刷新后恢复消息与待确认动作，重复确认不重复创建 Task/Run。
8. 确认助手能力动作与 `GET .../capabilities` 返回的 `available_actions` 一致。
