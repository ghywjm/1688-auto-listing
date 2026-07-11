# 1688 商品自动上架准备工具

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

编辑 `inputs/TEST-001.yaml`，填写类目关键词、Coze 本地图片路径和需要启用的 AI 分支。Token、App Secret 和 Access Token 仍只填写在 `.env`，不要写进任务 YAML。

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
→ 提交一次已启用的 AI 工作流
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

自动查询不会重复提交百炼或 Coze。命令中断或本地等待超时后，再次执行同一命令会读取 `job.json` 中保存的远程 ID并继续查询。

类目确定后，程序会提示真实属性文件路径，例如：

```text
D:\自动上架\1688-auto-listing\output\TEST-001\attributes.yaml
```

填写完成后回到终端按 Enter。不要修改其中的 `schema_hash`、`category_id` 和 `scene`。程序生成 `draft.json` 后，后续修改请使用审核页；再次编辑 `attributes.yaml` 不会自动覆盖已经存在的草稿。

`.pytest-tmp` 下的 `job.json`、`draft.json` 和其他文件都是自动测试临时数据，不能作为真实任务输入。真实任务始终保存在 `output/<JOB-ID>/`。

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
http://127.0.0.1:8765/health
http://127.0.0.1:8765/api/jobs/JOB-001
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
POST http://127.0.0.1:8765/api/jobs/JOB-001/category/search
Content-Type: application/json

{"keyword":"空气炸锅纸"}
```

人工从响应候选中选择类目：

```text
POST http://127.0.0.1:8765/api/jobs/JOB-001/category/select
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
POST http://127.0.0.1:8765/api/jobs/JOB-001/workflows/title/submit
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
POST http://127.0.0.1:8765/api/jobs/JOB-001/workflows/title/refresh
```

### 提交 Coze 图片任务

图片字段填写服务所在电脑可读取的本地路径。四个数组字段会逐文件上传，`moban` 是单个模板图片：

```text
POST http://127.0.0.1:8765/api/jobs/JOB-001/workflows/images/submit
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

之后按需查询一次：

```text
POST http://127.0.0.1:8765/api/jobs/JOB-001/workflows/images/refresh
```

这不是把整个程序分三次重新运行。`submit` 和后续一个或多个 `refresh` 都属于同一个 `JOB-001`，远程 ID 已写入 `output/JOB-001/job.json`；关闭后端再启动也会沿用同一 ID，不会重复提交。

Coze 正式结束字段保持为 `image_urls` 和 `image_urls_id`。其中 `image_urls_id` 必须是三个字符串计数，固定表示主图、详情图、SKU 图，例如 `["5", "10", "3"]`。系统会按计数从连续的 `image_urls` 中切分；数量不等、不是三个元素或元素不是字符串时会停止处理，不猜测图片角色。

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
http://127.0.0.1:8765/jobs/JOB-001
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
