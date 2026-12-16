# 运营配置管理 API

## 概述

运营配置按店铺独立保存。巨妙沿用 `config/operations.xlsx`，其他店铺使用 `config/shops/<shop_id>/operations.xlsx`。工作台切换店铺时会重新读取目标店的配置和实时运费模板。

所有接口都使用基础路径 `/api/v2/operations-config`，多店铺调用时在 URL 末尾加上 `?shop_id=<店铺编号>`。下文示例中的模板名称和 ID 仅用于说明格式，实际值应取自本店接口。

## 运营操作

1. 在工作台右上角选择店铺，打开「运营配置」。在本页切店时会保留当前页面，未保存的修改会先提示确认。
2. 在「物流配置」里按款式选择本店模板。新建或修改 1688 模板后点击「刷新运费模板」。重名时按 ID 区分。原模板缺失时，页面保留旧名称并提示重选。
3. 新店可以点「从其他店铺复制」，选择来源店，核对新增款式和报价数量后点「加入草稿」。已有的运费选择保留，已有报价的款式会跳过整组报价。新款式需选择目标店的运费模板。
4. 新款只需保存款式和本店运费模板。起订方案按店保存，跨店复制保留目标店方案。手动报价只用于例外款式。
5. 商品组装按本店、类目和发货地匹配模板。正式发布前以最终提交参数再次查询，模板不可用或查询失败时不会提交商品。

## 自动三档价

定价顺序为任务人工改价、本店同款式的手填报价、自动报价。只要本店 `pricing_rules` 中有该款式的有效报价，就整组使用手填的数量和单价。即使 SKU 的采购价、成本价或基本售价缺失，或各规格成本不同，也可以使用这组手填价。

没有手填报价时，聚水潭采购价齐全则整组使用采购价，否则整组使用成本价。同款 SKU 的有效成本按四位小数比较，一致时按数量报价。不同成本继续使用各 SKU 的基本售价。自动报价所需的成本缺失或非正数时，需先核对商品资料。

单价 = 成本 ÷（1 − 2.5% − 利润率）。运费由物流模板处理，不参与计算。每档独立计算，最终四舍五入到分。

| 本店方案 | 第一档 | 第二档 | 第三档 |
|---|---|---|---|
| 一件起订（默认） | 1 件，25% | 500 件，12.5% | 2000 件，10% |
| 两件起订 | 2 件，22.5% | 500 件，12.5% | 5000 件，10% |

删除该款式的全部手填行并保存后，新任务按本店方案自动定价。本店尚未创建运营工作簿时，自动报价默认一件起订。已存在的工作簿损坏或配置无效时会提示修正。已锁定的自动组装快照不会随店铺方案变化。

使用 `POST /api/v2/operations-config/pricing-preview?shop_id=jumiao` 试算。请求体 `{"cost":"2.10","minimum_order":1}` 会返回 1 件 2.90 元、500 件 2.47 元、2000 件 2.40 元。试算不会写入任务或工作簿。

## 数据结构

### 物流配置 (LogisticsProfileRow)

| 字段名 | 类型 | 说明 |
|--------|------|------|
| `style_code` | string | 款式编码（必填，非空） |
| `freight_template_name` | string | 运费模板名称（必填，非空） |
| `freight_template_id` | integer 或 null | 1688 模板 ID。旧表可为空，首次通过校验后写入实际 ID |

### 数量报价 (PricingRuleRow)

| 字段名 | 类型 | 说明 |
|--------|------|------|
| `style_code` | string | 款式编码（必填，非空） |
| `begin_amount` | integer | 起订量（必填，大于0） |
| `unit_price` | float | 单价（必填，大于 0，最多四位小数） |

### 完整配置 (OperationsConfig)

`minimum_order` 为本店自动定价方案，只接受数字 1 或 2。缺省为 1。只使用自动报价时 `pricing_rules` 传空数组。

```json
{
  "minimum_order": 1,
  "logistics_profiles": [
    {
      "style_code": "贝雷帽",
      "freight_template_name": "运费模版-气泡袋"
    }
  ],
  "pricing_rules": [
    {
      "style_code": "贝雷帽",
      "begin_amount": 1,
      "unit_price": 8.24
    },
    {
      "style_code": "贝雷帽",
      "begin_amount": 500,
      "unit_price": 8.0
    }
  ]
}
```

## API 端点

### 查询本店运费模板

**GET** `/api/v2/operations-config/freight-templates?shop_id=jumiao`

返回本店的模板 ID 和名称。查询使用当前店铺的 1688 授权。没有可用模板时返回空数组，未授权返回 503，平台查询失败返回 502。远端不可用时仍可读取、下载已保存的工作簿。

```json
{"templates": [{"id": 404235286, "name": "3.8运费模板"}]}
```

### 1. 读取运营配置

**GET** `/api/v2/operations-config`

读取当前 `operations.xlsx` 文件的完整内容。

#### 响应示例

```json
{
  "logistics_profiles": [
    {
      "style_code": "贝雷帽",
      "freight_template_name": "运费模版-气泡袋"
    },
    {
      "style_code": "黑胶贝壳帽",
      "freight_template_name": "指导运费-纸箱"
    }
  ],
  "pricing_rules": [
    {
      "style_code": "贝雷帽",
      "begin_amount": 1,
      "unit_price": 8.24
    },
    {
      "style_code": "贝雷帽",
      "begin_amount": 500,
      "unit_price": 8.0
    },
    {
      "style_code": "贝雷帽",
      "begin_amount": 2000,
      "unit_price": 7.77
    }
  ]
}
```

#### 状态码

- `200 OK`: 成功读取
- `404 Not Found`: 店铺不存在。新店没有工作簿时返回 200 和两张空表
- `422 Unprocessable Entity`: Excel格式不正确
- `503 Service Unavailable`: 配置路径未设置

---

### 2. 在线编辑运营配置

**PUT** `/api/v2/operations-config`

在线编辑和 Excel 上传共用整表校验。物流配置中每个款式只能出现一次，同款阶梯起订量不能重复，起订量增大时单价不能上升。提交 ID 时必须属于本店，且名称与 ID 一致。只有名称时必须在本店唯一匹配。

#### 请求体

```json
{
  "logistics_profiles": [
    {
      "款式编码": "新款式",
      "运费模板名称": "新模板",
      "运费模板ID": 12345
    }
  ],
  "pricing_rules": [
    {
      "款式编码": "新款式",
      "起订量": 10,
      "单价": 5.5
    }
  ]
}
```

请求体支持中文表头或英文字段名，响应体使用英文字段名。

#### 响应示例

```json
{
  "logistics_profiles": [
    {
      "style_code": "新款式",
      "freight_template_name": "新模板",
      "freight_template_id": 12345
    }
  ],
  "pricing_rules": [
    {
      "style_code": "新款式",
      "begin_amount": 10,
      "unit_price": 5.5
    }
  ]
}
```

#### 状态码

- `200 OK`: 成功更新
- `422 Unprocessable Entity`: 数据校验失败
- `502 / 503`: 本店模板查询失败或尚未授权，本次保存未写入

---

### 3. 上传 Excel 配置文件

**POST** `/api/v2/operations-config/upload`

上传新的 `operations.xlsx` 替换所选店铺的配置。通过校验后按标准表头重新生成工作簿，不保留自定义样式。建议先下载现有配置留档。

#### 请求

```bash
curl -X POST http://localhost:4060/api/v2/operations-config/upload \
  -H "X-API-Key: YOUR_API_KEY" \
  -F "file=@/path/to/operations.xlsx"
```

#### 响应示例

```json
{
  "logistics_profiles": [
    {
      "style_code": "上传款式",
      "freight_template_name": "上传模板",
      "freight_template_id": 12346
    }
  ],
  "pricing_rules": [
    {
      "style_code": "上传款式",
      "begin_amount": 100,
      "unit_price": 10.5
    }
  ]
}
```

#### 状态码

- `200 OK`: 上传成功
- `422 Unprocessable Entity`: 文件格式不正确或结构不符
- `502 / 503`: 本店模板查询失败或尚未授权，本次上传未写入

#### 文件要求

1. **必须是 `.xlsx` 格式**
2. **工作表约定**
   - `logistics_profiles`: 物流配置表
   - `pricing_rules` 为手动报价表，可只保留表头
   - `pricing_settings` 为店铺起订方案。导入没有此表的旧工作簿时采用一件起订
3. **表头必须严格匹配**:
   - `logistics_profiles`: `款式编码` | `运费模板名称` | `运费模板ID`
   - `pricing_rules`: `款式编码` | `起订量` | `单价`
   - `pricing_settings` 只有一列 `默认起订量`，第二行填写数字 1 或 2
4. 兼容缺少第三列的旧物流表。改用其他模板时应同时更新名称和 ID，也可清空 ID 后按本店唯一名称重新匹配。失效 ID 不会自动替换为同名模板。
5. 物流和手动报价允许只有表头的空表。所有表均不允许公式。校验失败时保留原文件。

---

### 4. 下载当前配置文件

**GET** `/api/v2/operations-config/download`

下载当前的 `operations.xlsx` 文件。

#### 响应

- **Content-Type**: `application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`
- **文件名**: `operations.xlsx`

#### 使用示例

```bash
curl -X GET http://localhost:4060/api/v2/operations-config/download \
  -H "X-API-Key: YOUR_API_KEY" \
  -o operations.xlsx
```

#### 状态码

- `200 OK`: 下载成功
- `404 Not Found`: 店铺不存在。新店尚未保存时会下载带标准表头的空表

---

## 前端集成建议

### 1. 展示配置列表

```javascript
// 获取运营配置
async function fetchOperationsConfig() {
  const response = await fetch('/api/v2/operations-config', {
    headers: {
      'X-API-Key': API_KEY
    }
  });
  const config = await response.json();
  
  // 渲染物流配置表格
  renderLogisticsTable(config.logistics_profiles);
  
  // 渲染数量报价表格
  renderPricingTable(config.pricing_rules);
}
```

### 2. 在线编辑

```javascript
// 编辑后提交
async function saveConfig(logisticsData, pricingData, minimumOrder) {
  const response = await fetch('/api/v2/operations-config', {
    method: 'PUT',
    headers: {
      'Content-Type': 'application/json',
      'X-API-Key': API_KEY
    },
    body: JSON.stringify({
      minimum_order: minimumOrder,
      logistics_profiles: logisticsData.map(row => ({
        '款式编码': row.styleCode,
        '运费模板名称': row.templateName,
        '运费模板ID': row.templateId
      })),
      pricing_rules: pricingData.map(row => ({
        '款式编码': row.styleCode,
        '起订量': row.beginAmount,
        '单价': row.unitPrice
      }))
    })
  });
  
  if (response.ok) {
    alert('保存成功！');
    fetchOperationsConfig(); // 刷新显示
  } else {
    const error = await response.json();
    alert('保存失败: ' + error.detail);
  }
}
```

### 3. 上传 Excel 文件

```javascript
// 文件上传
async function uploadExcel(file) {
  const formData = new FormData();
  formData.append('file', file);
  
  const response = await fetch('/api/v2/operations-config/upload', {
    method: 'POST',
    headers: {
      'X-API-Key': API_KEY
    },
    body: formData
  });
  
  if (response.ok) {
    const config = await response.json();
    alert('上传成功！');
    // 刷新显示
    renderLogisticsTable(config.logistics_profiles);
    renderPricingTable(config.pricing_rules);
  } else {
    const error = await response.json();
    alert('上传失败: ' + error.detail);
  }
}

// HTML
<input type="file" accept=".xlsx" onchange="uploadExcel(this.files[0])" />
```

### 4. 下载当前配置

```javascript
// 下载配置文件
function downloadConfig() {
  const link = document.createElement('a');
  link.href = '/api/v2/operations-config/download';
  link.download = 'operations.xlsx';
  link.click();
}
```

## 使用场景

### 场景1：运营人员在线填写配置

1. 运营人员打开前端配置页面
2. 点击"新增款式"按钮
3. 填写款式编码，从下拉列表选择本店模板
4. 确认本店起订方案，只有需要特殊报价时才手动填写单价和阶梯
5. 点击"保存"，调用 `PUT /api/v2/operations-config`

### 场景2：批量导入Excel配置

1. 运营人员在本地Excel工具中批量填写配置
2. 点击前端"上传Excel"按钮
3. 选择本地 `operations.xlsx` 文件
4. 后端自动校验并替换配置
5. 前端刷新显示新配置

### 场景3：下载模板编辑后上传

1. 点击"下载当前配置"获取模板
2. 在Excel中编辑配置
3. 通过"上传Excel"重新导入

## 错误处理

### 常见错误

#### 1. 款式编码为空

```json
{
  "detail": "数据校验失败: 1 validation error for LogisticsProfileRow\nstyle_code\n  String should have at least 1 character"
}
```

#### 2. Excel 缺少工作表

```json
{
  "detail": "运营工作簿必须包含 pricing_rules、logistics_profiles，可选 pricing_settings"
}
```

#### 3. 列名不匹配

```json
{
  "detail": "工作表 logistics_profiles 列名或顺序不符: 期望 ('款式编码', '运费模板名称'), 实际 ('编码', '模板')"
}
```

#### 4. 起订量或单价无效

```json
{
  "detail": "数据校验失败: 1 validation error for PricingRuleRow\nbegin_amount\n  Input should be greater than 0"
}
```

## 写入方式

校验成功后先在本店目录中写临时文件，再原子替换工作簿。未自动保留历史版本，需要回滚时可重新上传事先下载的副本。

## 安全性

- 所有接口都需要 `X-API-Key` 认证
- 文件上传限制为 `.xlsx` 格式
- 自动校验 Excel 结构和数据完整性
- 导入时拒绝公式，并校验模板归属和报价阶梯
