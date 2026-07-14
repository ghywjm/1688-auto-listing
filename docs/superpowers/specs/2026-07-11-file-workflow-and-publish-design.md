# 纯文件续跑与正式发布设计

## 目标

移除测试流程对本地审核网页的依赖。用户在 VS Code 编辑任务目录中的 YAML 文件，命令行按阶段校验、暂停、上传相册和发布。发布商品必须单独显式确认，不能由任何续跑命令自动触发。

## 命令与阶段

```text
python -m auto_listing.app run --input inputs/TEST-001.yaml
  生成类目、标题、图片与 product_draft.yaml，等待人工填写。

python -m auto_listing.app continue --job TEST-001
  校验 product_draft.yaml；若 getSubSchema 发现新增必填规则，更新补充字段并再次停止；全部通过后进入内容已确认。

python -m auto_listing.app prepare-payload --job TEST-001
  逐张上传已本地化图片至 1688 相册，生成并校验 publish_payload.json，最终进入 READY_FOR_PUBLISH。

python -m auto_listing.app publish --job TEST-001
  仅在验证通过后提示输入 PUBLISH-TEST-001；确认后调用 alibaba.new.product.add。
```

`run`、`continue` 和 `prepare-payload` 绝不调用商品发布接口。`publish` 也不能通过命令行参数跳过交互确认。

## 人工文件

`output/{job_id}/product_draft.yaml` 是唯一人工编辑入口，按可读名称呈现标题、普通属性、销售属性、SKU、交易和物流字段。属性 ID、Schema 组件 ID、图片相册 ID、场景和签名不允许人工填写。普通属性选项和销售属性选项来自本任务实时 Schema；SKU 组合使用“尺码=可调节”这类文本，程序在构造 Payload 时映射回 ID。

当 `continue` 发现品牌、销售属性、报价方式或物流选择触发新的 `getSubSchema` 规则时，生成 `product_draft.required.yaml`，该文件只展示新增或变更的必填字段及允许选项。未通过校验时生成 `product_draft.validation.json`，逐项说明文件路径、字段、原因和修复建议。

## 上传审计与恢复

图片先使用本地化后的 `images/original/` 文件，不再依赖 Coze 临时 URL。相册上传使用配置相册名；每次外部写操作前后都追加写入：

```text
upload_events.jsonl
image_upload_plan.json
image_uploads.json
```

`upload_events.jsonl` 一行对应一次接口动作，包含时间、角色、序号、文件名、事件类型、结果和脱敏请求 ID；不含 API Key、Access Token 或签名。每张图片成功后立即写入 `image_uploads.json`，中断恢复时按 SHA-256 跳过已上传图片。

## 发布设计

发布前重新读取最新 Schema 与 SubSchema，校验 `product_draft.yaml`、本地图片、相册引用和 `publish_payload.json`。只有零 error 的 `validation.json` 才允许进入发布确认。

发布调用使用官方 `alibaba.new.product.add`，请求业务字段为 `catId`、`scene` 和序列化后的 `dataBody`。认证、签名和 Access Token 只保留在现有 1688 客户端中。

发布前原子写入 `publish_intent.json`，其中含任务 ID、Payload SHA-256、开始时间和状态 `SUBMISSION_STARTED`。收到确定响应后保存：

```text
publish_request.json      # 脱敏且不含凭证的请求摘要
publish_response.json     # 官方原始响应
publish_result.json       # itemId、offerStatus、qualityScore、商品链接
```

从 `result.bizData.dataJson` 解析 `itemId`、`offerStatus` 和 `qualityScore`。仅当明确成功且得到 itemId 时，状态改为 `PUBLISHED`；商品链接按 `https://detail.1688.com/offer/{itemId}.html` 生成并标记为待人工点击验证。

网络超时、连接断开或响应无法解析时，保留 `publish_intent.json` 并将任务标记 `PUBLISH_UNKNOWN`，拒绝自动重发。必须先查询或人工确认店铺中是否已创建 itemId，才允许选择恢复或人工关闭任务。

## 状态与安全边界

```text
DRAFT_REVIEW
→ CONTENT_CONFIRMED
→ ASSET_PREPARING
→ READY_FOR_PUBLISH
→ PUBLISHING
→ PUBLISHED | PUBLISH_UNKNOWN | PUBLISH_FAILED
```

删除或修改 `product_draft.yaml` 后必须重新执行 `continue`；其内容摘要变化后，已生成的 Payload 失效，需要重新执行 `prepare-payload`。图片相册引用可按 SHA-256 复用，但发布请求绝不自动重试。

## 验收标准

1. 不启动 Web 服务也能完成从 `run` 到 `READY_FOR_PUBLISH`。
2. 每个必须人工输入项均在 YAML 中有中文说明、允许值或明确填写格式。
3. 每张相册图片上传都有独立审计事件和持久化回执。
4. 所有测试和默认命令均不可到达 `alibaba.new.product.add`。
5. 只有 `publish` 命令的精确交互确认才能调用发布接口。
6. 发布成功持久化 itemId、状态、质量分与商品链接；结果不确定时绝不自动重发。
