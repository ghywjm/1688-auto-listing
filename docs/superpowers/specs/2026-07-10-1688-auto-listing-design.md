# 1688 商品自动上架项目设计规格

日期：2026-07-10  
状态：待用户最终审核  
项目根目录：`D:\自动上架\1688-auto-listing`

## 1. 目标与设计结论

本项目先实现一条可稳定运行、可恢复、有人审的 1688 商品准备链路。系统使用现有百炼标题工作流和正式 Coze 图片工作流生成内容，使用 1688 官方类目、Schema、相册接口生成合法的商品发布参数，最终停在 `READY_FOR_PUBLISH`，首版不调用 `alibaba.new.product.add`。

首版的人工审核载体是本地链接：

```text
http://127.0.0.1:8765/jobs/{job_id}
```

这个链接展示和编辑本地草稿，不是 1688 店铺草稿链接。只有未来调用 `new.product.add` 成功并获得 `itemId` 后，1688 账号下才真正创建商品。

## 2. 已锁定的业务决策

1. 类目不得固定为 `125748004`；该类目和现有 `parsed_schema.json`、`sub_schema.json` 只作为测试夹具。
2. 首版通过关键词调用 `alibaba.category.searchByKeyword`，由用户在本地审核页选择候选类目。
3. 选择类目后调用 `category.get`，根据 `categoryType` 计算 `scene`，再调用实时 `getSchema`。
4. 首版根据 Schema 动态生成属性和 SKU 表单，由用户填写；不等待新的属性或 SKU 大模型工作流。
5. 百炼自动选类目、AI 自动填写属性、AI 规划 SKU 属于后续版本，不进入首版开发范围。
6. 百炼标题使用官方异步调用方式，保存远程 Task ID；不使用同步调用的 600 秒作为任务失败时限。
7. Coze 正式工作流使用异步执行，保存 `execute_id`，支持轮询和恢复。
8. Coze 输出字段名保持 `image_urls` 和 `image_urls_id`，不重命名。
9. `image_urls_id` 是三个字符串计数，顺序固定为主图、详情图、SKU 图，例如 `["5","10","3"]`。
10. 首版生成本地草稿链接、上传 1688 相册并生成 `publish_payload.json`，但不调用 `new.product.add`。
11. 所有人工暂停都是持久化状态，不是让 Python 进程阻塞等待。
12. 所有凭证从环境变量读取，不写入任务目录、Payload 或日志。
13. 所有新代码、测试和项目文档必须位于独立项目目录 `D:\自动上架\1688-auto-listing` 内，现有测试目录只作为参考源读取。
14. 所有代码文件顶部必须使用中文说明文件用途；每个函数、方法和异步函数必须使用中文文档注释说明作用；复杂业务逻辑必须包含中文行内注释。

## 3. 首版范围

### 3.1 首版包含

- 从 `product.yaml` 创建商品任务；
- 关键词搜索类目和人工选择类目；
- 获取并解析实时 `getSchema/getSubSchema`；
- 动态属性、销售属性、SKU、价格、库存和物流表单；
- 百炼标题异步提交、查询、恢复和结果标准化；
- 正式 Coze 图片异步提交、查询、恢复和结果标准化；
- 主图、详情图、SKU 图分组和人工映射；
- 本地草稿审核链接；
- 图片下载、校验和 1688 相册上传；
- 最终 Payload 组装和六层校验；
- 任务中断恢复、有限重试、幂等保护和审计文件；
- 状态停在 `READY_FOR_PUBLISH`。

### 3.2 首版不包含

- 调用 `alibaba.new.product.add`；
- 自动发布或定时发布；
- 百炼自动选择类目；
- AI 自动填写类目属性；
- AI 自动生成真实售价、库存、重量、货号或物流信息；
- 多用户、权限、云端部署、移动端和正式运营后台；
- ERP、库存系统和订单系统集成。

### 3.3 后续版本

- 百炼类目决策工作流：对候选类目排序并高置信度自动选择；
- 百炼属性填写工作流：只能从实时 Schema 的合法选项中选择；
- 百炼 SKU 规划工作流：组织销售属性组合和图片映射，不虚构商业事实；
- 正式发布安全闸门和 `new.product.add`；
- 根据 `itemId`、`offerStatus` 生成并展示 1688 商品结果页；
- 批量任务、账号隔离和运营数据管理。

## 4. 1688 发布语义

`alibaba.new.product.add` 的官方名称是“新版商品发布”。请求由 `access_token` 决定授权卖家账号，成功后返回的 `itemId` 表示该账号下已经创建商品记录，不表示保存到了草稿箱。

未来发布结果必须同时检查：

```text
HTTP 状态
result.success
result.bizCode
result.bizMsg
result.bizData.dataJson.itemId
result.bizData.dataJson.offerStatus
```

`offerStatus=PUBLISHED` 才能判定已经公开发布。若请求超时且无法确认服务器是否接收，进入 `PUBLISH_RESULT_UNKNOWN`，禁止自动重发，避免创建重复商品。

## 5. 技术架构

首版使用 Python 单体应用，但按职责拆分模块。采用 FastAPI + Jinja2 提供本地审核页，Pydantic 定义数据契约，HTTP 客户端统一使用 `httpx`，任务文件使用 JSON/YAML 原子写入。所有安装、测试和运行命令均从 `D:\自动上架\1688-auto-listing` 项目根目录执行。

不引入 React、Celery、Redis 和数据库。单机单用户测试阶段使用每任务独立目录和进程内 job lock。后续扩展为多用户系统时，`JobStore` 可以替换为数据库实现，不改变业务服务接口。

```mermaid
flowchart TD
    A[product.yaml] --> B[Job Orchestrator]
    B --> C[Category Service]
    C --> D[1688 Client]
    C --> E[人工类目选择]
    E --> F[Schema Service]
    F --> G[动态属性和 SKU 表单]
    E --> H[Bailian Adapter]
    E --> I[Coze Adapter]
    G --> J[Draft Assembler]
    H --> J
    I --> K[Image Group Parser]
    K --> J
    J --> L[本地审核链接]
    L --> M[Asset Uploader]
    M --> N[Payload Builder]
    N --> O[Validator]
    O --> P[READY_FOR_PUBLISH]
```

## 6. 项目目录

```text
D:\自动上架\
  1688-auto-listing\                 # 新项目根目录
    pyproject.toml
    README.md
    .env.example
    src\
      auto_listing\
        __init__.py
        app.py
        config.py
        domain\
          models.py
          states.py
          errors.py
        orchestration\
          job_runner.py
          state_machine.py
        adapters\
          bailian_client.py
          coze_client.py
          alibaba1688_client.py
        services\
          category_service.py
          schema_service.py
          attribute_service.py
          sku_service.py
          image_service.py
          draft_service.py
          payload_service.py
          validation_service.py
        storage\
          job_store.py
          upload_cache.py
        web\
          server.py
          routes.py
          templates\
          static\
    tests\
      unit\
      contract\
      integration\
      fixtures\
    output\
    docs\
      superpowers\
        specs\
        plans\
```

现有 `D:\自动上架\标题测试`、`D:\自动上架\图片测试`、`D:\自动上架\新品发布` 保留为实验和接口证据目录。新主项目通过 adapter 重新封装已验证逻辑，不把旧测试脚本复制进新项目，也不直接互相导入。

## 6.1 中文代码注释规范

该规范适用于新项目中的 Python、JavaScript、CSS、HTML/Jinja、YAML 示例和测试代码；JSON 因格式不支持注释而豁免。

1. 每个 Python 文件第一条有效语句必须是中文模块文档字符串，说明该文件的职责和边界。
2. 每个函数、实例方法、类方法、静态方法和异步函数必须有中文文档字符串，至少说明函数作用；存在参数、返回值或业务异常时同时说明这些内容。
3. 每个类必须有中文文档字符串，说明类的职责。
4. 状态迁移、Schema 合并、签名、幂等、重试和 Payload 映射等复杂逻辑必须使用中文行内注释说明“为什么这样处理”。
5. 测试函数也必须有中文文档字符串，说明被验证的行为。
6. JavaScript 函数必须使用中文 JSDoc 或紧邻函数的中文注释；CSS、HTML/Jinja 文件顶部必须有中文用途说明；YAML 示例顶部必须有中文用途注释。
7. 注释必须与代码行为一致，禁止仅使用“初始化”“处理数据”等无信息量文字满足检查。
8. 使用 AST 质量测试扫描全部 `.py` 文件，缺少模块、类或函数中文文档字符串时测试失败；对前端和 YAML 文件执行顶部中文说明检查。

## 7. 用户运行方式

正常使用只需要一个入口：

```text
python -m auto_listing.app run --input product.yaml --open
```

执行命令前必须进入项目根目录：

```text
cd D:\自动上架\1688-auto-listing
```

该命令负责：

1. 校验输入；
2. 创建 `job_id` 和任务目录；
3. 启动或复用本地服务；
4. 自动打开任务链接；
5. 搜索类目候选；
6. 等待用户在页面选择类目；
7. 自动继续 Schema、百炼、Coze 和草稿流程。

异常退出后：

```text
python -m auto_listing.app resume --job {job_id} --open
```

辅助命令：

```text
python -m auto_listing.app serve
python -m auto_listing.app validate --job {job_id}
python -m auto_listing.app status --job {job_id}
```

`resume` 读取已保存的百炼 Task ID 和 Coze execute_id，不重复提交远程工作流。

## 8. 任务状态模型

顶层状态：

```text
CREATED
WAITING_CATEGORY_SELECTION
WORKFLOWS_RUNNING
WAITING_ATTRIBUTES
DRAFT_REVIEW
ASSET_PREPARING
READY_FOR_PUBLISH
FAILED
```

任务同时维护分支状态：

```json
{
  "category": "WAITING_USER",
  "schema": "NOT_STARTED",
  "title": "NOT_STARTED",
  "images": "NOT_STARTED",
  "attributes": "NOT_STARTED",
  "assets": "NOT_STARTED",
  "payload": "NOT_STARTED"
}
```

顶层状态用于页面和命令行显示；分支状态用于并行执行和恢复。状态迁移必须由 `state_machine.py` 校验，禁止任意模块直接改状态字符串。

## 9. `product.yaml` 输入契约

```yaml
product:
  name: 空气炸锅纸
  category_keyword: 空气炸锅纸
  product_info: 一次性圆形加厚防油硅油纸，可用于空气炸锅和烘焙
  current_title: ""
  brand_name: ""
  platform: "1688"
  cargo_number: "AF-PAPER-001"

title_workflow:
  image_url:
    - inputs/title/01.jpg
  task_type: generate
  max_results: 10
  top_k: 20
  candidate_count: 10

coze_workflow:
  main_image:
    - inputs/main/01.jpg
  detail_image:
    - inputs/detail/01.jpg
  parameters: '{"material":"硅油纸","shape":"圆形"}'
  comimage:
    - inputs/composite/01.jpg
  sku_info:
    - inputs/sku/white.jpg
    - inputs/sku/brown.jpg
  filename: AF-PAPER-001
  moban: inputs/template/main.png

publish_preferences:
  supply_type: 现货
  unit: 包
  freight_template_id: null
  send_address_id: null
  inv_reduce: 下单时扣减
```

`product.yaml` 只保存运行前已知事实。类目属性和 SKU 字段在选择类目并取得实时 Schema 后生成，不能在固定模板中预定义全部字段。

## 10. 类目与 Schema 流程

### 10.1 类目选择

1. 使用 `product.category_keyword` 调用 `category.searchByKeyword`；
2. 过滤明显不可用和非叶子候选；
3. 保存完整候选响应和标准化候选列表；
4. 审核页展示类目路径、ID、类型和叶子标记；
5. 用户选择后调用 `category.get` 再次确认；
6. 按规则映射场景：`1 -> cbu`、`2 -> industry`、`3 -> popular`；
7. 获取实时 `getSchema`。

首版不使用模型自动选择。接口边界预留 `CategorySelector`，后续可以把人工实现替换为百炼决策实现。

### 10.2 Schema 解析

`SchemaService` 读取：

- `global.systemParam`；
- `data` 中的组件；
- `hierarchy.root/structure`；
- `required/visible/readonly`；
- 选项的 `value/text`；
- 长度、数量、精度和范围；
- 销售属性、SKU 表和条件联动信息。

只把当前 hierarchy 中实际激活、可填写的组件加入表单和 Payload。未知组件类型不能静默忽略：页面标记为“不支持的 Schema 组件”，任务不能进入 `READY_FOR_PUBLISH`。

### 10.3 `getSubSchema`

以下字段变化时触发增量查询：

- 普通属性中带联动规则的字段；
- 销售属性；
- 报价方式；
- 在线交易方式；
- 买家保障和配送相关选项。

合并规则：

1. 保存原始增量响应；
2. 按组件 ID 合并新增或更新组件；
3. 根据最新 hierarchy 重新计算激活字段；
4. 保留仍符合新 Schema 的用户值；
5. 将失效值移入 `invalidated_values`，不直接丢失；
6. 重新校验 SKU 和条件必填项；
7. 保存 Schema hash 和 revision。

## 11. 属性和 SKU 首版设计

普通属性根据 Schema 动态渲染为文本、数字、单选、多选和下拉字段。保存时同时保留 `value` 和 `text`，不根据中文文本临时猜 ID。

自定义销售属性使用任务内稳定的负数 ID：

```text
-1, -2, -3 ...
```

负数 ID 一旦分配不得因页面刷新改变。

SKU 由已选销售属性的笛卡尔积生成。用户必须提供或确认：

- 货号；
- 库存；
- 价格或区间报价；
- 上架状态；
- SKU 图片映射。

模型和程序不得虚构售价、库存、重量、发货地址和运费模板。

## 12. 百炼标题适配器

正式输入契约：

- `image_url`: `Array<File>`；
- `product_info`: `String`；
- `current_title`: `String`；
- `task_type`: `String`；
- `max_results`: `Number`；
- `top_k`: `Number`；
- `candidate_count`: `Number`；
- `brand_name`: `String`。

调用流程：

1. 提交官方异步任务；
2. 在首次成功响应后立即原子保存 Task ID；
3. 每 10 秒查询一次；
4. 进程关闭只停止本地观察，不取消远程任务；
5. 恢复时先查询原 Task ID；
6. `completed` 后保存原始结果并标准化；
7. `failed/cancelled` 进入明确失败状态，不自动重新提交昂贵任务。

本地 HTTP 提交超时建议 30 秒。异步任务不设置“运行 600 秒即失败”的本地限制。

标准化结果：

```json
{
  "selected_title": "加厚圆形空气炸锅纸一次性防油烘焙纸",
  "candidates": [
    {"title": "候选标题一"},
    {"title": "候选标题二"}
  ]
}
```

原始输出永远保留，标准化失败时可以追查工作流实际响应。

## 13. Coze 图片适配器

正式输入契约：

- `category`: `String`，使用用户选定的完整类目路径或正式工作流约定文本；
- `main_image`: `Array<Image>`；
- `detail_image`: `Array<Image>`；
- `parameters`: `String`；
- `comimage`: `Array<Image>`；
- `sku_info`: `Array<Image>`；
- `platform`: `String`；
- `Product_Name`: `String`；
- `filename`: `String`；
- `moban`: `Image`。

输出字段保持：

```json
{
  "image_urls": ["url1", "url2", "url3"],
  "image_urls_id": ["1", "1", "1"]
}
```

解析规则：

1. `image_urls_id` 必须是长度为 3 的字符串数组；
2. 每个元素必须能转换为非负整数；
3. 三个数的和必须等于 `image_urls` 长度；
4. 分组顺序固定为主图、详情图、SKU 图；
5. 主图数量不得超过实时 Schema 的 `maxItems`；
6. 每个 URL 必须下载成功并通过图片格式、尺寸和空文件校验；
7. SKU 图在审核页映射到具体销售属性值。

正式 Coze 工作流尚未进行真实高 Token 测试。第一个契约测试只运行一个商品，必须保存完整原始响应，不使用廉价测试工作流结果替代正式契约证据。

## 14. 并行执行策略

用户选定类目并通过 `category.get` 后，同时启动：

- 百炼标题异步提交；
- Coze 图片异步提交；
- 1688 `getSchema`。

Schema 返回后即可填写属性，不需要等待标题和图片完成。三个分支通过 `asyncio` 并行观察，远程 Task ID 写入磁盘后才能进入轮询。

类目选择必须发生在正式 Coze 提交之前，避免因错误类目浪费图片工作流 Token。

## 15. 本地审核页面

页面路由：

```text
GET  /jobs/{job_id}
GET  /api/jobs/{job_id}
POST /api/jobs/{job_id}/category
PUT  /api/jobs/{job_id}/attributes
PUT  /api/jobs/{job_id}/title
PUT  /api/jobs/{job_id}/image-groups
POST /api/jobs/{job_id}/approve-content
POST /api/jobs/{job_id}/prepare-payload
GET  /api/jobs/{job_id}/validation
```

页面使用服务端 Jinja 模板和少量原生 JavaScript，不开发独立前端工程。页面包含：

- 分支进度和远程任务状态；
- 类目候选与选择；
- 标题候选、编辑和字数校验；
- 动态属性和 SKU 表；
- 主图排序、详情图预览、SKU 图映射；
- 物流、交易和服务字段；
- 校验错误定位；
- 保存、退回修改、确认内容、准备 Payload 操作。

首版仅监听 `127.0.0.1`。所有写接口检查 job revision，防止两个页面覆盖彼此的修改。

## 16. 草稿、图片上传和 Payload

`draft.json` 是平台无关的内部商品模型，用于页面展示、恢复和重新生成 Payload。它不是直接提交给 1688 的参数。

内容确认前使用 Coze URL 预览。用户点击“准备 Payload”后：

1. 下载并再次校验图片；
2. 计算 SHA-256；
3. 查询上传缓存；
4. 上传尚未存在的图片到 1688 相册；
5. 每成功一张立即保存相册返回信息；
6. 生成 1688 图片 URL 映射；
7. 组装 `publish_payload.json`；
8. 完成最终校验；
9. 进入 `READY_FOR_PUBLISH`。

字段映射：

```text
主图 -> primaryPicture.imageList
详情图 -> description.detailList[].content
SKU图 -> saleProp.*[].imgUrl
```

`publish_payload.json` 仅包含 `catId`、`scene`、`dataBody` 等业务数据，不包含 Token、Secret、签名和请求 URL。

## 17. 任务文件

```text
output/{job_id}/
  job.json
  product.yaml
  category_candidates.raw.json
  category_candidates.json
  selected_category.json
  schema.raw.json
  schema.normalized.json
  schema_revision.json
  sub_schema/
  attributes.yaml
  title/submission.json
  title/raw_result.json
  title/normalized.json
  coze/submission.json
  coze/raw_result.json
  coze/normalized.json
  image_groups.json
  draft.json
  validation.json
  image_uploads.json
  publish_payload.json
```

所有关键写入使用“临时文件 + flush + 原子替换”。`job.json` 包含 schema revision、各分支远程 ID、重试次数和最后错误。

## 18. 幂等和恢复

### 18.1 百炼与 Coze

- 已存在远程 Task ID/execute_id 时只能查询，不能重新提交；
- 只有明确收到“未创建任务”的响应才能安全重提；
- 远程失败需要用户点击“重新生成”才创建新任务；
- 新任务保存 parent task ID，保留历史结果。

### 18.2 图片上传

- 以文件 SHA-256、文件大小和目标账号形成缓存键；
- 已成功上传的图片直接复用；
- 部分成功后只补传缺失项；
- 相同图片不得因任务恢复重复上传。

### 18.3 Schema

- 保存获取时间、类目、scene 和 hash；
- 准备 Payload 前重新获取一次实时 Schema；
- Schema 未变化时继续；
- Schema 变化时重新校验并让用户确认受影响字段。

## 19. 错误分类

```text
INPUT_VALIDATION_ERROR
AUTH_ERROR
NETWORK_TRANSIENT
REMOTE_TASK_FAILED
REMOTE_TASK_CANCELLED
OUTPUT_CONTRACT_ERROR
CATEGORY_INVALID
SCHEMA_UNSUPPORTED
SCHEMA_CHANGED
ATTRIBUTE_INVALID
SKU_INVALID
IMAGE_VALIDATION_ERROR
UPLOAD_PARTIAL
PAYLOAD_INVALID
PUBLISH_RESULT_UNKNOWN（后续版本）
```

网络读取类请求可以进行最多 3 次指数退避重试。创建远程任务和未来发布商品等写请求不得在结果不确定时盲目重试。

页面必须展示可行动的信息，例如缺少哪个属性、哪一张图片失败、哪个远程任务 ID 失败，而不是只显示“运行失败”。

## 20. 六层校验

1. 输入层：文件存在、类型、大小、必填字符串和数字范围；
2. 工作流契约层：百炼、Coze 输入输出字段和类型；
3. Schema 层：字段存在、必填、可见、选项、长度、精度、数量；
4. 交叉字段层：销售属性、SKU 组合、价格、库存、条件必填；
5. 资产层：图片可下载、格式正确、数量合法、1688 相册 URL 完整；
6. Payload 层：只提交激活组件，`catId/scene/global.systemParam` 一致。

存在任何 error 时不能进入 `READY_FOR_PUBLISH`。warning 可以进入，但审核页必须显示且由用户确认。

## 21. 安全设计

环境变量：

```text
BAILIAN_API_KEY
BAILIAN_APP_ID
COZE_ACCESS_TOKEN
COZE_WORKFLOW_ID
ALIBABA_APP_KEY
ALIBABA_APP_SECRET
ALIBABA_ACCESS_TOKEN
```

要求：

- 日志对 Token、Secret、签名和 Authorization 头脱敏；
- 异常对象不能直接序列化整个请求头；
- `product.yaml` 和任务目录禁止保存凭证；
- 相册缓存键包含账号指纹，禁止跨账号复用；
- 首版代码中不存在可到达的 `new.product.add` 调用路径；
- 本地服务只监听 loopback 地址。

## 22. 现有代码优化方案

### 22.1 标题测试

- 将配置、上传输入、异步提交、状态查询、输出解析拆开；
- 补齐正式 `task_type`；
- 将 `image_url` 按 `Array<File>` 处理；
- 保留同步/流式脚本作为实验，不作为主链路；
- 原始自然语言输出和标准化标题分开保存。

### 22.2 图片测试

- 复用已经验证的 submit/probe/resume、execute_id 持久化、轮询和下载校验；
- 把当前硬编码输入约束改为正式工作流契约配置；
- 增加 `image_urls_id` 三段计数解析；
- 不把廉价测试工作流日志当成正式 Coze 输出证据。

### 22.3 1688 接口

- 把 HMAC-SHA1、URL 构造、请求、业务结果解析统一到 `Alibaba1688Client`；
- 消除固定类目、scene、属性、SKU、运费和地址；
- 让 `getSchema/getSubSchema` 成为运行时唯一规则来源；
- `parsed_schema.json/sub_schema.json` 只用于 fixture；
- 复用并完善现有未统一使用的通用调用函数；
- 首版隔离 `new.product.add`，避免测试误发布。

### 22.4 测试工程

- 避免多个目录使用相同测试模块名导致 pytest import mismatch；
- 测试文件使用唯一名称，或统一配置 `--import-mode=importlib`；
- live 测试使用显式标记，默认测试不得产生 Token 费用或写入 1688。

## 23. 测试策略

### 23.1 单元测试

- 状态迁移；
- JSON/YAML 原子写入；
- 类目 scene 映射；
- Schema 组件解析和 hierarchy 激活；
- getSubSchema 合并和失效值处理；
- 销售属性笛卡尔积；
- `image_urls_id` 分组和边界条件；
- 标题标准化；
- Payload 映射和六层校验；
- 上传缓存和幂等。
- 中文模块、类、函数文档字符串和前端顶部注释质量检查。

### 23.2 契约测试

- 使用现有 `parsed_schema.json`；
- 使用现有 `sub_schema.json`；
- 使用保存的 1688 官方接口响应；
- 使用模拟百炼异步状态序列；
- 使用模拟 Coze 异步状态和正式输出结构。

### 23.3 集成测试

- Fake Bailian + Fake Coze + Fake 1688 完整任务；
- 进程中断后恢复；
- Coze 部分图片下载失败；
- 图片部分上传成功后恢复；
- Schema 在准备 Payload 前发生变化；
- 人工更换类目后旧属性和旧结果失效。

### 23.4 付费和写操作测试

- 正式 Coze 契约测试必须手动标记并显式确认；
- 百炼 live 测试不进入默认测试集；
- 相册上传使用专用测试目录；
- `new.product.add` 不进入首版代码和测试。

## 24. 开发阶段和验收标准

### 阶段 1：基础骨架

完成配置、领域模型、JobStore、状态机、本地服务和任务页面。验收标准：创建任务、重启恢复、原子保存和状态展示全部通过。

### 阶段 2：动态类目与 Schema

完成关键词搜索、人工类目选择、category.get、scene、getSchema、动态表单和 getSubSchema。验收标准：不使用固定类目，能够用 `125748004` fixture 和至少一个实时类目生成属性表单。

### 阶段 3：百炼标题

完成正式异步提交、Task ID 保存、恢复和标准化。验收标准：模拟测试全通过；一次显式 live 测试能在进程重启后继续查询。

### 阶段 4：Coze 图片

接入正式输入契约和三类图片输出。验收标准：正式契约测试能正确解析 `image_urls` 与三个字符串计数，异常结构明确失败。

### 阶段 5：商品草稿

组装标题、类目、属性、SKU 和图片，提供本地审核页。验收标准：用户可以修改并保存所有关键字段，刷新和重启后内容不丢失。

### 阶段 6：相册与 Payload

完成图片校验、相册上传、缓存、Payload Builder 和最终校验。验收标准：模拟端到端任务进入 `READY_FOR_PUBLISH`，无任何 `new.product.add` 调用。

## 25. 首版完成定义

以下条件全部满足才算首版完成：

1. 任意支持类目不依赖代码中的固定类目 ID；
2. 百炼和 Coze 都是可恢复的异步分支；
3. 用户通过一个本地任务链接完成类目、属性、SKU 和内容审核；
4. Coze 三类图片分组稳定、可校验、可调整；
5. 实时 Schema 决定必填项和 Payload 结构；
6. 图片上传可断点恢复且不会重复上传；
7. 生成通过校验的 `publish_payload.json`；
8. 任务状态为 `READY_FOR_PUBLISH`；
9. 首版不会创建任何真实 1688 商品；
10. 默认测试不消耗百炼/Coze Token，不执行 1688 写操作。
11. 所有代码均位于 `D:\自动上架\1688-auto-listing`，旧项目目录没有被修改。
12. 中文注释质量测试通过，每个代码文件和函数均符合本规格第 6.1 节。

## 26. 后续智能化接入边界

后续增加百炼智能化时，不修改 1688 Client、Schema Service、JobStore 和 Payload Builder，只新增以下策略实现：

```text
CategorySelector: Manual -> BailianCategorySelector
AttributeFiller: Manual -> BailianAttributeFiller
SkuPlanner: Manual -> BailianSkuPlanner
```

类目模型接收商品资料和标准化候选类目，不根据数字 ID 猜测；属性模型只能选择实时 Schema 中存在的值；SKU 模型只能整理已有商业事实。低置信度或规则校验失败时回退人工处理，最终仍在统一草稿页确认。
