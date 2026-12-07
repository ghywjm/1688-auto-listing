<script setup>
import { computed, onActivated, onBeforeUnmount, onDeactivated, onMounted, reactive, ref, watch } from "vue";
import { api } from "../api/client.js";
import { imageGenerationForm, buildImageGenerationInput } from "../utils/imageGenerationInput.js";
import ImageGenerationInput from "./ImageGenerationInput.vue";
const props = defineProps({ taskId: String, sessionId: String, state: String, productName: String, colors: String });
const emit = defineEmits(["changed"]);
const generations = ref([]), selected = ref(null), review = ref(null), product = ref(null);
const error = ref(""), busy = ref(false), decisions = reactive({}), bindings = reactive({});
const creation = reactive(imageGenerationForm());
const assets = ref([]), showCreate = ref(false), replayConsent = ref(false);
const creationRevision = ref(null);
const command = ref(null);
let timer, loading = false, active = true, bindingRevision = null;
const generation = computed(() => generations.value.find((g) => g.generation_revision === selected.value) ||
  generations.value.find((g) => g.selected));
const locked = computed(() => ["PUBLISHING", "PUBLISHED", "PUBLISH_UNKNOWN", "WORKFLOW_STOPPED"].includes(props.state));
const labels = { queued: "已排队", running: "图片制作中", waiting_review: "等待整轮审核",
  blocked: "需要处理", stopping: "正在停止", stopped: "已停止", done: "生图已定稿", failed: "生图失败" };
const pending = computed(() => (review.value?.images || []).filter((i) => i.available_decisions.length));
const rejectedCommands = computed(() => generation.value?.commands.filter((c) => c.status === "rejected") || []);
const canSubmit = computed(() => review.value?.review_token && pending.value.length &&
  pending.value.every((slot) => decisions[slot.image_key]?.decision));
function endpoint(suffix = "", revision = generation.value?.generation_revision) {
  return `/api/v2/tasks/${encodeURIComponent(props.taskId)}/image-generations${revision ? "/" + revision : ""}${suffix}`;
}
function imageUrl(imageId) { return endpoint("/images/" + encodeURIComponent(imageId)); }
function currentImage(slot) {
  const decision = decisions[slot.image_key];
  return slot.history.find((a) => a.attempt_id === Number(decision?.attempt_id))?.image;
}
function initializeReview(value) {
  const same = review.value?.review_token === value.review_token &&
    review.value?.generation_revision === value.generation_revision &&
    JSON.stringify(review.value?.images.map((s) => [s.image_key, s.current_attempt_id, s.history.length])) ===
      JSON.stringify(value.images.map((s) => [s.image_key, s.current_attempt_id, s.history.length]));
  review.value = value;
  if (same) return;
  for (const key of Object.keys(decisions)) delete decisions[key];
  for (const slot of value.images) decisions[slot.image_key] = {
    image_key: slot.image_key, decision: "", attempt_id: slot.current_attempt_id,
    reason: "", target: slot.rework_targets[0] || "writer",
  };
  command.value = null;
}
async function refresh(force = false) {
  if (!props.taskId || loading || (!active && !force)) return;
  loading = true;
  try {
    generations.value = await api.reviewRequest("GET", endpoint("", null));
    if (generation.value) {
      const revision = generation.value.generation_revision;
      if (generation.value.remote) initializeReview(await api.reviewRequest("GET", endpoint("/review", revision)));
      const snapshot = await api.reviewRequest("GET", `/api/v2/tasks/${encodeURIComponent(props.taskId)}/review`);
      product.value = snapshot;
      if (bindingRevision !== revision) {
        for (const key of Object.keys(bindings)) delete bindings[key];
        for (const [id, keys] of Object.entries(generation.value.sku_bindings)) {
          for (const key of keys) bindings[key] = id;
        }
        bindingRevision = revision;
      }
    }
    error.value = "";
  } catch (e) { error.value = e.message; }
  finally { loading = false; }
}
async function perform(action) {
  if (busy.value) return;
  busy.value = true;
  error.value = "";
  try {
    await action();
    emit("changed");
  } catch (e) { error.value = e.message; }
  finally { busy.value = false; }
  await refresh(true);
}
async function send(operation, body) {
  const signature = JSON.stringify([generation.value.generation_revision, operation, body]);
  if (!command.value || command.value.signature !== signature)
    command.value = { signature, command_id: crypto.randomUUID() };
  return api.reviewRequest("POST", endpoint("/" + operation), { ...body, command_id: command.value.command_id });
}
function submitReview() {
  return perform(async () => {
    const items = pending.value.map((slot) => {
      const item = { ...decisions[slot.image_key] };
      item.attempt_id = item.attempt_id == null ? null : Number(item.attempt_id);
      if (item.decision === "reject" && !item.reason.trim()) throw new Error("请填写每张返工图片的修改要求");
      return item;
    });
    await send("review", { expected_run_no: review.value.run_no, review_token: review.value.review_token,
      reviewer: "listing-workbench", items });
  });
}
function resume(replay) {
  return perform(() => send("resume", { expected_run_no: generation.value.remote.run_no,
    allow_uncertain_replay: replay, confirmed_replay: replay && replayConsent.value }));
}
function adopt() {
  return perform(async () => {
    const payload = {};
    for (const sku of product.value?.product?.skus || []) {
      const id = bindings[sku.combination_key];
      if (id) (payload[id] ||= []).push(sku.combination_key);
    }
    await api.reviewRequest("PUT", endpoint("/bindings"), { bindings: payload });
    await api.reviewRequest("POST", endpoint("/adopt"), { expected_revision: product.value.revision });
  });
}
async function openCreate() {
  showCreate.value = !showCreate.value;
  if (!showCreate.value) return;
  creationRevision.value = Math.max(0, ...generations.value.map((g) => g.generation_revision)) + 1;
  if (generation.value) Object.assign(creation, imageGenerationForm(generation.value.input));
  else creation.enabled = true;
  if (props.sessionId) {
    try { assets.value = await api.getAssets(props.sessionId); }
    catch (e) { error.value = e.message; }
  }
}
function create() {
  return perform(async () => {
    const input = buildImageGenerationInput(creation, props.productName || generation.value?.input.product_name || "", assets.value);
    if (!input) throw new Error("请启用图片制作并补齐输入");
    const revision = creationRevision.value;
    await api.reviewRequest("POST", endpoint("", null), { generation_revision: revision, input });
    selected.value = revision;
    showCreate.value = false;
  });
}
function start() {
  active = true;
  clearInterval(timer);
  refresh();
  timer = setInterval(refresh, 5000);
}
onMounted(start);
onActivated(start);
onDeactivated(() => { active = false; clearInterval(timer); });
onBeforeUnmount(() => { active = false; clearInterval(timer); });
watch(() => props.taskId, () => {
  generations.value = []; selected.value = null; review.value = null; product.value = null; bindingRevision = null; refresh();
});
watch(selected, () => { review.value = null; command.value = null; refresh(); });
</script>
<template>
  <section class="image-workspace" aria-labelledby="image-workspace-title">
    <header class="image-workspace-heading">
      <div><h2 id="image-workspace-title">图片制作与审核</h2>
        <p>{{ generation ? labels[generation.remote?.status] || (generation.phase === "stopped" ? "已停止" : generation.phase === "create_failed" ? "创建失败，可人工补图" : "正在准备原始素材") : "可使用独立生图服务，或在商品表单中手动添加图片" }}</p>
      </div>
      <select v-if="generations.length" v-model="selected" aria-label="查看生图版本" :disabled="busy">
        <option :value="null">当前生成版本</option>
        <option v-for="g in generations" :key="g.generation_revision" :value="g.generation_revision">
          第 {{ g.generation_revision }} 版{{ g.selected ? " · 当前" : " · 历史" }}
        </option>
      </select>
      <button class="button secondary" :disabled="busy || locked" @click="openCreate">{{ showCreate ? "收起输入" : "准备新一版图片" }}</button>
    </header>
    <p v-if="error" class="notice error" role="alert">{{ error }}</p>
    <p v-if="generation?.last_error" class="notice" role="status">{{ generation.last_error }}。任务关联已保留。</p>
    <template v-if="generation">
      <p class="field-note" v-if="generation.remote">
        已生成 {{ generation.remote.progress.generated_images }} / {{ generation.remote.progress.total_images }} 张，
        已定稿 {{ generation.remote.progress.finalized_images }} 张
        · {{ { pending: "待交付", downloading: "导入成品中", ready: "成品已导入", adopted: "已采用成品", manual_required: "等待明确采用或人工补齐" }[generation.import_status] }}
      </p>
      <p v-if="generation.remote?.reason" class="notice">{{ generation.remote.reason.message }}</p>
      <p v-for="c in rejectedCommands" :key="c.command_id" class="notice error" role="alert">{{ c.error }}。请重新获取当前图片版本后再决定。</p>
      <p v-if="generation.stop_requested && generation.remote?.status !== 'stopped' && generation.phase !== 'stopped'" class="notice">
        停止请求已保存，等待生图服务确认。在途请求可能继续返回。
      </p>
      <div class="toolbar">
        <button class="button secondary" v-if="generation.remote?.available_actions.includes('stop') || !generation.remote && generation.phase !== 'stopped'" :disabled="busy || locked" @click="perform(() => send('stop', {}))">停止生图</button>
        <button class="button secondary" v-if="generation.remote?.available_actions.includes('resume')" :disabled="busy || locked" @click="resume(false)">恢复原生图任务</button>
        <button class="button secondary" :disabled="busy || locked" @click="perform(() => api.reviewRequest('POST', endpoint('/manual')))">转人工补图并停止生图</button>
      </div>
      <div v-if="generation.remote?.available_actions.includes('resume_with_replay')" class="notice">
        <label><input type="checkbox" v-model="replayConsent" />我确认向同端点再次生成，可能再次计费</label>
        <button class="button secondary" :disabled="busy || locked || !replayConsent" @click="resume(true)">授权重发并恢复</button>
      </div>
      <div class="image-review-grid">
        <article v-for="slot in review?.images || []" :key="slot.image_key" class="image-review-card">
          <header><strong>{{ { main: "主图", detail: "详情图", sku: "规格图" }[slot.role] }} {{ slot.position }}</strong>
            <span>{{ { approved: "质检合格 · 已通过", accepted: "人工选用", dropped: "已放弃", passed: "待审核", need_human: "需人工查看" }[slot.status] || slot.status }}</span>
          </header>
          <a v-if="currentImage(slot)" :href="imageUrl(currentImage(slot).image_id)" target="_blank" rel="noopener">
            <img :src="imageUrl(currentImage(slot).image_id)" alt="生图候选预览" loading="lazy" />
          </a>
          <p v-else class="field-note">此图位尚无可预览图片</p>
          <template v-if="decisions[slot.image_key]">
            <label>查看图片版本<select v-model="decisions[slot.image_key].attempt_id" :disabled="busy">
              <option :value="null">无候选</option>
              <option v-for="a in slot.history.filter((a) => a.image)" :key="a.attempt_id" :value="a.attempt_id">
                版本 {{ a.attempt_id }} · {{ a.qc.passed ? "质检合格" : "需人工查看" }}
              </option>
            </select></label>
            <p class="field-note" v-for="a in slot.history.filter((a) => a.attempt_id === Number(decisions[slot.image_key].attempt_id))" :key="a.attempt_id">
              {{ [a.qc.reason, ...a.qc.findings].filter(Boolean).join("；") }}
            </p>
            <template v-if="slot.available_decisions.length && review.review_token">
              <label>本轮决定<select v-model="decisions[slot.image_key].decision" :disabled="busy || locked">
                <option value="">请选择</option>
                <option v-for="decision in slot.available_decisions" :key="decision" :value="decision" :disabled="decision === 'approve' && Number(decisions[slot.image_key].attempt_id) !== slot.current_attempt_id">
                  {{ { approve: "通过当前合格图", reject: "按所选版本返工", use_attempt: "人工选用所选历史图", drop: "放弃此图位" }[decision] }}
                </option>
              </select></label>
              <template v-if="decisions[slot.image_key].decision === 'reject'">
                <select v-model="decisions[slot.image_key].target" aria-label="返工范围" :disabled="busy || locked">
                  <option v-for="target in slot.rework_targets" :key="target" :value="target">{{ { writer: "图片制作", copy: "文字文案", plan: "画面规划" }[target] }}</option>
                </select>
                <textarea v-model="decisions[slot.image_key].reason" placeholder="填写这张图片的修改要求" :disabled="busy || locked" />
              </template>
            </template>
          </template>
        </article>
      </div>
      <div v-if="review?.review_token" class="toolbar">
        <span class="field-note">逐张填写决定后，统一提交本轮 {{ pending.length }} 个待审图位。</span>
        <button class="button primary" :disabled="busy || locked || !canSubmit" @click="submitReview">提交整轮审核</button>
      </div>
      <template v-if="generation.delivery">
        <h3>成品与 SKU 对应</h3>
        <p v-if="generation.delivery.dropped.length" class="notice">有 {{ generation.delivery.dropped.length }} 个图位已放弃，请在商品表单补齐所需图片。</p>
        <label class="image-sku-binding" v-for="sku in product?.product?.skus || []" :key="sku.combination_key">
          {{ sku.sku_code || sku.combination_key }}
          <select v-model="bindings[sku.combination_key]" :disabled="busy || locked">
            <option :value="undefined">请选择视觉规格</option>
            <option v-for="variant in generation.input.variants" :key="variant.client_variant_id" :value="variant.client_variant_id">{{ variant.color_name }}</option>
          </select>
        </label>
        <p v-if="!product?.product?.skus?.length" class="field-note">先在商品表单补齐 SKU，再明确关联视觉规格。</p>
        <div class="toolbar">
          <a class="button secondary" v-for="image in generation.delivery.images.filter((i) => generation.files[i.image_id])" :key="image.image_id" :href="endpoint('/originals/' + encodeURIComponent(image.image_id))" download>下载原图 · {{ { main: "主图", detail: "详情", sku: "规格" }[image.role] }} {{ image.position }}</a>
          <button class="button primary" :disabled="busy || locked || !['ready', 'adopted', 'manual_required'].includes(generation.import_status)" @click="adopt">保存 SKU 对应并采用此版成品</button>
        </div>
      </template>
      <details v-if="generation.commands.length"><summary>生图操作记录</summary>
        <p v-for="c in generation.commands" :key="c.command_id">{{ { review: "整轮审核", resume: "恢复任务", stop: "停止任务" }[c.operation] }} · {{ { pending: "待发送", accepted: "服务已接收", rejected: "未接收", cancelled: "已取消" }[c.status] || c.status }} {{ c.error }}</p>
      </details>
    </template>
    <div v-if="showCreate" class="image-create-form">
      <ImageGenerationInput :form="creation" :assets="assets" :disabled="busy || locked" :colors="colors" />
      <p class="field-note">新版本使用独立素材归属。旧任务仍在执行时，请先停止并等待确认。</p>
      <button class="button primary" :disabled="busy || locked" @click="create">确认输入并创建生图版本</button>
    </div>
  </section>
</template>
<style scoped>
.image-workspace { border: 1px solid var(--border, #ddd); padding: 24px; border-radius: 12px; margin: 24px 0; }
.image-workspace-heading { display: flex; align-items: center; flex-wrap: wrap; gap: 12px; }
.image-workspace-heading > div { margin-right: auto; }
.image-workspace h2 { margin: 0 0 8px; font-size: 19px; }
.image-workspace-heading p { font-size: 13px; }
.image-workspace select { max-width: 100%; }
.image-review-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 260px), 1fr)); gap: 16px; margin: 20px 0; }
.image-review-card { min-width: 0; border: 1px solid var(--border, #ddd); border-radius: 8px; padding: 14px; display: grid; align-content: start; gap: 12px; }
.image-review-card header { display: flex; justify-content: space-between; gap: 8px; font-size: 12px; }
.image-review-card img { display: block; width: 100%; height: 280px; object-fit: contain; background: #f5f5f2; }
.image-review-card label, .image-sku-binding { display: grid; gap: 6px; font-size: 13px; }
.image-sku-binding { grid-template-columns: 1fr 1fr; align-items: center; margin-bottom: 10px; }
.image-workspace .toolbar { flex-wrap: wrap; margin: 16px 0; }
.image-create-form { border-top: 1px solid var(--border, #ddd); margin-top: 20px; padding-top: 20px; }
</style>
