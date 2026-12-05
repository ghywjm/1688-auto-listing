<script setup>
import { onBeforeUnmount, onMounted, reactive, ref } from "vue";
import { onBeforeRouteLeave } from "vue-router";
import { api } from "../api/client.js";
import { notify } from "../composables/useToast.js";
const state = reactive({
  logistics: [],
  pricing: [],
  dirty: false,
  loading: true,
  busy: false,
  error: "",
});
const importInput = ref(null);
const sections = [
  {
    kind: "logistics",
    title: "物流模板",
    fields: [
      ["style_code", "款式编码"],
      ["freight_template_name", "运费模板名称"],
    ],
  },
  {
    kind: "pricing",
    title: "阶梯报价",
    fields: [
      ["style_code", "款式编码"],
      ["begin_amount", "起批量", "number"],
      ["unit_price", "单价（元）", "number"],
    ],
  },
];
function applyConfig(payload) {
  state.logistics = (payload.logistics_profiles || payload.logistics || []).map(
    (row) => ({
      style_code: row.style_code || row["款式编码"] || "",
      freight_template_name:
        row.freight_template_name || row["运费模板名称"] || "",
    }),
  );
  state.pricing = (payload.pricing_rules || payload.pricing || []).map(
    (row) => ({
      style_code: row.style_code || row["款式编码"] || "",
      begin_amount: Number(row.begin_amount || row["起订量"] || 0),
      unit_price: Number(row.unit_price || row["单价"] || 0),
    }),
  );
  state.dirty = false;
}
async function load() {
  state.loading = true;
  state.error = "";
  try {
    applyConfig(await api.getOperations());
  } catch (e) {
    state.error = api.errorMessage(e);
  } finally {
    state.loading = false;
  }
}
function add(kind) {
  state[kind].push(
    kind === "logistics"
      ? { style_code: "", freight_template_name: "" }
      : { style_code: "", begin_amount: 1, unit_price: 0 },
  );
  state.dirty = true;
}
function remove(kind, index) {
  state[kind].splice(index, 1);
  state.dirty = true;
}
function validate() {
  if (!state.logistics.length || !state.pricing.length)
    return "物流和报价规则都至少需要一条";
  if (
    state.logistics.some(
      (row) => !row.style_code.trim() || !row.freight_template_name.trim(),
    )
  )
    return "物流规则存在空字段";
  if (
    state.pricing.some(
      (row) =>
        !row.style_code.trim() ||
        !Number.isFinite(Number(row.begin_amount)) ||
        !Number.isInteger(Number(row.begin_amount)) ||
        !Number.isFinite(Number(row.unit_price)) ||
        Number(row.begin_amount) <= 0 ||
        Number(row.unit_price) <= 0,
    )
  )
    return "报价规则存在无效字段";
}
async function save() {
  if (state.busy || state.loading || state.error) return;
  const error = validate();
  if (error) return notify(error, true);
  state.busy = true;
  try {
    applyConfig(
      await api.updateOperations({
        logistics_profiles: state.logistics,
        pricing_rules: state.pricing,
      }),
    );
    notify("配置已保存");
  } catch (e) {
    notify(api.errorMessage(e), true);
  } finally {
    state.busy = false;
  }
}
async function importExcel(event) {
  const file = event.target.files?.[0];
  event.target.value = "";
  if (
    !file ||
    state.busy ||
    (state.dirty && !window.confirm("导入会替换当前未保存的配置，确认继续？"))
  )
    return;
  state.busy = true;
  try {
    applyConfig(await api.uploadOperations(file));
    state.error = "";
    notify("Excel 配置已导入");
  } catch (e) {
    notify(api.errorMessage(e), true);
  } finally {
    state.busy = false;
  }
}
async function exportExcel() {
  state.busy = true;
  try {
    const blob = await api.downloadOperations(),
      url = URL.createObjectURL(blob),
      link = document.createElement("a");
    link.href = url;
    link.download = "operations-config.xlsx";
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch (e) {
    notify(api.errorMessage(e), true);
  } finally {
    state.busy = false;
  }
}
function beforeUnload(event) {
  if (state.dirty) {
    event.preventDefault();
    event.returnValue = "";
  }
}
onBeforeRouteLeave(
  () =>
    !state.busy && (!state.dirty || window.confirm("配置尚未保存，确认离开？")),
);
onMounted(() => {
  load();
  window.addEventListener("beforeunload", beforeUnload);
});
onBeforeUnmount(() => window.removeEventListener("beforeunload", beforeUnload));
</script>
<template>
  <div class="operations-view">
    <main class="page">
      <header class="config-head">
        <div>
          <div class="eyebrow">WORKSPACE SETTINGS</div>
          <h1>运营配置</h1>
        </div>
        <span role="status">{{
          state.loading
            ? "正在读取…"
            : state.dirty
              ? "有未保存的修改"
              : "配置已同步"
        }}</span>
      </header>
      <div class="page-actions">
        <button
          class="button"
          id="import-button"
          :disabled="state.busy || state.loading"
          @click="importInput.click()"
        >
          <UiIcon name="Upload" :size="17" />导入 Excel</button
        ><button
          class="button"
          id="export-button"
          :disabled="state.busy || state.loading"
          @click="exportExcel"
        >
          <UiIcon name="ArrowDownToLine" :size="17" />导出 Excel</button
        ><input
          ref="importInput"
          class="sr-only"
          type="file"
          id="import-file"
          accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
          @change="importExcel"
        />
      </div>
      <div v-if="state.error" class="load-error" role="alert">
        {{ state.error }} <button class="button" @click="load">重新读取</button>
      </div>
      <div class="config-layout" :aria-busy="state.loading || state.busy">
        <div class="rule-stack">
          <section
            v-for="section in sections"
            :key="section.kind"
            class="rule-panel"
            :id="
              section.kind === 'logistics' ? 'logistics-rules' : 'pricing-rules'
            "
          >
            <header class="panel-head">
              <h2>{{ section.title }}</h2>
              <button
                class="button"
                type="button"
                :data-add="section.kind"
                :disabled="state.busy || state.loading || Boolean(state.error)"
                @click="add(section.kind)"
              >
                添加规则
              </button>
            </header>
            <div
              class="rule-table"
              role="table"
              :aria-label="section.title + '规则'"
            >
              <div
                class="rule-row rule-header"
                :class="section.kind + '-row'"
                role="row"
              >
                <span v-for="field in section.fields" :key="field[0]">{{
                  field[1]
                }}</span
                ><span>操作</span>
              </div>
              <div :id="section.kind + '-rows'">
                <div
                  v-for="(row, index) in state[section.kind]"
                  :key="index"
                  class="rule-row"
                  :class="section.kind + '-row'"
                  role="row"
                >
                  <div
                    class="rule-field"
                    v-for="[field, label, type] in section.fields"
                    :key="field"
                  >
                    <label :for="section.kind + '-' + index + '-' + field">{{
                      label
                    }}</label
                    ><input
                      :id="section.kind + '-' + index + '-' + field"
                      v-model="row[field]"
                      :aria-label="label"
                      :data-kind="section.kind"
                      :data-index="index"
                      :data-field="field"
                      :type="type || 'text'"
                      :min="type ? 0.01 : undefined"
                      :step="
                        field === 'begin_amount' ? 1 : type ? 0.01 : undefined
                      "
                      :disabled="state.busy || state.loading"
                      @input="state.dirty = true"
                    />
                  </div>
                  <button
                    class="rule-delete"
                    type="button"
                    :data-delete="section.kind"
                    :aria-label="'删除' + section.title + '规则'"
                    :disabled="state.busy"
                    @click="remove(section.kind, index)"
                  >
                    删除
                  </button>
                </div>
                <div
                  v-if="!state[section.kind].length && !state.loading"
                  class="rule-empty"
                >
                  暂无{{ section.title }}规则
                </div>
              </div>
            </div>
          </section>
        </div>
      </div>
      <footer class="save-row">
        <button
          id="save-button"
          class="button primary"
          :disabled="
            state.busy || state.loading || !state.dirty || Boolean(state.error)
          "
          @click="save"
        >
          {{ state.busy ? "保存中…" : "保存配置" }}
        </button>
      </footer>
    </main>
  </div>
</template>
<style src="../assets/styles/operations.css"></style>
