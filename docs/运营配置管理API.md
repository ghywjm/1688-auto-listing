# 运营配置管理 API

## 概述

运营配置管理API提供了对 `config/operations.xlsx` 文件的在线查看、编辑和上传功能，支持前端界面化管理运营模板和数量报价规则。

**基础路径**: `/api/v2/operations-config`

## 数据结构

### 物流配置 (LogisticsProfileRow)

| 字段名 | 类型 | 说明 |
|--------|------|------|
| `style_code` | string | 款式编码（必填，非空） |
| `freight_template_name` | string | 运费模板名称（必填，非空） |

### 数量报价 (PricingRuleRow)

| 字段名 | 类型 | 说明 |
|--------|------|------|
| `style_code` | string | 款式编码（必填，非空） |
| `begin_amount` | integer | 起订量（必填，大于0） |
| `unit_price` | float | 单价（必填，大于0） |

### 完整配置 (OperationsConfig)

```json
{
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
- `404 Not Found`: 配置文件不存在
- `422 Unprocessable Entity`: Excel格式不正确
- `503 Service Unavailable`: 配置路径未设置

---

### 2. 在线编辑运营配置

**PUT** `/api/v2/operations-config`

在线编辑配置数据并保存回 Excel 文件。自动创建备份，失败时自动恢复。

#### 请求体

```json
{
  "logistics_profiles": [
    {
      "款式编码": "新款式",
      "运费模板名称": "新模板"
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

**注意**: 请求体使用中文字段名（与Excel列名一致），响应体使用英文字段名。

#### 响应示例

```json
{
  "logistics_profiles": [
    {
      "style_code": "新款式",
      "freight_template_name": "新模板"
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
- `500 Internal Server Error`: 保存失败（自动恢复备份）

---

### 3. 上传 Excel 配置文件

**POST** `/api/v2/operations-config/upload`

上传新的 `operations.xlsx` 文件替换现有配置。自动校验格式并创建备份。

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
      "freight_template_name": "上传模板"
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
- `500 Internal Server Error`: 保存失败（自动恢复备份）

#### 文件要求

1. **必须是 `.xlsx` 格式**
2. **必须包含且仅包含两张工作表**:
   - `logistics_profiles`: 物流配置表
   - `pricing_rules`: 数量报价表
3. **表头必须严格匹配**:
   - `logistics_profiles`: `款式编码` | `运费模板名称`
   - `pricing_rules`: `款式编码` | `起订量` | `单价`
4. **每张表至少包含一行数据**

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
- `404 Not Found`: 配置文件不存在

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
async function saveConfig(logisticsData, pricingData) {
  const response = await fetch('/api/v2/operations-config', {
    method: 'PUT',
    headers: {
      'Content-Type': 'application/json',
      'X-API-Key': API_KEY
    },
    body: JSON.stringify({
      logistics_profiles: logisticsData.map(row => ({
        '款式编码': row.styleCode,
        '运费模板名称': row.templateName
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
3. 填写款式编码、运费模板名称
4. 添加数量报价阶梯（起订量、单价）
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
  "detail": "Excel 必须包含且仅包含 logistics_profiles 和 pricing_rules 两张表，当前: ['Sheet1']"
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

## 备份机制

所有写入操作（PUT 和 POST）都会自动创建备份：

1. **备份文件名**: `operations.xlsx.backup`
2. **备份时机**: 写入前自动备份原文件
3. **失败恢复**: 写入失败时自动从备份恢复
4. **成功清理**: 写入成功后自动删除备份

## 安全性

- 所有接口都需要 `X-API-Key` 认证
- 文件上传限制为 `.xlsx` 格式
- 自动校验 Excel 结构和数据完整性
- 防止SQL注入、XSS等攻击（数据校验）

## 性能考虑

- 读取操作直接加载 Excel，响应时间 < 100ms
- 写入操作包含备份，响应时间 < 500ms
- 上传限制：默认 2MB（可通过 `max_request_body_bytes` 配置）

## 后续扩展建议

1. **版本控制**: 保留历史配置版本，支持回滚
2. **配置校验增强**: 检查款式编码是否在SKU中存在
3. **运费模板联动**: 从1688 API实时获取可用模板列表
4. **批量操作**: 支持批量删除、批量修改
5. **导入导出**: 支持 CSV 格式导入导出
