# YAML 任务运行器设计

## 目标

为首次真实联调提供一个最小、可重复执行的 YAML 入口。运行器复用现有类目、百炼、Coze、任务状态和产物存储，不引入新的发布逻辑，也不自动确认商品草稿。

## 非目标

- 不自动猜测或选择 1688 类目。
- 不在类目确定前预制属性字段。
- 不自动填写属性、价格、库存、交易或物流数据。
- 不重复提交远程工作流；只针对已保存的远程 ID 自动查询状态。
- 不调用 `alibaba.new.product.add`。

## 输入文件

用户维护一份 UTF-8 YAML，例如 `inputs/TEST-001.yaml`：

```yaml
job_id: TEST-001

category:
  keyword: 保温杯

coze:
  enabled: true
  category: 保温杯
  main_image:
    - D:/商品输入/main.jpg
  detail_image: []
  parameters: 容量500ml，银色
  comimage: []
  sku_info: []
  platform: "1688"
  Product_Name: 不锈钢保温杯
  filename: cup-001
  moban: D:/商品输入/template.jpg

bailian:
  enabled: false
  image_url:
    - https://example.invalid/main.jpg
  product_info: 不锈钢保温杯
  current_title: ""
  task_type: generate
  max_results: 10
  top_k: 8
  candidate_count: 8
  brand_name: ""
```

密钥继续只从 `.env` 读取。YAML 不允许包含 Token、App Secret 或 Access Token。

## 命令入口

新增命令：

```powershell
python -m auto_listing.app run --input inputs/TEST-001.yaml
```

正常联调只需执行一次命令。运行器在终端完成类目选择、属性填写确认和远程状态等待，最后启动现有审核服务。异常中断后仍可重复执行，并根据任务产物和远程 ID 恢复，不重复创建任务或提交已经提交的远程工作流。

## 单次交互流程

运行器按以下顺序执行：

1. 校验 YAML 和本地图片路径。
2. 若任务不存在则创建任务；已存在则复用。
3. 使用 `category.keyword` 搜索叶子类目。
4. 保留现有 `category_candidates.json`，并额外生成 `category_candidates.yaml`。
5. 在终端按序号展示候选类目，用户输入序号或候选 `category_id`。
6. 验证选择必须来自当前候选列表，然后获取实时 Schema，并生成：
   - `selected_category.json`
   - `schema.raw.json`
   - `schema.normalized.json`
   - `attributes.yaml`
7. 打印 `attributes.yaml` 绝对路径，等待用户填写；用户完成后回到终端按 Enter。
8. 重新读取并校验 `schema_hash`、类目以及属性 YAML 结构。
9. 对 `enabled: true` 的 AI 分支执行：
   - 没有远程 ID 时提交一次；
   - 已有远程 ID 时沿用该 ID；
   - 每隔 3 秒查询状态，最长等待 10 分钟；
   - 完成后读取标准化产物，失败时立即停止并保留证据。
10. 使用现有 `DraftWorkflow.initialize` 生成 `draft.json`。
11. 启动现有本地审核服务，并打印审核页地址。

自动查询只读取同一个远程任务，不再次调用提交接口。超过等待时间时命令退出并保留远程 ID；再次执行同一命令后继续查询原任务。

终端交互示例：

```text
[1] 123456 - 保温杯
[2] 234567 - 真空杯
请选择序号或类目 ID：1

已生成 D:\自动上架\1688-auto-listing\output\TEST-001\attributes.yaml
请填写属性文件，完成后按 Enter 继续...
```

## 属性填写

`attributes.yaml` 必须在选定类目并取得实时 Schema 后由程序生成。用户只填写程序生成的字段：

```yaml
cat_prop:
  p-123:
    label: 材质
    required: true
    value: 28355
    text: 聚酯纤维

sale_prop:
  p-456:
    label: 颜色
    required: true
    support_img: true
    values:
      - value: 1
        text: 白色
```

用户不得修改 `schema_hash`、`category_id` 或 `scene`。用户按 Enter 后，运行器调用现有 `DraftWorkflow.initialize` 从该文件生成 `draft.json`。一旦 `draft.json` 已存在，后续编辑以页面和 `draft.json` 为准，修改 `attributes.yaml` 不再自动同步。

## 完成联调

类目、Schema、属性文件和所需 AI 分支成功后，运行器自动完成：

1. 初始化 `draft.json`。
2. 启动现有服务。
3. 打印 `http://127.0.0.1:8765/jobs/<JOB-ID>`。

用户随后在审核页填写标题、SKU、图片、交易和物流数据。确认内容后按现有流程准备发布参数，最终停在 `READY_FOR_PUBLISH`。

## 错误与安全

- YAML 结构错误、本地文件不存在或终端输入不对应候选类目时，命令返回非零状态且不推进任务。
- 某平台 `enabled: true` 但 `.env` 凭证不完整时，明确指出缺失配置。
- 输入 YAML 不由程序回写；所有生成文件都写入任务输出目录。
- 继续使用 `JobStore` revision、远程 ID 幂等保护和 `ArtifactStore` 原子写入。

## 测试

- YAML 模型解析、别名和敏感字段拒绝。
- 单次运行创建任务、搜索并生成候选 YAML。
- 终端选择非法候选时停止。
- 选择合法候选后生成 Schema 与属性文件并等待确认。
- AI 分支提交、定时刷新、超时恢复以及完成后不重复提交。
- 禁用百炼时只运行 Coze。
- 已存在任务和重复运行的幂等行为。
- AI 完成后初始化草稿并进入本地服务启动入口。
