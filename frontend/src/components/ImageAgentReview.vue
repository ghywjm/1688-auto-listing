<script setup>
import { ref, watch } from "vue";
import { api } from "../api/client.js";
const props = defineProps({ taskId: String, pending: Object });
const emit = defineEmits(["changed"]);
const rows = ref([]), error = ref(""), busy = ref(false), unresolved = ref(false);
const base = () => `/api/v2/tasks/${encodeURIComponent(props.taskId)}/image-agent`;
const imageUrl = id => `${base()}/images/${encodeURIComponent(id)}`;
watch(() => props.pending?.interrupt_id, async () => {
  rows.value = [];
  error.value = "";
  try {
    const snapshot = await api.reviewRequest("GET", base());
    unresolved.value = snapshot.has_unresolved_requests;
    rows.value = (props.pending.pending_image_keys || []).map(key => {
      const target = snapshot.targets.find(row => row.image_key === key);
      return { key, target, attempts: (snapshot.attempts[key] || []).filter(row => row.exported_image_id), decision: "", reason: "", stage: "writer", attemptId: null };
    });
  } catch (e) { error.value = api.errorMessage(e); }
}, { immediate: true });
async function submit() {
  if (rows.value.some(row => !row.decision || (row.decision === "reject" && !row.reason.trim()) || (row.decision === "use_attempt" && !row.attemptId))) {
    error.value = "请逐图选择处理方式，并补充返工要求或历史结果";
    return;
  }
  busy.value = true;
  error.value = "";
  try {
    await api.reviewRequest("POST", `${base()}/review`, {
      interrupt_id: props.pending.interrupt_id,
      decision: { reviewer: "上架工作台", items: rows.value.map(row => ({ image_key: row.key, decision: row.decision, reason: row.reason, target: row.stage, attempt_id: row.attemptId })) },
    });
    emit("changed");
  } catch (e) { error.value = api.errorMessage(e); }
  finally { busy.value = false; }
}
</script>
<template>
  <section class="editor-section image-agent-review">
    <h2>确认生成图片</h2>
    <p>逐图确认后继续组装商品。需要调整的图片可填写要求并返工。</p>
    <p v-if="unresolved" role="alert">存在结果未决的生图请求，请先在生图项目核实。</p>
    <p v-if="error" class="notice error" role="alert">{{ error }}</p>
    <form @submit.prevent="submit">
      <fieldset :disabled="busy || unresolved">
        <article v-for="row in rows" :key="row.key" :class="['image-review-row', { 'has-image': row.target?.final_image_id }]">
          <img v-if="row.target?.final_image_id" :src="imageUrl(row.target.final_image_id)" :alt="row.key" />
          <div>
            <h3>{{ row.key.replace(/^main_/, '主图 ').replace(/^detail_/, '详情图 ').replace(/^sku_/, 'SKU 图 ') }}</h3>
            <label>处理方式<select v-model="row.decision" required>
              <option value="" disabled>请选择</option>
              <option v-if="row.target?.status === 'passed' && row.target?.final_image_id" value="approve">通过</option>
              <option value="reject">填写要求并返工</option>
              <option v-if="row.attempts.length" value="use_attempt">选用历史结果</option>
              <option value="drop">放弃此图，稍后手动补全</option>
            </select></label>
            <template v-if="row.decision === 'reject'">
              <label>修改位置<select v-model="row.stage"><option value="writer">图片制作</option><option value="copy">图片文案</option><option v-if="/^(main_|detail_)/.test(row.key)" value="plan">图片规划</option></select></label>
              <label>修改要求<textarea v-model="row.reason" required /></label>
            </template>
            <label v-if="row.decision === 'use_attempt'">历史结果<select v-model="row.attemptId" required><option v-for="attempt in row.attempts" :key="attempt.id" :value="attempt.id">结果 {{ attempt.id }}</option></select>
              <img v-if="row.attemptId" :src="imageUrl(row.attempts.find(attempt => attempt.id === row.attemptId).exported_image_id)" alt="选用的历史图片" />
            </label>
          </div>
        </article>
        <button class="button primary" :disabled="!rows.length" type="submit">{{ busy ? "正在提交…" : "确认图片并继续" }}</button>
      </fieldset>
    </form>
  </section>
</template>
<style scoped>
.image-agent-review fieldset { min-width: 0; border: 0; padding: 0; margin: 0; }
.image-review-row { display: grid; grid-template-columns: 1fr; gap: 24px; padding: 20px 0; border-bottom: 1px solid var(--border, #dce4df); }
.image-review-row.has-image { grid-template-columns: minmax(100px, 200px) 1fr; }
.image-review-row > div { min-width: 0; max-width: 640px; }
.image-review-row img { width: 100%; max-height: 240px; object-fit: contain; }
.image-review-row label { display: block; margin: 12px 0; }
.image-review-row select, .image-review-row textarea { display: block; width: 100%; margin-top: 6px; }
@media (max-width: 600px) { .image-review-row.has-image { grid-template-columns: 1fr; } }
</style>
