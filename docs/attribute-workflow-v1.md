# 属性工作流 v1 接入

新流水线不再生成或等待人工填写 `attributes.yaml`。属性工作流通过一个可替换 HTTP 适配器接入：

```dotenv
AUTO_LISTING_ATTRIBUTE_WORKFLOW_URL=https://workflow.example.com/attributes
ATTRIBUTE_WORKFLOW_API_KEY=
```

服务端向该地址发送 `application/contracts.py` 定义的 `AttributeWorkflowInputV1` JSON，
并要求响应严格符合 `AttributeWorkflowOutputV1`。未知字段、旧 Schema 摘要、未决属性、
非法选项和有歧义的销售属性图片绑定都会阻断草稿生成。

如果百炼标题或 Coze 图片已经配置，应用会在调用属性端点前读取对应任务的规范化结果：
Coze 图片覆盖请求中的占位 `image_result`，百炼候选在草稿组装时写入标题字段。已配置但
尚未完成的分支会阻断本次属性调用，不会静默退化。

调用顺序：

1. `POST /api/v2/tasks` 创建任务。
2. `POST /api/v2/tasks/{task_id}/attribute-workflow/run` 提交 v1 输入。
3. 应用依次记录 `CONTEXT_READY`、`WORKFLOWS_RUNNING`、`RESULTS_READY` 和
   `DRAFT_READY` 状态事件。
4. 外部调用失败时任务保留在 `WORKFLOWS_RUNNING`，相同输入可安全重试。
5. 已到 `DRAFT_READY` 的重复请求直接返回现有草稿，不再次调用外部工作流。

输入和输出契约快照保存在任务目录的 `pipeline/` 子目录，并随任务保留策略统一清理；
API Key 只存在于请求头，不写入输入、草稿或日志产物。
