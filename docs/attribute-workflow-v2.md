# 属性工作流 V2 接入

## 调用模型

属性分支使用阿里云百炼应用的 OpenAI 兼容 Responses API，并启用 `background=true`。本服务
只执行一次提交或一次状态刷新，不在 HTTP 请求内轮询：

```text
POST /api/v2/tasks/{task_id}/workflows/attributes/submit
POST /api/v2/tasks/{task_id}/workflows/attributes/refresh
```

本地目录场景应优先调用：

```text
POST /api/v2/tasks/{task_id}/workflows/attributes/submit-from-directory
```

请求体只提供稳定目录引用和文本字段：

```json
{
  "input_ref": "TEST-001-images",
  "product_code": "TEST-001",
  "product_name": "按动橡皮擦",
  "lieu": "橡皮擦"
}
```

程序与标题分支共同读取 `inputs/TEST-001-images/main/`，在内存中生成 Base64 Data URL，
再按百炼开始节点契约提交：

```json
{
  "image": [{"name": "image-1.jpg", "url": "data:image/jpeg;base64,..."}],
  "lieu": "橡皮擦",
  "product_name": "按动橡皮擦"
}
```

Base64 不写入任务产物；系统只保存 `attributes/input_manifest.json` 文件哈希清单。

环境变量使用独立属性应用，不能与标题 App ID 混用：

```dotenv
BAILIAN_ATTRIBUTE_API_KEY=
BAILIAN_ATTRIBUTE_APP_ID=
AUTO_LISTING_BAILIAN_ATTRIBUTE_PROMPT=执行商品属性工作流
```

提交前写入 `attributes/submission_intent.json`，得到远程 ID 后写入
`attributes/submission.json`。只有提交意图而没有远程 ID 时，任务结果不确定，系统禁止自动
重发。相同输入复用原远程 ID，不同输入不能覆盖已锁定快照。

## 输入与输出契约

服务内部使用 `AttributeWorkflowTaskInputV2` 锁定任务、商品和目录事实：

```json
{
  "contract_version": "2.0",
  "job_id": "JOB-001",
  "product_code": "ADXPC",
  "product_name": "按动橡皮擦",
  "input_ref": "TEST-001-images",
  "facts": {"lieu": "橡皮擦"}
}
```

百炼开始节点不接收这个内部对象，只接收前述 `image`、`lieu` 和 `product_name` 三个正式
`biz_params` 字段。

完成响应按 `output` 和 `content` 顺序拼接所有 `output_text`。拼接结果必须是一个 JSON 对象，
不接受 Markdown 围栏、解释文字、多个对象或非对象根值。规范化结果保存为
`attributes/normalized.v2.json`。

属性结果必须包含类目、场景、普通属性、销售属性、真实 SKU、库存、报价决策和动态组件值。
`schema_hash` 只作为工作流内部指纹保存，不能当作最终发布 Schema hash。

`sku_table.weight/length/width/height` 的含义固定为每个 SKU 最终打包后的发货件重尺。运营 Excel
没有这些列，也不能覆盖这些值。

## 三路汇合

标题、图片和属性全部完成后调用：

```text
POST /api/v2/tasks/{task_id}/assemble-draft
```

多款式无法唯一匹配运营配置时，请求体可显式指定：

```json
{"operations_profile_id":"ERASER-ZJ"}
```

图片工作流应输出 `SKU图:<key>` 标签。`key` 优先匹配 `sku_code`，其次完全匹配
`image_binding_key`。多 SKU 只有 `SKU图1` 这类序号标签时流程会阻断，不按数组顺序猜测。

汇合时重新调用完整 `getSchema`，按 Schema `name`（如 `p-1234`）解析属性，锁定运营 profile，
再执行一次不含正式图片的预检 `getSubSchema`。预检结果不能用于最终发布清单。

## 最终 Payload

`prepare-payload` 先上传主图、详情图和 SKU 图并替换成 1688 相册 URL，然后至少调用一次携带
正式 URL 的 `getSubSchema`。连续两轮完整 Schema hash 相同才视为稳定，最多三轮。最终产物：

```text
schema/final.raw.json
schema/final.normalized.json
schema/resolution_trace.json
publish_payload.json
publish_manifest.json
```

Manifest 同时绑定草稿 revision、最终 Schema hash、运营工作簿 SHA-256 和 Payload SHA-256。
四项任一变化都会阻止正式发布。
