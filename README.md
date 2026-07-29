# 1688 商品自动上架准备工具


python -m auto_listing.app serve


本项目在本地生成、审核并校验 1688 商品发布数据。当前已实现任务持久化、1688 动态类目与 Schema、百炼异步标题任务、Coze 异步图片任务；首版仍停在 `READY_FOR_PUBLISH` 之前，不调用 `new.product.add`。

## 项目位置

所有安装、测试和运行命令均从 `D:\自动上架\1688-auto-listing` 执行。

```powershell
cd D:\自动上架\1688-auto-listing
```

## 安装开发依赖

```powershell
python -m pip install -e ".[dev]"
```

## 运行测试

```powershell
pytest
```

测试会自动检查源码和测试文件是否具有中文模块、类和函数文档字符串。

## 单份 YAML 跑通联调链路

先复制不含凭证的任务输入模板：

```powershell
Copy-Item inputs/job.example.yaml inputs/TEST-001.yaml
```

编辑 `inputs/TEST-001.yaml`，填写类目关键词、商品信息和需要启用的 AI 分支。Token、App Secret 和 Access Token 仍只填写在 `.env`，不要写进任务 YAML。

Coze 默认通过一个目录批量读取图片。模板中的 `input_directory: ./TEST-001-images` 相对于当前 YAML 所在的 `inputs` 目录解析，因此图片应按下面结构放置：

```text
inputs/TEST-001-images/
  main/          # 至少 1 张，递归读取
  detail_image/  # 至少 1 张，递归读取
  comimage/      # 至少 1 张，递归读取
  sku/           # 可选，可为空或不存在
  moban/         # 必须恰好 1 张
```

支持 `.jpg`、`.jpeg`、`.png` 和 `.webp`，扩展名不区分大小写。每组会按相对路径稳定排序；零字节文件会在远程提交前被拒绝。`input_directory` 不能与 `main_image`、`detail_image`、`comimage`、`sku_info`、`moban` 手工字段同时填写。确实需要逐张指定时可以删除 `input_directory`，改回这五个手工字段。

百炼标题支持两种图片输入方式。推荐填写 `bailian.input_directory: ./TEST-001-images`：程序会读取该目录的 `main/` 主图，上传到 `.env` 中授权 1688 账号的 `ALIBABA_ALBUM_NAME` 相册，取得公开 HTTP(S) 图片 URL 后自动传给百炼。该操作只创建或复用相册图片，不会创建或发布商品；成功映射保存在 `output/<JOB-ID>/title_image_uploads.json`，相同文件重跑时按 SHA-256 复用，不重复上传。

目录模式需要完整的 1688 App Key、App Secret 和 Access Token。`bailian.input_directory` 不能与 `bailian.image_url` 同时填写。若你已经有可公开访问的商品图 URL，也可以删除 `input_directory`，继续手工填写 `image_url` 数组。

然后只执行一次：

```powershell
python -m auto_listing.app run --input inputs/TEST-001.yaml
```

命令会按顺序完成：

```text
创建或恢复任务
→ 搜索类目并在终端显示编号候选
→ 输入候选序号或 category_id
→ 获取实时 Schema 并生成 attributes.yaml
→ 等待人工填写属性文件并按 Enter
→ 百炼分支先将 main 主图上传或复用到 1688 相册，再提交异步标题任务
→ 提交一次已启用的 Coze 图片工作流
→ 使用同一远程 ID 自动查询状态
→ 初始化 draft.json
→ 启动本地审核服务
```

默认每 3 秒查询一次远程状态，最长等待 600 秒。可以临时覆盖：

```powershell
python -m auto_listing.app run `
  --input inputs/TEST-001.yaml `
  --poll-interval 2 `
  --timeout 300
```

自动查询不会重复提交百炼或 Coze。命令中断或本地等待超时后，再次执行同一命令会读取 `job.json` 中保存的远程 ID 并继续查询。百炼目录主图已成功上传时会从 `title_image_uploads.json` 复用 URL；已经存在 Coze 远程 ID、提交响应、提交意图或完成结果时，恢复流程不会重新扫描可能已经移动的原始图片目录。

当百炼或 Coze 返回明确的 `FAILED`、`CANCELLED` 状态时，程序会自动清理该失败分支的远程 ID、提交记录和运行产物；修复对应工作流后再次执行同一命令即可提交新任务。网络中断、Ctrl+C、提交响应丢失等远程状态不确定的情况不会自动清理，避免重复消耗外部工作流额度。

程序会在远程提交前写入 `title/submission_intent.json` 或 `images/submission_intent.json`。如果网络在提交瞬间中断，导致无法确认平台是否已经接受请求，下一次运行会拒绝自动重提，避免重复消耗 Token。此时应先到对应平台确认任务状态，再根据保存的提交产物人工处理，不要直接删除任务目录。

类目确定后，程序会提示真实属性文件路径，例如：

```text
D:\自动上架\1688-auto-listing\output\TEST-001\attributes.yaml
```

填写完成后回到终端按 Enter。不要修改其中的 `schema_hash`、`category_id` 和 `scene`。程序生成 `draft.json` 后，后续修改请使用审核页；再次编辑 `attributes.yaml` 不会自动覆盖已经存在的草稿。

`.pytest-tmp` 下的 `job.json`、`draft.json` 和其他文件都是自动测试临时数据，不能作为真实任务输入。真实任务始终保存在 `output/<JOB-ID>/`。

## 运行日志与 Coze 图片资产

每次执行 YAML 任务都会在终端输出带阶段编号的进度，并追加保存到 `output/{job_id}/run.log`。日志会显示当前分支、远程任务 ID 缩写、轮询次数、累计等待时间和失败操作，不会写入 API Key 或访问令牌。

Coze 完成后，程序会立即下载图片到 `output/{job_id}/images/original/`，并生成 `images/local_groups.json`。审核页面优先预览这些本地图片，不依赖可能过期的 Coze 临时 URL。若下载出现 HTTP 404、不是图片或超过 2MB，任务会在“图片资产”阶段停止并写入明确日志；此时应重新生成 Coze 图片，不能继续使用失效 URL。

## 基础命令

创建基础任务：

```powershell
python -m auto_listing.app create --job JOB-001
```

查询任务状态：

```powershell
python -m auto_listing.app status --job JOB-001
```

启动仅监听本机回环地址的任务查询服务：

```powershell
python -m auto_listing.app serve
```

服务启动后可以访问：

```text
http://127.0.0.1:4060/health
http://127.0.0.1:4060/api/jobs/JOB-001
```

启动服务前必须在 `.env` 设置 `AUTO_LISTING_API_KEY`。API 请求使用
`Authorization: Bearer <key>` 或 `X-API-Key: <key>`；审核页面可使用浏览器 HTTP Basic，用户名固定为 `api`、密码为该 Key。服务已关闭 `/docs` 和 `/openapi.json`。通过 cpolar 暴露服务时无需额外配置 Host 白名单，但必须妥善保管 API Key。

新流水线使用 `/api/v2/tasks` 结构化接口和 SQLite 状态仓储；任务、状态事件及目录产物的
默认保留期限与安全清理方式见 [任务与中间产物保留策略](docs/retention-policy.md)。
属性工作流的 v1 请求/响应边界、重试语义和接入配置见
[属性工作流 v1 接入](docs/attribute-workflow-v1.md)。

百炼按关键词直接获取 1688 叶子类目时使用无状态接口，不需要提前创建本地任务：

```http
POST /workflow/1688/category/search
Authorization: Bearer <AUTO_LISTING_API_KEY>
Content-Type: application/json

{"keyword":"空气炸锅纸"}
```

## 当前安全边界

默认测试通过假客户端和 MockTransport 运行，不会调用百炼、Coze 或 1688，也不会执行 `new.product.add`。当前已经实现 1688 只读类目、`getSchema` 和 `getSubSchema` 客户端；只有在本地环境变量中完整配置以下三项后，`serve` 才启用真实类目工作流：

```dotenv
ALIBABA_APP_KEY=
ALIBABA_APP_SECRET=
ALIBABA_ACCESS_TOKEN=
```

只配置其中一部分时服务会拒绝启动并提示缺失凭证，避免使用错误账号或产生难以判断的鉴权失败。

## 第二阶段类目接口

先创建任务：

```powershell
python -m auto_listing.app create --job JOB-001
```

启动服务后搜索类目：

```text
POST http://127.0.0.1:4060/api/jobs/JOB-001/category/search
Content-Type: application/json

{"keyword":"空气炸锅纸"}
```

人工从响应候选中选择类目：

```text
POST http://127.0.0.1:4060/api/jobs/JOB-001/category/select
Content-Type: application/json

{"category_id":125748004}
```

选择成功后任务目录会保存：

```text
category_candidates.json
selected_category.json
schema.raw.json
schema.normalized.json
attributes.yaml
```

其中 `attributes.yaml` 只生成空白人工填写结构，不会让模型或程序编造属性、售价、库存和 SKU。

## 第三阶段 AI 异步工作流

两个平台可以独立启用。百炼标题分支需要：

```dotenv
BAILIAN_API_KEY=
BAILIAN_APP_ID=
AUTO_LISTING_BAILIAN_PROMPT=根据我输入参数生成标题
```

Coze 图片分支需要：

```dotenv
COZE_ACCESS_TOKEN=
COZE_WORKFLOW_ID=
AUTO_LISTING_COZE_BASE_URL=https://api.coze.cn
AUTO_LISTING_COZE_BOT_ID=
AUTO_LISTING_COZE_APP_ID=
```

一个平台只配置部分必需项时服务会拒绝启动；另一个平台没有配置不会影响已完整配置的平台。

### 提交百炼标题任务

```text
POST http://127.0.0.1:4060/api/jobs/JOB-001/workflows/title/submit
Content-Type: application/json

{
  "image_url": ["https://example.com/main.jpg"],
  "product_info": "不锈钢保温杯",
  "current_title": "",
  "task_type": "generate",
  "max_results": 10,
  "top_k": 8,
  "candidate_count": 8,
  "brand_name": ""
}
```

服务会使用百炼官方 Responses API 的 `background=true` 提交并立即保存 `bailian_task_id`，不会在一次 HTTP 请求里等待 600 秒。之后按需查询一次：

```text
POST http://127.0.0.1:4060/api/jobs/JOB-001/workflows/title/refresh
```

### 提交 Coze 图片任务

HTTP 接口仍接受服务所在电脑可读取的手工本地路径。四个数组字段会逐文件上传，`moban` 是单个模板图片：

```text
POST http://127.0.0.1:4060/api/jobs/JOB-001/workflows/images/submit
Content-Type: application/json

{
  "category": "保温杯",
  "main_image": ["D:/商品输入/main-1.jpg"],
  "detail_image": ["D:/商品输入/detail-1.jpg"],
  "parameters": "容量500ml，银色",
  "comimage": ["D:/商品输入/product-1.jpg"],
  "sku_info": ["D:/商品输入/sku-1.jpg"],
  "platform": "1688",
  "Product_Name": "不锈钢保温杯",
  "filename": "cup-001",
  "moban": "D:/商品输入/template.jpg"
}
```

上传完成后，四个 `Array<Image>` 字段会以原生 `[{'file_id': '...'}]` 数组提交给 Coze，`moban` 会以原生 `{'file_id': '...'}` 对象提交，不会再编码成 JSON 字符串。

之后按需查询一次：

```text
POST http://127.0.0.1:4060/api/jobs/JOB-001/workflows/images/refresh
```

这不是把整个程序分三次重新运行。`submit` 和后续一个或多个 `refresh` 都属于同一个 `JOB-001`，远程 ID 已写入 `output/JOB-001/job.json`；关闭后端再启动也会沿用同一 ID，不会重复提交。

Coze 正式结束字段保持为 `image_urls` 和 `image_urls_id`，兼容两种 `image_urls_id` 格式：

1. **三元素字符串计数**（旧格式），固定表示详情图、主图、SKU 图数量，例如 `["10", "5", "3"]`。系统按计数从连续的 `image_urls` 中切分。
2. **逐图类别标签**（新格式），与 `image_urls` 一一对应，每项以 `详情图`/`主图`/`SKU图` 为前缀（例如 `"详情图6"`），系统按前缀把对应图片归入相应分组。

两种格式的判定依据是数组元素是否带有已知中文前缀：出现任一已知前缀即按逐图标签解析，否则按三元素计数解析。无论哪种格式，主图至少需要 1 张，标签无法识别、计数与 `image_urls` 数量或长度不一致、元素类型不是字符串时都会停止处理，不猜测图片角色。

### AI 任务产物

成功运行后，任务目录按分支保留输入、提交响应、最近一次原始查询和标准结果：

```text
output/JOB-001/
  job.json
  title/
    input.json
    submission.json
    raw_response.json
    status.json
    normalized.json
  images/
    input.json
    uploaded_parameters.json
    submission.json
    raw_response.json
    status.json
    groups.json
```

这些 JSON 是本地审核和断点恢复证据，不是 1688 商品草稿链接。只有后续明确执行商品发布接口并获得 `itemId`，才可能形成店铺商品链接；当前版本不会执行该动作。

## 第五阶段本地商品草稿审核

当类目和 Schema 已选择完成后，可以打开本地审核页。页面会在首次访问时生成 `output/JOB-001/draft.json`；之后再次打开会读取已有草稿，不覆盖人工修改。

```text
http://127.0.0.1:4060/jobs/JOB-001
```

`draft.json` 是内部商品草稿文件，不是 1688 店铺草稿链接，也不会出现在 1688 后台。它的作用是把类目、Schema、标题候选、Coze 图片分组和人工填写内容合成一份可恢复、可校验的本地草稿。

建议保存顺序：

```text
1. 选择或修改标题
2. 填写普通属性
3. 勾选销售属性并保存，让系统生成 SKU 行
4. 填写 SKU 价格、库存、编码和 SKU 图 URL
5. 调整主图、详情图、SKU 图 URL 顺序
6. 填写交易和物流 JSON 占位字段
7. 点击“确认内容”
```

每次保存都会携带当前 `revision`。如果同时打开两个页面，旧页面提交会返回 409；刷新页面后重新填写即可。后端重启不会丢失已经保存的草稿，因为所有内容都写在 `output/JOB-001/draft.json`。

“确认内容”只会锁定内部草稿。确认后可点击“准备发布参数”：系统会下载校验 Coze 图片（单张不超过 2MB），上传到当前 `ALIBABA_ACCESS_TOKEN` 对应店铺的 `AUTO_LISTING_ALIBABA_ALBUM_NAME` 相册（不存在时创建），并将成功图片的 ID、URL 和 SHA-256 保存到 `image_uploads.json`。任务中断后再次执行会按 SHA-256 复用已上传图片，避免重复上传。

准备成功后生成以下本地文件：

```text
output/JOB-001/
  image_upload_plan.json
  image_uploads.json
  validation.json
  publish_payload.json
```

最终任务状态为 `READY_FOR_PUBLISH`，表示参数已备好；这仍不是 1688 店铺草稿或商品链接。本项目没有 `alibaba.new.product.add` 调用路径，不会创建、上架或发布任何 1688 商品。
