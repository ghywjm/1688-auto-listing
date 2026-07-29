# 属性工作流 V2 异步接入与草稿补全设计

- 日期：2026-07-29
- 状态：已确认（第二次修订）
- 范围：属性工作流异步调用、三路结果合并、运营配置补全、动态 Schema 收敛

## 1. 背景

现有系统已经具备百炼标题、Coze 图片、1688 Schema、`getSubSchema`、图片上传和正式发布能力，
但属性工作流仍按单次同步 HTTP 请求设计。真实属性工作流运行在阿里云百炼应用中，会自行完成
类目搜索、实时 Schema 查询、聚水潭 SKU 查询、属性填写和报价方式判断，最终通过异步
Responses API 返回结果。

真实属性结果已经包含：

- 类目 ID、类目名称和发布场景；
- 普通属性和销售属性；
- 真实 SKU、库存、货号、成本价和参考价；
- 规格图片绑定键；
- 报价方式判断；
- 发货地址、运费类型和动态组件值；
- 每个 SKU 最终打包后的重量、长度、宽度和高度。

真实属性结果不负责最终标题、主图、详情图和 SKU 成品图；当报价方式为按产品数量报价时，
也不会生成阶梯价格；运费模板 ID 需要从运营配置补充。

## 2. 目标

1. 使用百炼官方异步 Responses API 调用属性工作流。
2. 允许标题、图片和属性三条远程分支并行运行。
3. 在三条分支全部完成后生成唯一、可恢复的内部商品草稿。
4. 使用版本化运营 Excel 补充数量报价、发货地址、运费模板和通用交易策略。
5. 使用最新完整 Schema 和 `getSubSchema` 反复校验动态字段，直到表单规则稳定。
6. 将最终草稿、运营配置、Schema 和 Payload 通过摘要绑定，阻止陈旧结果发布。
7. 继续维持显式发布确认、远程结果未知时禁止自动重试等安全边界。

## 3. 非目标

- 不让运营人员编辑任务级 YAML 或 JSON 草稿。
- 不从 Word 或自由格式文档提取报价、模板 ID 或数值字段。
- 不使用商品名称进行模糊配置匹配。
- 不根据成本价或参考价自动推导销售价。
- 不在单次 HTTP 请求中持续轮询百炼任务。
- 不自动删除百炼远程任务记录。
- 不把百炼、1688、聚水潭或运营密钥写入任务产物。

## 4. 总体架构

```text
创建任务并锁定商品上下文
  ├─ 百炼标题：submit → refresh → 标题候选
  ├─ Coze 图片：submit → refresh → 主图/详情图/SKU 图
  └─ 百炼属性：submit → refresh → 类目/属性/SKU/报价决策
                       ↓
                   RESULTS_READY
                       ↓
               获取完整实时 Schema
                       ↓
        合并标题、图片、属性、SKU 和运营配置
                       ↓
       初步 getSubSchema，发现动态报价和物流字段
                       ↓
                   DRAFT_READY
                       ↓
           上传图片并绑定正式 1688 URL
                       ↓
      最终 getSubSchema → 合并/重载，最多三轮
                       ↓
       按最终动态 Schema 生成并校验 Payload
                       ↓
               READY_FOR_PUBLISH
                       ↓
              显式确认后执行正式发布
```

系统按职责拆为六个应用组件：

1. `AttributeWorkflowOrchestrator`：提交、刷新和恢复百炼属性任务。
2. `AttributeWorkflowV2Normalizer`：把 Responses API 的文本结果严格解析为 V2 结果。
3. `OperationsProfileResolver`：读取、匹配、验证并锁定运营配置。
4. `DraftEnrichmentService`：合并三条工作流结果和运营配置。
5. `DynamicSchemaResolver`：执行上传前的动态字段发现和上传后的最终 Schema 收敛。
6. `AssetBoundPayloadPreparer`：上传图片、绑定正式 1688 URL，并使用最终 Schema 生成 Payload。

## 5. 百炼异步调用

### 5.1 官方接口

属性工作流使用北京地域的官方兼容接口：

```text
POST https://dashscope.aliyuncs.com/api/v2/apps/agent/{APP_ID}/compatible-mode/v1/responses
GET  https://dashscope.aliyuncs.com/api/v2/apps/agent/{APP_ID}/compatible-mode/v1/responses/{RESPONSE_ID}
```

提交请求固定设置：

```json
{
  "input": "执行商品属性工作流",
  "background": true,
  "biz_params": {}
}
```

`biz_params` 由适配器根据版本化内部输入映射，不允许 Web 路由直接接收任意远程参数。

### 5.2 内部输入

`AttributeWorkflowTaskInputV2` 包含：

- `contract_version="2.0"`；
- `job_id`；
- `product_code`；
- `product_name`；
- `input_ref`；
- `facts`。

其中 `facts` 只允许 JSON 值，不包含密钥、绝对本地路径或图片 Base64。适配器负责把这些稳定
业务字段转换为百炼应用实际使用的自定义变量名。百炼开始节点参数变更时只修改适配器和契约
版本，不让供应商字段扩散到领域模型。

### 5.3 客户端复用

现有 `BailianAsyncClient` 已实现官方 Responses API。实现时将其通用化为
`BailianResponsesAsyncClient`，分别实例化标题客户端和属性客户端：

```dotenv
BAILIAN_API_KEY=
BAILIAN_APP_ID=
BAILIAN_ATTRIBUTE_API_KEY=
BAILIAN_ATTRIBUTE_APP_ID=
AUTO_LISTING_BAILIAN_ATTRIBUTE_PROMPT=执行商品属性工作流
```

标题与属性可以复用同一个 API Key，但必须使用独立 App ID 配置。任一应用的 App ID 和 API Key
必须成对出现，禁止半配置启动。

### 5.4 状态映射

| 百炼状态 | 内部状态 |
| --- | --- |
| `queued` | `QUEUED` |
| `running`、`in_progress` | `RUNNING` |
| `completed` | `COMPLETED` |
| `failed` | `FAILED` |
| `cancelled` | `CANCELLED` |

一次 `refresh` 只查询一次远程状态。调度方根据返回状态决定何时再次调用，不在服务端请求内
睡眠轮询。异步模式不启用流式输出。

### 5.5 提交幂等

远程提交前写入：

```text
attributes/submission_intent.json
```

成功获得远程 ID 后写入：

```text
attributes/submission.json
```

相同输入重复提交时返回已保存远程 ID。已保存输入与新输入不一致时拒绝覆盖。若存在提交意图
但没有远程 ID，结果视为不确定，禁止自动重新提交；运营确认远程状态后应创建新任务处理。

## 6. HTTP 接口

新增规范接口：

```text
POST /api/v2/tasks/{task_id}/workflows/attributes/submit
POST /api/v2/tasks/{task_id}/workflows/attributes/refresh
POST /api/v2/tasks/{task_id}/assemble-draft
```

- `submit` 返回统一 `RemoteRunResult`。
- `refresh` 返回一次查询结果；完成时保存原始响应并执行 V2 规范化。
- `assemble-draft` 只进行本地合并、1688 只读查询和上传前动态字段预检，不上传图片、不发布商品。
- `assemble-draft` 为幂等操作；相同输入和配置返回同一草稿。
- 既有 `prepare-payload` 负责图片上传、正式 URL 绑定、最终 `getSubSchema` 和 Payload 生成。

现有同步路径 `/api/v2/tasks/{task_id}/attribute-workflow/run` 被上述三步替代，不保留同步远程调用
语义。

## 7. Responses 输出解析

完成响应先完整保存为 `attributes/raw_response.json`，再按以下规则解析：

1. 按 `output` 数组顺序遍历 `type="message"` 的项目。
2. 按内容顺序收集 `type="output_text"` 的 `text`。
3. 将文本直接拼接并去除首尾空白。
4. 文本必须是单个合法 JSON 对象。
5. 拒绝 Markdown 代码围栏、JSON 前后解释文字、多个 JSON 对象或非对象根值。

远程状态为 `completed` 但输出不符合规则时，记录规范化错误，不把分支标记为可用，也不自动
重新提交远程任务。

## 8. 属性工作流输出 V2

真实工作流结果由 `AttributeWorkflowOutputV2` 严格校验，核心字段包括：

- `category_id`、`category_name`、`scene`；
- `workflow_schema_fingerprint`；
- `cat_prop`；
- `sale_prop`；
- `sku_table`；
- `component_values`；
- `pricing_values`；
- `inventory_values`。

原始字段 `schema_hash="DYN-..."` 仅作为
`workflow_schema_fingerprint` 的兼容输入。它不是正式 Schema hash，不能用于发布绑定。

`trade_values`、`logistics_values` 和 `product_values` 作为审计视图保存，但最终动态字段以
`component_values` 为唯一真相来源。重复视图与 `component_values` 中的同一字段不一致时阻断。

普通属性和销售属性以 Schema 中的组件 `name`（例如 `p-1234`）匹配，不以展示标签作为唯一键。
属性文本必须根据最新 Schema 反查官方值；不存在的选项仅在 Schema 明确允许自定义时接受。

## 9. 三路结果屏障

标题、图片和属性是同一任务的三条必需分支。只有三条分支都完成且规范化成功后，任务才能进入
`RESULTS_READY`。

### 9.1 标题

- 全部候选写入 `title_candidates`。
- 第一条候选写入 `selected_title`。
- 空候选阻断，不降级使用商品名。

### 9.2 图片

图片结果包含主图、详情图和 SKU 图。主图至少一张。SKU 图必须携带以下至少一项：

- `sku_code`；
- `image_binding_key`。

推荐的规范化结构：

```json
{
  "sku_images": [
    {
      "sku_code": "ADXPC-001",
      "image_binding_key": "超萌Puppy 3159（1支装）",
      "image_url": "https://example.com/sku-1.jpg"
    }
  ]
}
```

优先以 `sku_code` 绑定；缺少 `sku_code` 时使用完全相等的 `image_binding_key`。禁止使用文件名
模糊匹配。禁止仅依赖数组顺序，除非输入清单已经锁定、数量完全一致且图片输出明确返回同一个
顺序索引；该兼容方式只能作为迁移过渡。

属性结果中的 `source_pic` 只用于审计和图片工作流输入关联，不覆盖 Coze 成品图。

## 10. 数据来源优先级

最终草稿按以下优先级解析：

1. 最新 1688 Schema：字段存在性、必填性、只读性、类型和官方选项。
2. 属性工作流：类目、商品属性、销售属性、SKU、库存、报价决策和逐 SKU 件重尺。
3. 标题工作流：标题候选。
4. 图片工作流：主图、详情图和 SKU 成品图。
5. 运营配置快照：数量报价、发货地址、运费模板和通用交易策略。
6. Schema 自带非空默认值：仅在没有更高优先级显式值时使用。

高优先级与低优先级发生冲突时，不静默覆盖。可通过确定规则转换的值执行转换；其他冲突返回
可定位错误。

## 11. 运营 Excel

### 11.1 文件和快照

配置路径：

```dotenv
AUTO_LISTING_OPERATIONS_WORKBOOK=config/operations.xlsx
```

工作簿包含三张固定表：`pricing_rules`、`logistics_profiles`、`common_defaults`。列名严格匹配，
未知列和缺失必需列均阻断。

匹配和校验成功后保存：

```text
operations/source_sha256.json
operations/effective_profile.v1.json
```

同一任务后续恢复只读取已锁定快照，不重新采用 Excel 的新内容。运营修改 Excel 只影响尚未
锁定配置的新任务。

### 11.2 `pricing_rules`

| 字段 | 规则 |
| --- | --- |
| `rule_id` | 非空稳定标识 |
| `enabled` | 布尔值 |
| `priority` | 整数，数值越小优先级越高 |
| `category_id` | 正整数 |
| `style_code` | 精确匹配文本 |
| `begin_amount` | 正整数 |
| `unit_price` | 大于零、最多四位小数 |
| `currency` | 固定 `CNY` |
| `rule_version` | 非空版本文本 |

同一个 `rule_id` 允许多行，用于表达多个数量区间。

### 11.3 `logistics_profiles`

| 字段 | 规则 |
| --- | --- |
| `profile_id` | 非空稳定标识 |
| `category_id` | 正整数 |
| `style_code` | 精确匹配文本 |
| `send_address_id` | 正整数 |
| `freight_type` | 1688 支持的明确类型 |
| `freight_template_id` | 正整数 |
| `freight_template_name` | 非空审计名称 |
| `enabled` | 布尔值 |

运营表不保存或覆盖 SKU 重量和尺寸。

### 11.4 `common_defaults`

| 字段 | 规则 |
| --- | --- |
| `profile_id` | 与物流配置关联 |
| `cbu_unit` | 计量单位 |
| `minimum_order` | 正整数 |
| `online_trade` | 明确选项文本或官方值 |
| `inventory_reduce` | 明确选项文本或官方值 |
| `supply_type` | 明确选项文本或官方值 |
| `upshelf_time` | 明确选项文本或官方值 |

### 11.5 匹配规则

匹配顺序固定：

1. 任务显式提供的 `operations_profile_id`。
2. 精确匹配 `category_id + style_code`。

当所有 SKU 的非空 `style_code` 完全一致时，系统可使用该共同值；存在多个不同
`style_code` 时必须由任务显式指定 profile。无匹配或同优先级多匹配均阻断。禁止商品名模糊匹配。

## 12. 报价处理

报价方式以属性结果中 `pricing_values.quotation_type.value` 为唯一决策来源。

### 12.1 按产品规格报价

当值为 `1`：

- 使用工作流生成的逐 SKU 销售价。
- 每个真实 SKU 必须有价格、库存和货号。
- 最终动态 Schema 允许时提交 `skuTable`。
- 不提交 `priceRange`。
- `reference_price` 和 `cost_price` 只用于审计或下限校验，不自动转换为销售价。

任何 SKU 缺少销售价时阻断。

### 12.2 按产品数量报价

当值为 `2`：

- 在内部草稿中保留 SKU 规格、库存、货号、图片绑定和件重尺。
- 从 `pricing_rules` 读取数量阶梯。
- 生成 1688 `priceRange`。
- 最终 Payload 不得包含 `formValues.skuTable`。
- 总库存只写入最终动态 Schema 明确要求的组件，例如 `totalSales`。
- 不要求属性结果提供 `sku_prices`。

每个阶梯映射为：

```json
{
  "pricerange_beginAmount": 100,
  "pricerange_price": "0.8200"
}
```

只提交可写字段，不提交只读的操作列和预览列。`sku_table` 在数量报价模式下只是内部业务明细，
可以继续供 SKU 图片、库存核对和逐 SKU 物流使用，但不能映射成正式 1688 `skuTable`。

若最终动态 Schema 启用 `totalSales`，其值优先采用属性工作流 `component_values.totalSales`，
并要求它等于 `inventory_values.sku_inventory` 中全部真实 SKU 库存之和；不一致时阻断。

价格规则必须满足：

- 起订数量为正整数并严格递增；
- 起订数量不重复；
- 第一档起订数量与最终 `beginAmount` 一致；
- 单价为正数；
- 数量增加时单价不得升高；
- 所有行属于同一 `rule_id` 和 `rule_version`。

匹配成功后，在有效运营快照中记录 `matched_rule_id`、`rule_version` 和完整 `ranges`。不允许
自动根据成本价、参考价或毛利率生成缺失区间。

## 13. 物流处理

属性结果 `sku_table` 中的 `weight`、`length`、`width`、`height` 已确认是最终打包后的发货
件重尺，是物流尺寸的唯一事实来源。

适配层将其规范化为：

- `weight_g`；
- `length_cm`；
- `width_cm`；
- `height_cm`。

每个 SKU 必须满足：

- 四个数值全部存在且大于零；
- `sku_code` 唯一；
- 销售属性组合唯一；
- `image_binding_key` 与对应销售属性完全一致；
- `volume` 由程序按长乘宽乘高重新计算，工作流输出的 `volume` 仅用于差异审计。

运营配置只补发货地址、运费类型和运费模板。程序通过实时运费模板接口验证
`freight_template_id` 仍然存在，并确认返回名称与审计名称一致；模板不存在或名称变化时阻断。

最终 `officialLogistics.skuInfo` 为每个 SKU 写入自己的重量和尺寸，不把一组全局尺寸复制到所有
SKU。若所有 SKU 件重尺相同，顶层重量和体积使用共同值；若不同且最新 Schema 要求顶层摘要，
采用每项最大值并记录 `summary_policy="max_per_dimension"`，同时仍保留逐 SKU 精确值。

## 14. 两阶段动态 Schema 处理

### 14.1 上传前预检

`assemble-draft` 执行上传前预检：

1. 使用属性结果的 `category_id + scene` 调用完整 `getSchema`。
2. 计算完整原始 Schema 的规范化 SHA-256。
3. 按 Schema 将普通属性文本和销售属性文本解析为官方值。
4. 合并标题、图片源地址、报价、库存、交易和物流字段。
5. 使用运费模板查询结果补全 Schema 未携带的模板选项。
6. 构造临时 `dataBody`。
7. 调用一次初步 `getSubSchema`，发现报价方式触发的 `priceRange` 或 `skuTable` 以及物流动态字段。
8. 将增量结果合并到当前 Schema；若 `reload=true`，重新调用完整 `getSchema`。
9. 根据初步 Schema 补全运营字段并执行非资产校验。

上传前预检的目的只是尽早发现价格、配置和非资产字段错误，避免无效任务上传图片。预检 Schema
和预检 hash 不能作为最终发布依据。

### 14.2 图片绑定后的最终收敛

任务进入 `ASSET_PREPARING` 后执行权威的最终收敛：

1. 把主图、详情图和 SKU 图上传到 1688 相册，并保存可恢复的正式图片引用。
2. 将草稿中的外部图片地址全部映射为正式 1688 URL。
3. 把正式主图 URL 写入 `primaryPicture`。
4. 把正式详情图 URL 写入 `description`。
5. 把正式 SKU 图 URL 绑定到销售属性的 `imgUrl`。
6. 根据报价模式构造候选最终 `dataBody`：
   - 规格报价提交 `skuTable`，不提交 `priceRange`；
   - 数量报价提交 `priceRange` 和最终 Schema 要求的总库存组件，不提交 `skuTable`。
7. 使用包含正式 1688 URL 的候选 `dataBody` 调用最终 `getSubSchema`。
8. 合并增量结果；若 `reload=true`，重新获取完整 Schema。
9. 按新的最终 Schema 重新映射同一批正式图片引用和全部业务字段。
10. 连续两轮完整 Schema hash 相同后停止，最多执行三轮。

三轮后仍不稳定时阻断。最终 Schema 中任何可见、可写且必填的组件为空时阻断。Schema 返回的
只读、不可见或与当前报价模式互斥的组件不提交。

最终 Payload 只能由图片绑定后的收敛结果生成。即使上传前预检已经稳定，也必须执行至少一次
包含正式 1688 URL 的最终 `getSubSchema`。

收敛结果保存：

```text
schema/base.raw.json
schema/base.normalized.json
schema/preflight.raw.json
schema/preflight.normalized.json
schema/final.raw.json
schema/final.normalized.json
schema/resolution_trace.json
```

`resolution_trace.json` 区分 `preflight` 和 `asset_bound_final` 阶段，只记录轮次、hash、
reload 标志、正式图片引用摘要和字段摘要，不保存密钥或图片二进制。

## 15. 状态和恢复

顶层状态继续使用：

```text
CREATED
→ CONTEXT_READY
→ WORKFLOWS_RUNNING
→ RESULTS_READY
→ DRAFT_READY
→ ASSET_PREPARING
→ READY_FOR_PUBLISH
→ PUBLISHING
→ PUBLISHED | PUBLISH_REJECTED | PUBLISH_UNKNOWN
```

含义调整如下：

- `CONTEXT_READY`：任务商品上下文已锁定。
- `WORKFLOWS_RUNNING`：标题、图片和属性远程分支至少一个已提交，尚未全部规范化完成。
- `RESULTS_READY`：三条必需分支全部完成并规范化成功。
- `DRAFT_READY`：运营配置匹配完成，上传前 Schema 预检和非资产校验通过。
- `ASSET_PREPARING`：上传图片、绑定正式 1688 URL，并执行权威的最终 `getSubSchema`。
- `READY_FOR_PUBLISH`：最终 Schema 已稳定，Payload 和 Manifest 校验通过。

每条远程分支分别保存输入、提交意图、远程 ID、状态、原始响应和规范化结果。重启后只依据这些
产物恢复，不重新提交已知远程任务。

运营配置缺失、Schema 不稳定、SKU 图片无法绑定或价格非法时，任务保留在 `RESULTS_READY`，
记录可定位错误。配置尚未成功锁定时，运营修正 Excel 后可再次执行 `assemble-draft`；配置一旦
锁定，变更需新建任务。

## 16. 发布绑定

最终 `PreparedPayloadManifest` 扩展为绑定：

- `job_id`；
- 草稿 revision；
- 最终收敛 Schema hash；
- 运营配置快照 SHA-256；
- Payload SHA-256；
- 生成时间。

Manifest 中的 Schema hash 必须来自包含正式 1688 URL 的最终 `getSubSchema` 收敛结果，不能
使用完整基础 Schema 或上传前预检 hash。标题和图片结果已经包含在草稿 revision 中，不再单独
绑定。发布前任一摘要不一致都回退到 `DRAFT_READY` 并重新生成 Payload。

正式发布继续要求 `PUBLISH-{task_id}` 确认词。远程写入前保存发布意图；明确拒绝和远程结果未知
继续分别进入 `PUBLISH_REJECTED` 和 `PUBLISH_UNKNOWN`。

## 17. 安全与保留

- 百炼和1688密钥只存在于进程配置和请求头。
- `biz_params`、任务产物和日志不得包含 Token。
- Excel 原文件不复制到任务目录，只保存经过校验的有效配置快照和源文件摘要。
- 远程原始响应按任务保留策略清理。
- 不自动调用百炼删除任务接口；需要远程清理时采用独立、显式的维护流程。
- `PUBLISHING` 和 `PUBLISH_UNKNOWN` 继续禁止自动清理。

## 18. 测试策略

### 18.1 契约测试

- 使用真实属性结果样例验证 V2 解析。
- 验证 `DYN-*` 只进入工作流指纹。
- 验证未知字段、缺少类目、非法 SKU、重复 SKU 和非正件重尺被拒绝。
- 验证 Responses 输出含说明文字或代码围栏时被拒绝。

### 18.2 异步恢复测试

- 提交前保存意图。
- 相同输入重复提交复用远程 ID。
- 只有意图没有 ID 时禁止重提。
- `queued`、`running`、`completed`、`failed`、`cancelled` 正确映射。
- 完成响应保存后进程重启仍可继续规范化。

### 18.3 合并测试

- 三条分支未全部完成时不能组装草稿。
- 标题第一候选成为选中标题。
- 主图为空时阻断。
- SKU 图按 `sku_code` 或完全相等的绑定键映射。
- 文件名冲突不影响绑定结果。

### 18.4 报价和运营配置测试

- 规格报价逐 SKU 价格完整。
- 数量报价生成递增阶梯和 `priceRange`。
- 数量报价最终 Payload 不包含 `skuTable`。
- 规格报价最终 Payload 不包含 `priceRange`。
- 数量报价的 `totalSales` 与真实 SKU 库存合计不一致时阻断。
- 价格上升、重复数量、缺少首档、匹配多条规则时阻断。
- Excel 修改不影响已锁定任务。
- 无 profile 或多 profile 匹配时阻断。

### 18.5 Schema 和物流测试

- `getSubSchema` 增量合并。
- `reload=true` 触发完整 Schema 重载。
- 上传前预检不会生成最终 Manifest。
- 图片上传和正式 URL 绑定后至少调用一次最终 `getSubSchema`。
- 最终 `getSubSchema` 请求不包含外部临时图片 URL。
- 最终收敛三轮不稳定时阻断。
- 运费模板 ID 实时验证。
- 不同 SKU 使用各自件重尺。
- 顶层摘要按共同值或 `max_per_dimension` 生成。

### 18.6 端到端验收

使用假百炼、假 Coze、假 1688 和临时 Excel 完成：

```text
创建任务
→ 三分支异步完成
→ 运营规则匹配
→ 上传前 getSubSchema 预检
→ DRAFT_READY
→ 图片上传并绑定正式 1688 URL
→ 最终 getSubSchema 收敛
→ 最终 Payload 校验
→ READY_FOR_PUBLISH
```

最终 Payload 必须同时满足：

- 标题非空；
- 至少一张主图；
- 所有 SKU 图片绑定无歧义；
- 报价方式和报价数据一致；
- 每个 SKU 库存、货号和件重尺完整；
- 运费模板有效；
- 所有最新 Schema 必填字段完整；
- Manifest 使用最终 Schema hash 和运营配置摘要。

## 19. 实施顺序

1. 通用化百炼 Responses 客户端，增加属性工作流配置、端口、提交和刷新接口。
2. 定义 V2 输入、输出、Responses 文本解析器和真实样例契约测试。
3. 实现三路结果屏障、标题图片合并和 SKU 图片确定性绑定。
4. 实现运营 Excel 解析、确定性匹配、快照和两种报价模式。
5. 实现逐 SKU 物流映射和运费模板实时验证。
6. 实现上传前 Schema 预检和图片绑定后的最终 `getSubSchema`，扩展最终 Manifest。
7. 更新 README、架构文档、环境变量示例和迁移说明。
8. 运行格式、静态检查、类型检查、全量测试和覆盖率门禁。

## 20. 已确认决策

- 属性工作流自行完成类目搜索和实时 Schema 处理。
- 属性工作流通过百炼官方 Responses API 异步调用。
- 标题和图片由各自工作流产生，在属性结果完成后合并。
- 数量报价由运营 Excel 提供，规格报价由属性工作流提供。
- 数量报价的正式 Payload 提交 `priceRange`，不得提交 `skuTable`；SKU 明细只保留在内部草稿。
- SKU 重量和长宽高是最终打包件重尺，运营配置不覆盖。
- 运营配置使用结构化 Excel，不使用自由格式文档。
- 完整 Schema 由后端重新获取；图片上传并绑定正式 1688 URL 后，必须再次执行最终
  `getSubSchema` 收敛。
- 最终发布绑定草稿 revision、收敛 Schema hash、运营配置 hash 和 Payload hash。
