# 1688 自动上架项目迁移报告

生成时间：2026-07-15

本文用于把当前 Codex 桌面端的上下文迁移到网页版 GPT。请把本文视为“最新交接说明”，优先级高于历史聊天记录。历史聊天中包含大量临时排错、旧方案和已经废弃的判断，迁移时只能作为参考，不能直接当成最终方案。

## 1. 当前项目目标

项目目标是把本地商品资料、图片工作流、标题工作流、1688 实时发布 Schema、相册上传和新版商品发布接口串成一条自动上架链路。

当前核心命令链路：

```bash
python -m auto_listing.app run --input inputs/TEST-001.yaml
python -m auto_listing.app continue --job TEST-002
python -m auto_listing.app prepare-payload --job TEST-002
python -m auto_listing.app publish --job TEST-002
```

其中：

- `run`：选择类目、拉取实时 Schema、生成 `attributes.yaml`，等待属性填写，然后运行标题/图片工作流并生成 `product_draft.yaml`。
- `continue`：读取并校验 `product_draft.yaml`，保存为内部草稿。
- `prepare-payload`：上传图片到 1688 相册，调用 `getSubSchema` 动态刷新 Schema，生成 `publish_payload.json`。
- `publish`：人工确认后读取 `publish_payload.json`，调用 1688 新版商品发布接口。

## 2. 最重要的迁移边界

目前真正需要被“属性填写工作流”替代人工填写的是两张表：

- `output/TEST-002/attributes.yaml`
- `output/TEST-002/product_draft.yaml`

`output/TEST-002/publish_payload.json` 不应该人工填写，也不应该让工作流直接修改。它是系统根据前两张表、实时 Schema、`getSubSchema` 结果和图片相册上传结果自动生成的最终发布参数。

如果未来还需要人工改 `publish_payload.json`，说明前置表单模型或代码映射没有补完整，应该修 `attributes.yaml` / `product_draft.yaml` 的生成和映射，而不是把最终 payload 变成第三张人工表。

## 3. 当前关键产物

建议迁移到网页版 GPT 时上传这些文件：

```text
docs/网页版GPT迁移报告.md
docs/属性填写工作流对接与当前数据流说明.md
output/TEST-002/schema.normalized.json
output/TEST-002/schema.raw.json
output/TEST-002/schema.resolved.normalized.json
output/TEST-002/schema.resolved.raw.json
output/TEST-002/attributes.yaml
output/TEST-002/product_draft.yaml
output/TEST-002/publish_payload.json
output/TEST-002/image_upload_plan.json
output/TEST-002/image_uploads.json
output/TEST-002/publish_result.json
```

其中：

- `schema.normalized.json`：初始实时 1688 Schema，供 `attributes.yaml` 选填。
- `schema.raw.json`：初始官方原始 Schema。
- `schema.resolved.normalized.json`：经过 `getSubSchema` 动态刷新后的最终 Schema。
- `schema.resolved.raw.json`：动态刷新后的官方原始 Schema。
- `attributes.yaml`：第一阶段属性填写表。
- `product_draft.yaml`：第二阶段完整商品草稿。
- `publish_payload.json`：系统生成的最终发布参数，不人工改。
- `image_upload_plan.json` / `image_uploads.json`：图片上传计划和 1688 相册返回映射。

## 4. attributes.yaml 的定位

`attributes.yaml` 是根据 `schema.normalized.json` 生成的第一阶段表单。

它负责：

- 普通属性 `cat_prop`
- 销售属性 `sale_prop`
- 预留 SKU 组合草稿 `sku_table`

重要规则：

- 普通属性优先只填 `text`，不要手写 `value`。
- 如果属性有实时选项，填写内容必须在 `schema.normalized.json` 的 `options` 中存在。
- 多选属性使用英文逗号分隔，例如 `防晒,透气,遮阳`。
- 自定义销售属性需要使用稳定负整数 ID，例如 `-1`、`-2`、`-3`。
- `sku_table` 是早期 SKU 组合草稿，当前更重要的是后续 `product_draft.yaml` 中的完整 SKU。

正确理解：

```text
schema.normalized.json 告诉系统“1688 允许怎么填”
公司商品资料/聚水潭告诉系统“这个商品真实是什么”
属性工作流负责把真实商品事实映射到 1688 允许值
```

所以不建议维护一份“1688 全量属性表”。更应该维护“公司商品事实表”，再用工作流和实时 Schema 做匹配。

## 5. product_draft.yaml 的定位

`product_draft.yaml` 是发布前完整草稿。

它负责：

- 标题确认
- 普通属性展示与二次校验
- 销售属性
- SKU 组合
- SKU 价格
- SKU 库存
- 商家编码
- 销售属性图片绑定
- 主图、详情图、SKU 图
- 交易字段
- 物流字段
- 件重尺

字段来源建议：

| 字段 | 推荐来源 |
| --- | --- |
| 标题 | 标题工作流 |
| 普通属性 | 公司商品事实 + 1688 实时 Schema |
| 销售属性 | 公司商品事实 + 聚水潭 SKU |
| SKU 组合 | 聚水潭优先 |
| SKU 价格 | 聚水潭 |
| SKU 库存 | 聚水潭实时接口 |
| 商家编码 | 聚水潭或公司编码规则 |
| 重量/长宽高 | 聚水潭优先，缺失时用公司品类默认表 |
| 发货地址 | 1688 地址接口 + 店铺默认规则 |
| 运费模板 | 1688 运费模板接口 + 店铺默认规则 |
| 供货方式/网上订购/报价方式/库存扣减/上架时间 | 店铺默认规则 + 1688 Schema 合法选项 |
| SKU 图绑定 | 图片工作流结果 + 属性工作流语义绑定 |

## 6. publish_payload.json 的定位

`publish_payload.json` 是最终发布参数。

它由 `prepare-payload` 自动生成：

```text
product_draft.yaml
  ↓
读取草稿
  ↓
上传图片到 1688 相册
  ↓
调用 getSubSchema 刷新动态 Schema
  ↓
按最终 Schema 组装发布参数
  ↓
生成 publish_payload.json
```

它不应该被人工填写，也不应该由属性工作流直接输出。

如果 1688 发布接口报字段错误，应回头修改：

- `attributes.yaml` 的普通属性/销售属性
- `product_draft.yaml` 的 SKU、交易、物流、件重尺、图片绑定
- 或代码中的 payload 映射逻辑

而不是直接手改 `publish_payload.json`。

## 7. 属性工作流建议架构

工作流不一定需要模型。大部分字段应该由规则和接口确定。

建议拆成两段：

第一段：自动填写 `attributes.yaml`

输入：

- 商品 SPU/货号
- 公司商品事实表
- `schema.normalized.json`
- 图片工作流结果中可识别的颜色/款式信息

输出：

- `cat_prop`
- `sale_prop`
- 可选 `sku_table`

第二段：自动填写 `product_draft.yaml`

输入：

- 第一段确定的销售属性
- 聚水潭 SKU 实时数据
- 店铺默认规则
- 1688 地址/运费模板接口结果
- 图片工作流结果

输出：

- SKU 价格
- SKU 库存
- 商家编码
- 交易字段
- 物流字段
- 件重尺
- 销售属性图片绑定

## 8. 数据源分工

建议维护三类资料。

### 公司商品事实表

负责“商品是什么”。

示例：

```yaml
spu_code: HAT-001
品类: 空顶帽
适用人群: 成人
材质: 聚酯纤维
功能:
  - 防晒
  - 遮阳
  - 透气
风格:
  - 清新甜美
颜色:
  - 彩虹渐变
  - 蓝色渐变
  - 紫色渐变
尺码:
  - 均码
```

### 聚水潭实时 SKU 数据

负责“这个 SKU 当前怎么卖”。

示例：

```yaml
sku_code: HAT-001-RAINBOW
颜色: 彩虹渐变
尺码: 均码
价格: 19.9
库存: 99
重量_g: 100
长_cm: 25
宽_cm: 20
高_cm: 15
```

SKU 库存应该在发布前再实时查询一次，避免草稿阶段库存和最终发布库存不一致。

### 店铺默认规则

负责“店铺默认怎么发布”。

示例：

```yaml
帽子类目默认规则:
  供货方式: 现货
  网上订购: 支持
  计量单位: 顶
  报价方式: 按产品规格报价
  库存扣减设置: 支付时扣减
  上架时间: 立即上架
  发货地址匹配: 浙江省 金华市 义乌市
  运费模板匹配: 帽子默认模板
```

1688 接口可以返回“有哪些可用选项”，但不会完整表达“我们公司默认选择哪个策略”。所以店铺默认规则仍然需要维护。

## 9. 关于 getSubSchema 和动态字段

报价方式、供货方式、物流等字段可能触发动态表单变化。

正确流程：

```text
先填基础规则字段
  ↓
调用 getSubSchema
  ↓
拿到变化后的实时 Schema
  ↓
再补动态出现的新字段
  ↓
必要时再次 getSubSchema
  ↓
生成 publish_payload.json
```

举例：

- 如果报价方式是“按产品规格报价”，通常需要 SKU 价格/库存。
- 如果报价方式是“按区间报价”，可能需要区间价格 `priceRange`。

所以报价方式本身可以由店铺默认规则自动填，但报价方式引发的后续字段必须以 `getSubSchema` 返回结果为准。

## 10. 图片和 SKU 图绑定

当前项目已经支持把图片上传到 1688 相册，再把相册 URL 写入发布参数。

但“哪个颜色绑定哪张 SKU 图”的语义关系，需要由属性工作流或图片工作流提供。

正确位置：

```text
图片工作流生成图片
  ↓
属性/图片工作流给出颜色和图片的语义绑定
  ↓
product_draft.yaml 保存绑定关系
  ↓
prepare-payload 上传图片到相册
  ↓
系统用相册 URL 写入 saleProp 的 imgUrl
```

注意：工作流不应该直接输出 1688 相册 URL，因为相册 URL 必须由项目上传后获得。

建议未来工作流输出类似：

```json
{
  "sale_property_image_bindings": [
    {
      "property": "颜色",
      "value": "彩虹渐变",
      "image_key": "sku_1"
    },
    {
      "property": "颜色",
      "value": "蓝色渐变",
      "image_key": "sku_2"
    }
  ]
}
```

## 11. 已解决的重要历史问题

以下问题已经在当前方案中有明确结论：

- 百炼标题工作流曾因外部 JSON 参数错误失败，属于外部工作流问题。
- Coze 图片工作流曾因缓存和等待时间问题失败，后续已按远程任务恢复和更长等待处理。
- `image_urls_id` 必须包含三个字符串计数，否则图片分组不完整。
- 普通属性值必须来自实时 Schema，否则会触发 `CHK_BASIC_ONEOF`。
- 多选属性不能随便拼接，必须符合实时 Schema 的选项。
- 自定义销售属性不能把中文文本直接当 value，应使用负整数 ID。
- 详情页图片不能使用相对 `img/ibank/...`，需要绝对 HTTPS 地址。
- `publish_payload.json` 不应该手动修改。

## 12. 当前已知未完成点

以下内容还需要继续实现或完善：

- 属性填写工作流尚未接入代码。
- 聚水潭 SKU 实时库存、价格、重量尺寸接口尚未接入。
- 1688 发货地址列表接口尚未完整接入。
- 1688 运费模板已有方向，但仍需要根据店铺规则选择真实模板。
- 发布后 `product.get` 校验尚未形成完整闭环。
- SKU 图语义绑定仍需要由属性/图片工作流输出稳定映射。
- 软属性如风格、功能、适用季节，如果公司资料没有维护，可能需要模型辅助判断。

## 13. 给网页版 GPT 的开场提示词

建议在网页版 GPT 中这样开场：

```text
你现在接手一个 1688 自动上架项目。请先阅读我上传的《1688 自动上架项目迁移报告》和《属性填写工作流对接与当前数据流说明》。这两份文档是当前最新结论，优先级高于历史聊天记录。

当前目标是设计/搭建属性填写工作流，用来自动填写 attributes.yaml 和 product_draft.yaml。publish_payload.json 不人工填写，也不由工作流直接修改，它由项目在 prepare-payload 阶段根据实时 Schema、getSubSchema 和图片相册上传结果自动生成。

请始终区分三类来源：
1. 1688 实时 Schema 告诉我们字段可选项和合法值；
2. 公司商品事实表/聚水潭告诉我们商品真实属性、SKU、库存、价格、重量尺寸；
3. 店铺默认规则告诉我们供货方式、报价方式、计量单位、库存扣减、上架时间、发货地址和运费模板选择。

不要直接照搬历史聊天中的旧方案。遇到字段不知道怎么填时，先判断它属于 1688 Schema、公司商品事实、聚水潭实时数据还是店铺默认规则。
```

## 14. 下一步建议

下一步不要先做模型节点。建议先做纯规则版属性工作流：

```text
输入：SPU/货号 + schema.normalized.json + 公司商品事实表 + 聚水潭 SKU + 店铺默认规则
输出：attributes.yaml 补全内容 + product_draft.yaml 补全内容
```

跑通后再加可选模型节点，用来辅助判断风格、功能、图案、适用季节等软属性。模型只做补充判断，不负责库存、价格、重量、运费模板、发货地址这类确定性字段。
