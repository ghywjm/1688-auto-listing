# Coze 图片目录输入设计

## 目标

让单任务 YAML 通过一个 `coze.input_directory` 自动发现并分类本地图片，同时修正 Coze 工作流 `Array<Image>` 与 `Image` 参数的上传后数据类型。百炼继续使用公开 URL 数组，不与 Coze 本地文件上传混用。

## YAML 契约

自动扫描模式：

```yaml
coze:
  enabled: true
  input_directory: D:/商品输入/TEST-001
  category: 遮阳帽
  parameters: "颜色：彩虹渐变、蓝色渐变、紫色渐变"
  platform: "1688"
  Product_Name: 新款交叉式空顶遮阳帽
  filename: hat-001
```

仍保留现有手工模式：

```yaml
coze:
  enabled: true
  category: 遮阳帽
  main_image:
    - D:/商品输入/main/01.jpg
  detail_image:
    - D:/商品输入/detail_image/01.jpg
  comimage:
    - D:/商品输入/comimage/01.jpg
  sku_info: []
  platform: "1688"
  Product_Name: 新款交叉式空顶遮阳帽
  filename: hat-001
  moban: D:/商品输入/moban/template.jpg
```

`input_directory` 与五个手工图片字段不能同时提供。发现两种来源时直接拒绝，不设置隐式覆盖优先级。

## 固定目录映射

```text
<input_directory>/main          -> main_image
<input_directory>/detail_image  -> detail_image
<input_directory>/comimage      -> comimage
<input_directory>/sku           -> sku_info
<input_directory>/moban         -> moban
```

每个目录递归扫描。支持 `.jpg`、`.jpeg`、`.png` 和 `.webp`，扩展名大小写不敏感；其他文件忽略。结果按相对于对应分类目录的路径进行不区分大小写的稳定排序，保证重复运行的上传顺序一致。

校验规则：

- `main` 至少一张图片。
- `detail_image` 至少一张图片。
- `comimage` 至少一张图片。
- `sku` 允许不存在或为空。
- `moban` 必须恰好一张图片。
- 所有发现的文件必须可读取且非空。
- 相对 `input_directory` 按任务 YAML 所在目录解析；绝对路径保持不变。

## 数据流

```text
任务 YAML
-> 解析 input_directory
-> 递归发现并分类本地路径
-> 生成 ImageWorkflowInput
-> Coze files.upload
-> Array<Image>: [{"file_id": "..."}]
-> Image: {"file_id": "..."}
-> workflows.runs.create(parameters=...)
```

当前适配器把上传结果调用 `json.dumps` 变成字符串，与截图中的 Coze 类型不一致。修改后，四个数组字段直接保存 `list[dict[str, str]]`，`moban` 直接保存 `dict[str, str]`。非图片参数原样透传。

## 百炼契约

百炼开始节点保持八个字段：

```yaml
bailian:
  enabled: true
  image_url:
    - https://cbu01.alicdn.com/img/ibank/example.jpg
  product_info: 遮阳帽
  current_title: ""
  task_type: generate
  max_results: 10
  top_k: 8
  candidate_count: 8
  brand_name: ""
```

`image_url` 仍要求公开 HTTP(S) URL。提交百炼时继续转换为：

```json
{"image_url":{"url":["https://..."]}}
```

百炼 prompt 继续从 `.env` 的 `AUTO_LISTING_BAILIAN_PROMPT` 读取，不放入任务 YAML。

## 错误与恢复

- 目录缺失、必填分类为空、模板数量不等于一或混用两种输入模式时，在创建远程任务前返回 `YamlRunnerError`。
- 自动发现后的路径写入 `images/input.json`，上传后的原生 Coze 参数写入 `images/uploaded_parameters.json`，便于核对类型和顺序。
- 已存在 `coze_execute_id`、提交产物或完成产物时，恢复流程不重新扫描已经移动的原始文件。
- 不改变现有提交意图、远程 ID 对账和防重复提交逻辑。

## 修改范围

- `src/auto_listing/domain/job_input.py`：增加 `input_directory` 和互斥校验。
- 新建图片发现服务：只负责路径映射、扫描、排序和数量校验。
- `src/auto_listing/adapters/coze_client.py`：上传后返回原生数组/对象。
- `src/auto_listing/orchestration/yaml_job_runner.py`：在首次提交前解析目录并生成正式输入。
- `inputs/job.example.yaml` 与 `inputs/TEST-001.yaml`：切换为目录模式示例。
- `README.md`：记录目录结构和百炼字段。
- 单元测试覆盖扫描、排序、冲突、数量规则、上传后类型和恢复行为。
