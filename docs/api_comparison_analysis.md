# 两个发布接口的对比分析

## 一、接口基本信息

### 当前使用的接口
- **API名称**: `alibaba.new.product.add`
- **API命名空间**: `com.alibaba.product` (推测)
- **参数结构**: 
  ```json
  {
    "catId": 1829,
    "scene": "popular",
    "dataBody": "{...JSON字符串...}"
  }
  ```

### 智能工具发布接口
- **API名称**: `alibaba.product.tool.add`
- **API命名空间**: `com.alibaba.product`
- **参数结构**: 扁平化参数（见文档示例）

---

## 二、关键参数对比

### 1. 商品属性 (attributes)

#### 当前接口 (`alibaba.new.product.add`)
**位置**: `dataBody.formValues.catProp`

```json
{
  "catProp": {
    "custom": [],
    "spuId": null,
    "p-364": {
      "value": 268584860,
      "text": "贝壳帽"
    },
    "p-1398": {
      "value": "黑胶贝壳帽",
      "text": "黑胶贝壳帽"
    }
  }
}
```

**特点**：
- 属性key格式：`p-{attributeID}`（例如 `p-364`）
- 每个属性是对象：`{value: ..., text: ...}`
- 有 `custom` 和 `spuId` 容器字段

---

#### 智能工具接口 (`alibaba.product.tool.add`)
**位置**: 顶层 `attributes` 数组

```json
{
  "attributes": [
    {
      "attributeID": "100000691",
      "attributeName": "货源类别",
      "value": "现货",
      "isCustom": "false",
      "valueID": "46874"
    },
    {
      "attributeID": "1398",
      "attributeName": "货号",
      "value": "YHHX趴鹿26",
      "isCustom": "false",
      "valueID": "123456"
    }
  ]
}
```

**特点**：
- 数组结构，每个元素是一个属性对象
- 必须包含：`attributeID`, `attributeName`, `value`, `isCustom`
- 有 `valueID` 字段（枚举值的ID）
- **关键差异**：没有 `p-` 前缀，直接用原始ID

---

### 2. 销售属性 (SKU属性)

#### 当前接口
**位置**: `dataBody.formValues.saleProp`

```json
{
  "saleProp": {
    "p-3216": [
      {
        "value": -1,
        "text": "黑色",
        "custom": true,
        "imgUrl": "img/ibank/..."
      }
    ]
  }
}
```

**SKU表**: `dataBody.formValues.skuTable`
```json
{
  "skuTable": [
    {
      "sku_props": [
        {
          "id": "3216",
          "name": "颜色",
          "label": "p-3216",
          "value": -1,
          "text": "黑色"
        }
      ],
      "sku_price": 25.50,
      "sku_amountOnSale": 100,
      "sku_cargoNumber": "SKU001"
    }
  ]
}
```

---

#### 智能工具接口
**位置**: 
- 销售属性定义在 `attributes` 数组中（与普通属性混合）
- SKU信息在 `skuInfos` 数组

```json
{
  "attributes": [
    {
      "attributeName": "颜色",
      "value": "粉红",
      "attributeID": "3216",
      "isCustom": "false"
    },
    {
      "attributeName": "尺码",
      "value": "S",
      "attributeID": "450",
      "isCustom": "false"
    }
  ],
  "skuInfos": [
    {
      "attributes": [
        {
          "attributeID": 3216,
          "attributeValue": "粉红"
        },
        {
          "attributeID": 450,
          "attributeValue": "S"
        }
      ],
      "amountOnSale": 0
    }
  ]
}
```

**关键差异**：
- 销售属性和普通属性混在一起
- `skuInfos` 中没有价格信息（`sku_price`），只有库存
- `skuInfos.attributes` 结构简化：只有 `attributeID` 和 `attributeValue`

---

### 3. 价格和销售信息

#### 当前接口
```json
{
  "quotationType": {"value": 1},
  "skuTable": [...],  // 价格在这里
  "totalSales": 1000
}
```

#### 智能工具接口
```json
{
  "saleInfo": {
    "supportOnlineTrade": "false",
    "mixWholeSale": "false",
    "saleType": "normal",
    "priceAuth": "false",
    "amountOnSale": 0.0,
    "unit": "件",
    "minOrderQuantity": "2",
    "quoteType": "2"
  }
}
```

**关键差异**：
- 智能工具接口没有明确的SKU级别价格设置
- `quoteType: "2"` 表示按规格报价，但价格信息缺失？

---

### 4. 图片信息

#### 当前接口
```json
{
  "primaryPicture": {
    "imageList": [
      {"url": "img/ibank/..."}
    ]
  }
}
```

#### 智能工具接口
```json
{
  "image": {
    "images": ["img/ibank/2018/215/526/9269625512_1660977857.jpg"]
  }
}
```

**差异**：`imageList` vs `images`

---

### 5. 物流信息

#### 当前接口
```json
{
  "officialLogistics": {
    "showLogisticsCategory": "sku",
    "skuInfo": [...]
  }
}
```

#### 智能工具接口
```json
{
  "shippingInfo": {
    "freightTemplateID": "0"
  }
}
```

**差异**：结构完全不同

---

## 三、新增字段

智能工具接口特有：
- **recogniseID**: 智能详情页识别号（必填）
- **periodOfValidity**: 信息有效期
- **bizType**: 业务类型（1-5）

---

## 四、兼容性评估

### ❌ **不兼容点**

1. **整体结构**：
   - 当前：`{catId, scene, dataBody: {global, formValues}}`
   - 智能：扁平化 `{productType, categoryID, subject, attributes, ...}`

2. **属性字段名**：
   - 当前：`catProp`（对象，key为 `p-{id}`）
   - 智能：`attributes`（数组）

3. **销售属性**：
   - 当前：`saleProp` 独立对象
   - 智能：混在 `attributes` 数组中

4. **SKU结构**：
   - 当前：`skuTable` 包含价格、库存、编码等
   - 智能：`skuInfos` 仅包含属性组合和库存

5. **价格体系**：
   - 当前：每个SKU独立价格
   - 智能：统一在 `saleInfo` 中？（文档示例不明确）

---

## 五、结论

### ⚠️ **两个接口参数格式完全不兼容！**

**原因**：
1. 数据结构差异巨大（嵌套 vs 扁平）
2. 字段命名不同
3. 属性/SKU的组织方式不同

### 🔧 **需要的工作量**

如果要支持 `alibaba.product.tool.add`，需要：

1. **新建一个独立的转换器**：
   ```python
   def build_intelligent_tool_payload(draft: ProductDraft) -> dict:
       """将Draft转换为智能工具接口格式"""
       pass
   ```

2. **映射关系**：
   - `draft.attributes` → `attributes` 数组
   - `draft.sale_properties` → 也放入 `attributes` 数组
   - `draft.skus` → `skuInfos` 数组
   - 主图：`draft.images.main_images` → `image.images`
   - 详情页：`draft.intelligent_detail.page_content` → `description`

3. **需要解决的疑问**：
   - ✅ SKU价格如何设置？（文档示例中 `skuInfos` 没有价格字段）
   - ✅ 按SKU报价时，价格在哪里？
   - ✅ 详情页HTML放在哪个字段？

---

## 六、建议方案

### 方案A：双接口并存（推荐）

```python
class Alibaba1688Client:
    def publish_product(self, payload: PublishPayload) -> dict:
        """标准发布接口（当前实现）"""
        return self._call("alibaba.new.product.add", ...)
    
    def publish_product_with_intelligent_tool(
        self, 
        draft: ProductDraft,
        recognise_id: str
    ) -> dict:
        """智能工具发布接口（新增）"""
        tool_payload = self._build_tool_payload(draft, recognise_id)
        return self._call("alibaba.product.tool.add", tool_payload)
```

### 方案B：统一入口

```python
def publish_product(self, draft: ProductDraft) -> dict:
    if draft.intelligent_detail and draft.intelligent_detail.recognise_id:
        return self._publish_via_tool_api(draft)
    else:
        return self._publish_via_standard_api(draft)
```

---

## 七、待确认问题

1. ✅ **智能工具接口的SKU价格如何设置？**
   - 需要测试或查阅更详细文档

2. ✅ **详情页HTML内容放在哪个字段？**
   - 文档示例中有 `description` 字段吗？

3. ✅ **`recogniseID` 是否必填？**
   - 文档标注为"必填"

4. ✅ **两个接口的权益差异有多大？**
   - "慧眼识货"权益的具体影响？
