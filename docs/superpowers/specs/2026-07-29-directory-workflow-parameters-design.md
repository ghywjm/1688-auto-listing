# 商品目录工作流参数文件设计

## 目标

每个商品输入目录新增一个 `workflow.json`，集中保存标题生成和图片生成工作流所需的全部非图片参数。调用两个目录工作流接口时，请求体只传 `input_ref`；程序自动读取同一商品目录下的参数文件和图片子目录。

## 目录约定

```text
inputs/
└── TEST-001-images/
    ├── workflow.json
    ├── main/
    ├── detail_image/
    ├── comimage/
    ├── sku/
    └── moban/
```

`workflow.json` 使用固定的两段结构：

```json
{
  "title": {
    "product_info": "按动橡皮擦",
    "current_title": "",
    "task_type": "",
    "max_results": 10,
    "top_k": 10,
    "candidate_count": 5,
    "brand_name": ""
  },
  "images": {
    "Product_Name": "按动橡皮擦",
    "category": "文具",
    "filename": "",
    "parameters": "",
    "platform": "1688"
  }
}
```

顶层只允许 `title` 和 `images`，两段都必须存在。各段也拒绝未声明字段，避免拼写错误被静默忽略。

## 字段规则

标题参数：

- `product_info`：必填的非空字符串。
- `current_title`：可省略或为空，默认空字符串。
- `task_type`：可省略或为空，默认空字符串。
- `max_results`：可省略，默认 `10`，必须大于等于 `1`。
- `top_k`：可省略，默认 `10`，必须大于等于 `1`。
- `candidate_count`：可省略，默认 `5`，必须大于等于 `1`。
- `brand_name`：可省略或为空，默认空字符串。

图片参数：

- `Product_Name`：必填的非空字符串，并保留 Coze 工作流现有字段名。
- `category`：必填的非空字符串。
- `filename`：可省略或为空，默认空字符串。
- `parameters`：可省略或为空，默认空字符串。
- `platform`：可省略，默认 `1688`。

图片字段不写入 `workflow.json`。程序继续从 `main/`、`detail_image/`、`comimage/`、`sku/` 和 `moban/` 自动发现并校验图片。

## 接口与数据流

两个现有接口路径保持不变：

```text
POST /api/v2/tasks/{task_id}/workflows/title/submit-from-directory
POST /api/v2/tasks/{task_id}/workflows/images/submit-from-directory
```

两者统一只接收：

```json
{
  "input_ref": "TEST-001-images"
}
```

程序先安全解析 `input_ref`，再读取并严格校验 `workflow.json`。标题接口只把 `title` 段与 `main/` 图片组合成百炼入参；图片接口只把 `images` 段与各图片子目录组合成 Coze 入参。解析后的完整非图片参数和 `input_ref` 继续作为任务输入快照保存，以维持现有幂等与审计语义。

请求体不再接受业务参数覆盖文件内容，确保参数只有一个来源。

## 错误处理

以下情况在调用远程服务前返回 HTTP `400`，并给出包含文件路径或字段位置的中文错误：

- 商品输入目录不存在或 `input_ref` 非法。
- `workflow.json` 不存在、不可读取或不是合法 JSON。
- 顶层结构、工作流分段或字段不符合约定。
- 必填字符串为空或数值小于允许范围。
- 所需图片目录或图片文件不符合现有规则。

远程服务错误、异步状态和结果归一化继续沿用现有行为。

## 兼容范围

本次只修改两个 `submit-from-directory` 接口的请求体来源，不修改直接提交接口、刷新接口、结果文件路径、图片目录命名或远程平台适配器。已有请求体中携带业务参数的目录调用将被拒绝，调用方需要把这些参数移动到 `workflow.json`。

## 测试范围

- 参数文件模型的必填、默认值、别名和额外字段校验。
- 标题目录提交从文件读取参数，并只使用 `main/` 图片。
- 图片目录提交从文件读取参数，并扫描既有图片子目录。
- 缺失文件、非法 JSON 和非法字段映射为 HTTP `400`。
- 两个接口仅凭 `input_ref` 可以完成委托。
- 现有标题、图片、目录安全、幂等和远程刷新测试保持通过。
