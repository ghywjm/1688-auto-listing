<script setup>
import { computed } from "vue";
const props = defineProps({
  form: { type: Object, required: true },
  assets: { type: Array, default: () => [] },
  disabled: Boolean,
  colors: { type: String, default: "" },
});
const productAssets = computed(() => props.assets.filter((a) => a.slot === "main"));
const detailAssets = computed(() => props.assets.filter((a) => a.slot === "detail_image"));
const skuAssets = computed(() => props.assets.filter((a) => a.slot === "sku"));
const references = computed(() => props.assets.filter((a) =>
  [...props.form.product_asset_ids, ...props.form.detail_asset_ids].includes(a.asset_id)));
function add(name = "") {
  props.form.variants.push({ client_variant_id: crypto.randomUUID(), color_name: name,
    image_asset_id: "", reference_asset_id: "", is_main: !props.form.variants.length });
}
function useColors() {
  for (const name of props.colors.split(/[,，、;；\n]+/).map((s) => s.trim()).filter(Boolean)) {
    if (!props.form.variants.some((v) => v.color_name === name)) add(name);
  }
}
function main(variant) {
  for (const v of props.form.variants) v.is_main = v === variant;
}
</script>
<template>
  <fieldset class="image-input" :disabled="disabled">
    <label class="image-toggle"><input type="checkbox" v-model="form.enabled" />使用生图服务制作商品图片</label>
    <template v-if="form.enabled">
      <p class="field-note">这里选择原始素材与用途。生成图片将在工作台审核，审核完成后再整理商品资料。</p>
      <div class="image-input-grid">
        <div>
          <h3>商品原图 · 1–6 张</h3>
          <label v-for="asset in productAssets" :key="asset.asset_id" class="image-choice">
            <input type="checkbox" :value="asset.asset_id" v-model="form.product_asset_ids" />{{ asset.original_name }}
          </label>
          <p v-if="!productAssets.length" class="field-note">请先在上方上传商品原图。</p>
        </div>
        <div>
          <h3>细节原图 · 可选</h3>
          <label v-for="asset in detailAssets" :key="asset.asset_id" class="image-choice">
            <input type="checkbox" :value="asset.asset_id" v-model="form.detail_asset_ids" />{{ asset.original_name }}
          </label>
        </div>
        <label>正面图<select v-model="form.front_asset_id" aria-label="正面图">
          <option value="">请选择</option>
          <option v-for="asset in productAssets.filter((a) => form.product_asset_ids.includes(a.asset_id))" :key="asset.asset_id" :value="asset.asset_id">{{ asset.original_name }}</option>
        </select></label>
        <label>AI 挖掘依据<select v-model="form.ai_mine_asset_id" aria-label="AI 挖掘依据">
          <option value="">沿用正面图</option>
          <option v-for="asset in references" :key="asset.asset_id" :value="asset.asset_id">{{ asset.original_name }}</option>
        </select></label>
      </div>
      <div class="toolbar image-input-toolbar">
        <h3>视觉规格</h3>
        <button type="button" class="button secondary" @click="useColors">从 SKU 颜色添加</button>
        <button type="button" class="button secondary" @click="add()">添加规格</button>
      </div>
      <div v-for="(variant, index) in form.variants" :key="variant.client_variant_id" class="image-variant">
        <label class="image-choice"><input type="radio" :checked="variant.is_main" @change="main(variant)" />主规格</label>
        <label>规格名称<input v-model="variant.color_name" placeholder="例如：黑色" aria-label="规格名称" /></label>
        <label>独立规格原图<select v-model="variant.image_asset_id" aria-label="独立规格原图">
          <option value="">引用商品／细节原图</option>
          <option v-for="asset in skuAssets" :key="asset.asset_id" :value="asset.asset_id">{{ asset.original_name }}</option>
        </select></label>
        <label v-if="!variant.image_asset_id">同规格依据<select v-model="variant.reference_asset_id" aria-label="同规格依据">
          <option value="">{{ variant.is_main ? "沿用正面图" : "请选择同规格原图" }}</option>
          <option v-for="asset in references" :key="asset.asset_id" :value="asset.asset_id">{{ asset.original_name }}</option>
        </select></label>
        <button type="button" class="button secondary" @click="form.variants.splice(index, 1)">删除规格</button>
      </div>
      <details>
        <summary>商品参数与宣称边界 · 可选</summary>
        <div class="image-input-grid">
          <label>已确认商品参数<textarea v-model="form.paramsText" rows="3" placeholder="每行一项，例如：材质=纯棉" /></label>
          <label>已确认供货定位<textarea v-model="form.businessText" rows="3" placeholder="每行一项，例如：支持批发" /></label>
          <label>包装说明<textarea v-model="form.packagingText" rows="2" /></label>
          <label>禁止宣称<textarea v-model="form.forbiddenText" rows="2" /></label>
          <label>尚未确认的事实<textarea v-model="form.unknownText" rows="2" /></label>
        </div>
      </details>
    </template>
  </fieldset>
</template>
<style scoped>
.image-input { border: 0; padding: 0; min-width: 0; }
.image-toggle, .image-choice { display: flex; align-items: center; gap: 8px; margin: 8px 0; }
.image-input input[type="checkbox"], .image-input input[type="radio"] { width: auto; margin: 0; }
.image-input-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; margin: 16px 0; }
.image-input h3 { font-size: 14px; margin: 8px 0; }
.image-input label:not(.image-choice):not(.image-toggle) { display: grid; gap: 6px; font-size: 13px; }
.image-variant { display: grid; grid-template-columns: auto 1fr 1fr 1fr auto; gap: 12px; align-items: end; padding: 16px 0; border-top: 1px solid var(--border, #ddd); }
.image-input-toolbar { flex-wrap: wrap; margin-top: 20px; }
.image-input-toolbar h3 { margin-right: auto; }
@media (max-width: 800px) { .image-variant, .image-input-grid { grid-template-columns: 1fr; } }
</style>
