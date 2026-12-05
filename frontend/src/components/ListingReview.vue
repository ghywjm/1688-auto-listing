<script setup>
import { computed, ref, toRef, watch } from "vue";
import { api } from "../api/client.js";
import { useListingReview } from "../composables/useListingReview.js";
import MaterialValue from "./MaterialValue.vue";
import ProductImage from "./ProductImage.vue";
import "../assets/styles/review.css";
const props = defineProps({
  taskId: String,
  state: String,
  collecting: Boolean,
});
const emit = defineEmits(["published", "changed", "snapshot"]);
const {
  review,
  product,
  schema,
  busy,
  error,
  dirty,
  confirm,
  ready,
  canPublish,
  root,
  save,
  assemble,
  resolveInputCategory,
  prepare,
  selectCategory,
  publish,
  perform,
  preview,
} = useListingReview(toRef(props, "taskId"));
watch(
  () => review.value?.revision,
  (revision, previous) => {
    if (revision != null && previous != null && revision !== previous)
      emit("changed");
  },
);
const keyword = ref(""),
  categories = ref([]),
  custom = ref(null),
  urlInputs = ref({});
const logistics = ref({ addresses: [], templates: [] });
watch(
  review,
  (value) => {
    if (value) emit("snapshot", value);
  },
  { immediate: true },
);
watch(
  () => review.value?.input_context?.category_intent,
  (name) => {
    if (name && !keyword.value) keyword.value = name;
  },
);
const locked = computed(() =>
  ["PUBLISHING", "PUBLISHED", "PUBLISH_UNKNOWN", "WORKFLOW_STOPPED"].includes(
    props.state,
  ),
);
const errors = computed(() =>
  (review.value?.issues || []).filter((i) => i.severity !== "warning"),
);
const warnings = computed(() =>
  (review.value?.issues || []).filter((i) => i.severity === "warning"),
);
const dynamicFields = computed(() =>
  (schema.value.normalized_schema?.components || []).filter(
    (c) =>
      c.visible &&
      !c.readonly &&
      ![
        "title",
        "catProp",
        "saleProp",
        "skuTable",
        "priceRange",
        "quotationType",
        "totalSales",
        "primaryPicture",
        "primaryVideo",
        "detailVideo",
        "image",
        "images",
        "description",
        "officialLogistics",
        "cbuSendAddress",
        "freight",
      ].includes(c.component_id) &&
      !/image|video|description|logistics|block|message|plugin|nav|button/i.test(
        c.ui_type,
      ) &&
      (c.required || "value" in c.rules || Array.isArray(c.rules.dataSource)),
  ),
);
const groupLabels = {
  main_images: "主图",
  detail_images: "详情图",
  sku_images: "SKU 图",
};
function fieldErrors(field) {
  return [
    ...new Set(
      errors.value
        .filter(
          (issue) =>
            issue.field === field || issue.field.startsWith(field + "."),
        )
        .map((issue) => issue.message),
    ),
  ];
}
function continueReview() {
  if (busy.value || locked.value) return;
  if (ready.value && canPublish.value)
    return confirm.value ? submitPublish() : undefined;
  return ready.value ? prepare() : assemble();
}
function updateAttribute(field, value) {
  field.value = value;
  field.text = Array.isArray(value)
    ? value
        .map((v) => field.options.find((o) => o.value === v)?.text || String(v))
        .join(",")
    : field.options.find((o) => o.value === value)?.text ||
      (value == null ? null : String(value));
}
async function search() {
  await perform(async () => {
    categories.value = await api.reviewRequest(
      "GET",
      root() + "/categories?keyword=" + encodeURIComponent(keyword.value),
    );
  });
}
function addSaleValue(prop, value, text) {
  if (
    value == null ||
    value === "" ||
    prop.values.some((v) => v.value === value)
  )
    return;
  prop.values.push({
    value,
    text:
      text ||
      prop.options.find((o) => o.value === value)?.text ||
      String(value),
    image_url: null,
  });
}
function addSku(saleValues = {}) {
  product.value.skus.push({
    combination_key: "manual-" + crypto.randomUUID(),
    sale_values: saleValues,
    price: null,
    stock: null,
    sku_code: "",
    sku_id: "",
    style_code: "",
    image_binding_key: "",
    image_url: null,
    weight_g: null,
    length_cm: null,
    width_cm: null,
    height_cm: null,
  });
}
function generateSkus() {
  let combinations = [{}];
  for (const prop of Object.values(product.value.sale_properties)) {
    if (!prop.values.length) continue;
    if (combinations.length * prop.values.length > 500) {
      error.value = "规格组合超过 500 条，请减少规格值";
      return;
    }
    combinations = combinations.flatMap((combo) =>
      prop.values.map((value) => ({ ...combo, [prop.name]: value.value })),
    );
  }
  for (const combination of combinations) {
    if (
      !product.value.skus.some(
        (s) =>
          JSON.stringify(Object.entries(s.sale_values).sort()) ===
          JSON.stringify(Object.entries(combination).sort()),
      )
    )
      addSku(combination);
  }
}
async function upload(event, group) {
  const files = [...event.target.files];
  event.target.value = "";
  await perform(async () => {
    for (const file of files) {
      const form = new FormData();
      form.append("file", file);
      const result = await api.reviewRequest(
        "POST",
        root() + "/media",
        form,
        120000,
      );
      product.value.images[group].push(result.url);
    }
  });
}
function addUrl(group) {
  const value = urlInputs.value[group]?.trim();
  if (!/^https?:\/\//i.test(value || "")) {
    error.value = "请输入有效的图片地址";
    return;
  }
  product.value.images[group].push(value);
  urlInputs.value[group] = "";
}
function removeImage(group, index) {
  const [url] = product.value.images[group].splice(index, 1);
  if (
    group === "sku_images" &&
    !product.value.images.sku_images.includes(url)
  ) {
    product.value.skus.forEach((s) => {
      if (s.image_url === url) s.image_url = null;
    });
    Object.values(product.value.sale_properties).forEach((p) =>
      p.values.forEach((v) => {
        if (v.image_url === url) v.image_url = null;
      }),
    );
  }
}
function moveImage(group, index, delta) {
  const list = product.value.images[group],
    target = index + delta;
  if (target < 0 || target >= list.length) return;
  [list[index], list[target]] = [list[target], list[index]];
}
function setTerm(id, value) {
  product.value.trade[id] = value;
  delete product.value.logistics[id];
}
function setVideo(kind, value) {
  product.value.videos[kind + "_video_url"] = value.trim() || null;
  product.value.videos[kind + "_video_local_path"] = null;
}
function updateDetail(content) {
  product.value.intelligent_detail.page_content = content;
  product.value.intelligent_detail.status = content.trim()
    ? "completed"
    : "pending";
  product.value.intelligent_detail.last_updated = new Date().toISOString();
}
function defaults() {
  for (const component of dynamicFields.value) {
    if (
      product.value.trade[component.component_id] == null &&
      product.value.logistics[component.component_id] == null &&
      component.rules.value != null
    )
      setTerm(component.component_id, structuredClone(component.rules.value));
  }
}
async function queryCustomization() {
  await perform(async () => {
    custom.value = await api.reviewRequest("GET", root() + "/customization");
  });
}
async function queryLogistics() {
  await perform(async () => {
    const address =
      product.value.trade.cbuSendAddress ??
      product.value.logistics.cbuSendAddress;
    const id = typeof address === "object" ? address?.value : address;
    logistics.value = await api.reviewRequest(
      "GET",
      root() +
        "/logistics" +
        (id ? "?address_id=" + encodeURIComponent(id) : ""),
    );
  });
}
function setCustomization(prop, value, enabled) {
  const current = product.value.customization || {
    enabled: true,
    selections: [],
    snapshot_id: custom.value.snapshot_id,
  };
  let selection = current.selections.find((s) => s.prop_id === prop);
  if (!selection) {
    selection = { prop_id: prop, value_ids: [] };
    current.selections.push(selection);
  }
  selection.value_ids = enabled
    ? [...new Set([...selection.value_ids, value])]
    : selection.value_ids.filter((v) => v !== value);
  current.selections = current.selections.filter((s) => s.value_ids.length);
  current.enabled = current.selections.length > 0;
  current.snapshot_id = custom.value.snapshot_id;
  product.value.customization = current;
}
async function submitPublish() {
  const result = await publish();
  emit("changed");
  if (result) emit("published", result);
}
</script>
<template>
  <form
    v-if="review && product && !collecting"
    id="listing-review"
    class="listing-review"
    novalidate
    @submit.prevent="continueReview"
  >
    <header class="review-heading">
      <h2>商品信息</h2>
    </header>
    <fieldset :disabled="busy || locked" class="review-fields">
      <div class="review-pane review-basic">
        <div class="review-category-line">
          <span>发布类目</span>
          <strong>{{
            product.category?.name ||
            review.input_context?.category_intent ||
            "未填写"
          }}</strong>
          <details class="review-category-change">
            <summary>更改</summary>
            <div class="review-search">
              <input
                v-model="keyword"
                aria-label="搜索类目"
                placeholder="类目名称"
                @keydown.enter.prevent="search"
              />
              <button
                type="button"
                class="button secondary"
                :disabled="!keyword.trim()"
                @click="search"
              >
                <UiIcon name="Search" :size="16" />查询类目
              </button>
            </div>
            <div v-if="categories.length" class="review-category-results">
              <button
                v-for="category in categories"
                :key="category.category_id"
                type="button"
                @click="selectCategory(category.category_id)"
              >
                {{ category.name }}<UiIcon name="ChevronRight" :size="14" />
              </button>
            </div>
          </details>
          <small v-if="fieldErrors('category').length" class="review-field-note"
            >官方类目待确认</small
          >
        </div>
        <label class="review-field"
          ><span>商品标题 <b>*</b></span
          ><textarea
            v-model="product.selected_title"
            rows="2"
            aria-label="商品标题"
            :aria-invalid="!!fieldErrors('selected_title').length"
          />
          <small
            v-for="message in fieldErrors('selected_title')"
            :key="message"
            class="review-field-error"
            >{{ message }}</small
          >
        </label>
        <select
          v-if="product.title_candidates.length"
          class="review-title-candidates"
          aria-label="已有标题候选"
          @change="
            $event.target.value &&
            (product.selected_title = $event.target.value)
          "
        >
          <option value="">选择其他候选标题</option>
          <option
            v-for="title in product.title_candidates"
            :key="title"
            :value="title"
          >
            {{ title }}
          </option>
        </select>
        <div class="review-section-title">
          <h3>商品属性</h3>
          <button
            v-if="!product.category"
            type="button"
            class="button secondary"
            @click="resolveInputCategory"
          >
            <UiIcon name="RefreshCw" :size="14" />读取类目属性
          </button>
        </div>
        <div class="review-grid">
          <label
            v-for="attribute in product.attributes"
            :key="attribute.name"
            class="review-field"
            ><span
              >{{ attribute.label }} <b v-if="attribute.required">*</b></span
            ><MaterialValue
              :model-value="attribute.value"
              :field="attribute"
              :label="attribute.label"
              @update:model-value="updateAttribute(attribute, $event)"
            />
            <small
              v-for="message in fieldErrors('attributes.' + attribute.name)"
              :key="message"
              class="review-field-error"
              >{{ message }}</small
            >
          </label>
        </div>
        <p v-if="!Object.keys(product.attributes).length" class="review-muted">
          {{
            product.category ? "当前类目暂无普通属性" : "类目属性暂未读取成功"
          }}
        </p>
      </div>
      <div class="review-pane" id="review-skus">
        <div class="review-section-title">
          <h3>规格与库存</h3>
          <button
            v-if="Object.keys(product.sale_properties).length"
            class="button secondary"
            type="button"
            @click="generateSkus"
          >
            <UiIcon name="Grid2X2" :size="15" />补充规格组合
          </button>
        </div>
        <p
          v-if="
            !Object.keys(product.sale_properties).length &&
            review.input_context?.sku_colors?.length
          "
          class="review-muted"
        >
          商品颜色：{{ review.input_context.sku_colors.join("、") }}
        </p>
        <div
          v-for="prop in product.sale_properties"
          :key="prop.name"
          class="review-sale"
        >
          <label>{{ prop.label }} <b v-if="prop.required">*</b></label>
          <div class="review-sale-values">
            <span
              v-for="(value, index) in prop.values"
              :key="JSON.stringify(value.value)"
              >{{ value.text
              }}<button
                type="button"
                :title="'移除' + value.text"
                @click="prop.values.splice(index, 1)"
              >
                <UiIcon name="X" :size="14" /></button
            ></span>
          </div>
          <select
            v-if="prop.options.length"
            aria-label="添加规格值"
            @change="
              addSaleValue(prop, JSON.parse($event.target.value));
              $event.target.value = '';
            "
          >
            <option value="">添加规格值</option>
            <option
              v-for="option in prop.options"
              :key="JSON.stringify(option.value)"
              :value="JSON.stringify(option.value)"
            >
              {{ option.text }}
            </option></select
          ><input
            v-if="!prop.options.length || prop.customizable"
            placeholder="自定义规格值"
            :aria-label="prop.label + '自定义值'"
            @keydown.enter.prevent="
              addSaleValue(prop, $event.target.value.trim());
              $event.target.value = '';
            "
          />
        </div>
        <label class="review-field review-pricing"
          ><span>报价方式</span
          ><select v-model="product.pricing.mode">
            <option value="specification">按规格报价</option>
            <option value="quantity">按数量报价</option>
          </select></label
        >
        <div v-if="product.pricing.mode === 'quantity'" class="review-ranges">
          <div
            v-for="(range, index) in product.pricing.quantity_ranges"
            :key="index"
          >
            <label
              >起订量<input
                v-model.number="range.begin_amount"
                type="number"
                min="1" /></label
            ><label
              >单价<input
                v-model="range.unit_price"
                type="number"
                min="0.01"
                step="0.01" /></label
            ><button
              type="button"
              title="删除价格阶梯"
              @click="product.pricing.quantity_ranges.splice(index, 1)"
            >
              <UiIcon name="Trash2" :size="16" />
            </button>
          </div>
          <button
            type="button"
            class="button secondary"
            @click="
              product.pricing.quantity_ranges.push({
                begin_amount: 1,
                unit_price: '0',
              })
            "
          >
            <UiIcon name="Plus" :size="15" />添加价格阶梯
          </button>
        </div>
        <div class="review-table-wrap">
          <table class="review-sku-table">
            <thead>
              <tr>
                <th>商家编码</th>
                <th v-for="prop in product.sale_properties" :key="prop.name">
                  {{ prop.label }}
                </th>
                <th>价格</th>
                <th>库存</th>
                <th>SKU 图</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="(sku, index) in product.skus"
                :key="sku.combination_key"
              >
                <td data-label="商家编码">
                  <input
                    v-model="sku.sku_code"
                    :aria-label="`第${index + 1}行商家编码`"
                  />
                  <small
                    v-for="message in fieldErrors('skus.' + index)"
                    :key="message"
                    class="review-field-error"
                    >{{ message }}</small
                  >
                </td>
                <td
                  v-for="prop in product.sale_properties"
                  :key="prop.name"
                  :data-label="prop.label"
                >
                  <select
                    v-model="sku.sale_values[prop.name]"
                    :aria-label="prop.label"
                  >
                    <option :value="undefined">未选择</option>
                    <option
                      v-for="value in prop.values"
                      :key="JSON.stringify(value.value)"
                      :value="value.value"
                    >
                      {{ value.text }}
                    </option>
                  </select>
                </td>
                <td data-label="价格">
                  <input
                    v-model="sku.price"
                    type="number"
                    min="0.01"
                    step="0.01"
                    aria-label="SKU 价格"
                  />
                </td>
                <td data-label="库存">
                  <input
                    v-model.number="sku.stock"
                    type="number"
                    min="0"
                    step="1"
                    aria-label="SKU 库存"
                  />
                </td>
                <td data-label="SKU 图">
                  <select v-model="sku.image_url" aria-label="SKU 关联图片">
                    <option :value="null">无</option>
                    <option
                      v-for="(url, pos) in product.images.sku_images"
                      :key="url"
                      :value="url"
                    >
                      SKU 图 {{ pos + 1 }}
                    </option>
                  </select>
                </td>
                <td class="review-sku-delete">
                  <button
                    type="button"
                    title="删除 SKU"
                    @click="product.skus.splice(index, 1)"
                  >
                    <UiIcon name="Trash2" :size="16" />
                  </button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <button type="button" class="button secondary" @click="addSku()">
          <UiIcon name="Plus" :size="16" />添加 SKU
        </button>
        <p
          v-if="errors.some((issue) => issue.field === 'skus')"
          class="review-field-error"
        >
          {{ fieldErrors("skus")[0] }}
        </p>
        <p
          v-for="message in fieldErrors('sale_properties')"
          :key="message"
          class="review-field-error"
        >
          {{ message }}
        </p>
        <p
          v-for="message in fieldErrors('pricing')"
          :key="message"
          class="review-field-error"
        >
          {{ message }}
        </p>
        <details v-if="product.skus.length" class="review-optional">
          <summary>包装尺寸与重量</summary>
          <div
            v-for="(sku, index) in product.skus"
            :key="sku.combination_key"
            class="review-package"
          >
            <strong>{{ sku.sku_code || "SKU " + (index + 1) }}</strong>
            <label
              v-for="(label, field) in {
                weight_g: '重量 g',
                length_cm: '长 cm',
                width_cm: '宽 cm',
                height_cm: '高 cm',
              }"
              :key="field"
              class="review-field"
            >
              <span>{{ label }}</span>
              <input
                v-model.number="sku[field]"
                type="number"
                min="0.001"
                step="0.001"
                :aria-label="`第${index + 1}行${label}`"
              />
            </label>
          </div>
        </details>
      </div>
      <div class="review-pane" id="review-images">
        <div class="review-section-title"><h3>商品图片</h3></div>
        <div
          v-for="(label, group) in groupLabels"
          :key="group"
          class="review-image-section"
        >
          <div class="review-section-title">
            <h4>
              {{ label }} <small>{{ product.images[group].length }}</small>
            </h4>
            <label class="button secondary review-upload"
              ><UiIcon name="Upload" :size="15" />上传图片<input
                type="file"
                accept="image/jpeg,image/png,image/webp"
                multiple
                @change="upload($event, group)"
            /></label>
          </div>
          <p
            v-for="message in fieldErrors('images.' + group)"
            :key="message"
            class="review-field-error"
          >
            {{ message }}
          </p>
          <div class="review-image-grid">
            <figure
              v-for="(url, index) in product.images[group]"
              :key="url + index"
            >
              <div class="review-image">
                <ProductImage :src="preview(url)" :alt="label + (index + 1)" />
              </div>
              <figcaption>
                <span>{{ index + 1 }}</span
                ><button
                  type="button"
                  title="向前移动"
                  :disabled="index === 0"
                  @click="moveImage(group, index, -1)"
                >
                  <UiIcon name="ArrowLeft" :size="14" /></button
                ><button
                  type="button"
                  title="向后移动"
                  :disabled="index === product.images[group].length - 1"
                  @click="moveImage(group, index, 1)"
                >
                  <UiIcon name="ArrowRight" :size="14" /></button
                ><button
                  type="button"
                  title="删除图片"
                  @click="removeImage(group, index)"
                >
                  <UiIcon name="Trash2" :size="14" />
                </button>
              </figcaption>
            </figure>
          </div>
          <details class="review-image-url">
            <summary>使用图片地址</summary>
            <div class="review-search">
              <input
                v-model="urlInputs[group]"
                type="url"
                :aria-label="label + '地址'"
                placeholder="图片地址"
                @keydown.enter.prevent="addUrl(group)"
              /><button
                type="button"
                class="button secondary"
                @click="addUrl(group)"
              >
                <UiIcon name="Plus" :size="15" />添加图片
              </button>
            </div>
          </details>
        </div>
      </div>
      <div v-if="product.intelligent_detail" class="review-pane">
        <div class="review-section-title"><h3>详情内容</h3></div>
        <label class="review-field review-pricing">
          <span>详情呈现方式</span>
          <select v-model="product.intelligent_detail.render_mode">
            <option value="intelligent">智能详情</option>
            <option value="traditional_images">详情图片</option>
          </select>
        </label>
        <template
          v-if="product.intelligent_detail.render_mode === 'intelligent'"
        >
          <iframe
            v-if="product.intelligent_detail.page_content"
            class="review-detail-preview"
            title="商品详情预览"
            sandbox=""
            referrerpolicy="no-referrer"
            :srcdoc="product.intelligent_detail.page_content"
          />
          <details>
            <summary>编辑详情内容</summary>
            <label class="review-field">
              <span>详情 HTML</span>
              <textarea
                rows="10"
                :value="product.intelligent_detail.page_content"
                @input="updateDetail($event.target.value)"
              />
            </label>
          </details>
        </template>
      </div>
      <div class="review-pane" id="review-logistics">
        <div class="review-section-title">
          <h3>交易与物流</h3>
          <div class="toolbar">
            <button
              type="button"
              class="button secondary"
              :disabled="!product.category"
              @click="queryLogistics"
            >
              <UiIcon name="RefreshCw" :size="15" />查询物流选项</button
            ><button type="button" class="button secondary" @click="defaults">
              采用类目默认值
            </button>
          </div>
        </div>
        <div class="review-grid">
          <label class="review-field"
            ><span>发货地址</span
            ><select
              :value="
                (
                  product.trade.cbuSendAddress ??
                  product.logistics.cbuSendAddress
                )?.value
              "
              @change="
                setTerm('cbuSendAddress', {
                  value: Number($event.target.value),
                });
                queryLogistics();
              "
            >
              <option value="">请选择</option>
              <option
                v-for="address in logistics.addresses"
                :key="address.id"
                :value="address.id"
              >
                {{ address.label }}
              </option>
              <option
                v-if="
                  !logistics.addresses.length &&
                  (
                    product.trade.cbuSendAddress ??
                    product.logistics.cbuSendAddress
                  )?.value
                "
                :value="
                  (
                    product.trade.cbuSendAddress ??
                    product.logistics.cbuSendAddress
                  ).value
                "
              >
                已选地址
                {{
                  (
                    product.trade.cbuSendAddress ??
                    product.logistics.cbuSendAddress
                  ).value
                }}
              </option>
            </select></label
          ><label class="review-field"
            ><span>运费模板</span
            ><select
              :value="
                (product.trade.freight ?? product.logistics.freight)?.freightId
              "
              @change="
                setTerm('freight', {
                  freightType: 'T',
                  freightId: Number($event.target.value),
                })
              "
            >
              <option value="">请选择</option>
              <option
                v-for="template in logistics.templates"
                :key="template.id"
                :value="template.id"
              >
                {{ template.name }}
              </option>
              <option
                v-if="
                  !logistics.templates.length &&
                  (product.trade.freight ?? product.logistics.freight)
                    ?.freightId != null
                "
                :value="
                  (product.trade.freight ?? product.logistics.freight).freightId
                "
              >
                已选模板
                {{
                  (product.trade.freight ?? product.logistics.freight).freightId
                }}
              </option>
            </select></label
          >
        </div>
        <div class="review-grid">
          <label
            v-for="component in dynamicFields"
            :key="component.component_id"
            class="review-field"
            ><span
              >{{ component.label }} <b v-if="component.required">*</b></span
            ><MaterialValue
              :model-value="
                product.trade[component.component_id] ??
                product.logistics[component.component_id]
              "
              :field="component.rules"
              :label="component.label"
              @update:model-value="setTerm(component.component_id, $event)"
          /></label>
        </div>
        <p v-if="!dynamicFields.length" class="review-muted">
          当前尚无可用的类目交易规则
        </p>
        <p
          v-for="message in [
            ...fieldErrors('logistics'),
            ...fieldErrors('trade'),
          ]"
          :key="message"
          class="review-field-error"
        >
          {{ message }}
        </p>
      </div>
      <details class="review-pane review-optional">
        <summary>视频与定制</summary>
        <div class="review-optional-body">
          <h3>商品视频</h3>
          <div class="review-grid">
            <div
              v-for="(label, kind) in { main: '主图', intro: '介绍' }"
              :key="kind"
            >
              <label class="review-field">
                <span>{{ label }}视频地址</span>
                <input
                  :value="product.videos[kind + '_video_url']"
                  type="url"
                  @input="setVideo(kind, $event.target.value)"
                />
              </label>
              <div
                v-if="product.videos[kind + '_video_local_path']"
                class="review-section-title"
              >
                <span class="review-muted"
                  >已有{{ label }}视频：{{
                    product.videos[kind + "_video_local_path"].split("/").pop()
                  }}</span
                >
                <button
                  class="button secondary"
                  type="button"
                  :title="'删除' + label + '视频'"
                  @click="setVideo(kind, '')"
                >
                  <UiIcon name="Trash2" :size="16" />
                </button>
              </div>
            </div>
          </div>
          <div class="review-section-title">
            <h3>定制服务</h3>
            <button
              class="button secondary"
              type="button"
              :disabled="!product.category"
              @click="queryCustomization"
            >
              <UiIcon name="RefreshCw" :size="15" />查询可用服务
            </button>
          </div>
          <label class="review-check"
            ><input
              type="checkbox"
              :checked="product.customization?.enabled"
              @change="
                product.customization = $event.target.checked
                  ? {
                      enabled: true,
                      snapshot_id: custom?.snapshot_id || '',
                      selections: [],
                    }
                  : { enabled: false, snapshot_id: '', selections: [] }
              "
            />提供定制服务</label
          >
          <div v-if="custom">
            <div
              v-for="prop in custom.services"
              :key="prop.prop_id"
              class="review-sale"
            >
              <strong>{{ prop.name }}</strong>
              <div class="review-options">
                <label v-for="value in prop.values" :key="value.value_id"
                  ><input
                    type="checkbox"
                    :checked="
                      product.customization?.selections?.some(
                        (s) =>
                          s.prop_id === prop.prop_id &&
                          s.value_ids.includes(value.value_id),
                      )
                    "
                    @change="
                      setCustomization(
                        prop.prop_id,
                        value.value_id,
                        $event.target.checked,
                      )
                    "
                  />{{ value.name }}</label
                >
              </div>
            </div>
          </div>
          <details v-if="product.customization?.selections?.length && !custom">
            <summary>已有定制选择</summary>
            <p
              v-for="selection in product.customization.selections"
              :key="selection.prop_id"
            >
              {{ selection.prop_id }}：{{ selection.value_ids.join("、") }}
            </p>
          </details>
          <p
            v-for="message in [
              ...fieldErrors('videos'),
              ...fieldErrors('customization'),
            ]"
            :key="message"
            class="review-field-error"
          >
            {{ message }}
          </p>
        </div>
      </details>
    </fieldset>
    <div v-if="error" class="notice error" role="alert">{{ error }}</div>
    <p
      v-for="message in [
        ...fieldErrors('preparation'),
        ...fieldErrors('assets'),
      ]"
      :key="message"
      class="review-field-error"
      role="alert"
    >
      {{ message }}
    </p>
    <footer class="review-footer">
      <div>
        <span class="review-muted">{{
          dirty ? "有未保存修改" : "已保存"
        }}</span>
        <span v-if="ready">当前版本已通过发布准备</span>
        <span v-if="review.publish_policy === 'DRAFT_ONLY'">仅生成草稿</span>
        <label v-else-if="canPublish && !locked" class="review-check"
          ><input
            v-model="confirm"
            type="checkbox"
            :disabled="busy"
          />我已审阅当前版本的商品资料</label
        >
      </div>
      <div class="toolbar">
        <button
          type="button"
          class="button secondary"
          :disabled="busy || locked || !dirty"
          @click="save"
        >
          <UiIcon name="Save" :size="16" />保存资料
        </button>
        <button
          type="submit"
          class="button primary"
          :disabled="busy || locked || (canPublish && !confirm)"
        >
          <UiIcon
            :name="busy ? 'LoaderCircle' : canPublish ? 'Send' : 'ArrowRight'"
            :size="16"
            :class="{ spin: busy }"
          />
          {{
            busy
              ? "正在处理"
              : canPublish
                ? "确认发布当前版本"
                : ready
                  ? "重新校验"
                  : "保存并继续"
          }}
        </button>
      </div>
    </footer>
    <details class="review-evidence">
      <summary>运行与校验详情</summary>
      <p class="review-muted">资料版本 {{ review.revision }}</p>
      <div v-if="!product.category && review.category_resolution?.detail">
        <strong>类目接口</strong>
        <p>{{ review.category_resolution.detail }}</p>
      </div>
      <div v-for="(message, name) in review.failures" :key="name">
        <strong>{{
          {
            title: "标题处理",
            attributes: "属性处理",
            images: "商品图片",
            workflow: "流程异常",
            assembly: "草稿组装",
            preparation: "发布准备",
          }[name] || name
        }}</strong>
        <p>{{ message }}</p>
      </div>
      <div v-if="errors.length">
        <strong>待补全或修正</strong>
        <p v-for="issue in errors" :key="issue.field + issue.message">
          {{ issue.message }}
        </p>
      </div>
      <div v-if="warnings.length">
        <strong>生成建议</strong>
        <p v-for="issue in warnings" :key="issue.message">
          {{ issue.message }}
        </p>
      </div>
      <div v-for="(value, name) in review.candidates" :key="name">
        <strong>{{
          { title: "标题", attributes: "属性", images: "图片" }[name] || name
        }}</strong>
        <pre>{{ JSON.stringify(value, null, 2) }}</pre>
      </div>
    </details>
  </form>
</template>
