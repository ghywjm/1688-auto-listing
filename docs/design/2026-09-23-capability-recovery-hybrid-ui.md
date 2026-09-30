# 能力级断点恢复与混合工作台设计

## 目标

让标题、同行属性、图片三个能力可以独立查询、恢复和重试，同时保留主 Agent 的整体 checkpoint。工作台负责展示事实和执行操作，AI 对话只负责解释事件、提示原因和提供同一操作的快捷入口。

## 后端契约

- `GET /api/v2/agent/sessions/{session_id}/capabilities` 返回能力级状态、外部任务 ID、错误、尝试次数和 `available_actions`。
- `POST /api/v2/agent/sessions/{session_id}/capabilities/{capability}/refresh` 只查询已有外部任务，不创建新提交。
- `POST /api/v2/agent/sessions/{session_id}/capabilities/{capability}/retry` 仅在后端判断可重试时创建下一次幂等执行。
- `POST /api/v2/agent/sessions/{session_id}/capabilities/{capability}/resume` 用于同行人工操作后的原 checkpoint 恢复。
- 主 Agent 恢复继续使用现有 Session checkpoint；能力结果全部满足汇合条件后，才能进入 Draft、Payload 和发布确认。

能力状态区分技术状态和业务状态。远端 `COMPLETED` 但输出为空或无法解析时，状态为 `INVALID`，并保留原始响应引用，不能展示为成功。

## 工作台

工作流时间线显示标题、同行属性、图片、草稿和发布五个节点。前三个能力节点分别展示状态、更新时间、外部任务 ID、尝试次数、错误原因和可用操作。操作按钮由后端 `available_actions` 驱动，前端不自行推断重试资格。草稿和发布节点只在前置条件满足时开放。

## 对话辅助

对话流订阅同一 Session 事件，生成简洁说明，例如“图片任务已完成，但返回 0 张图片，无法组装草稿”。消息中的操作按钮调用能力级恢复接口，不能改变后端状态或绕过发布确认。工作台和对话展示同一事实源，避免两个状态体系分叉。

## 恢复规则

已完成能力不重复执行；`refresh` 不重复提交；`retry` 受执行预算限制；`resume` 只恢复原 checkpoint。主 Agent 在能力级操作完成后可从同一 Session checkpoint 继续，发布前仍需要明确人工确认。

## 验收

验证一个能力等待外部、一个能力结果无效、一个能力成功时，工作台能并列展示三种状态；单能力刷新或重试不会创建重复外部任务；能力完成后可恢复主 Agent；错误、原始响应和操作事件可在工作台与对话中追踪。
