<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import { api } from "../api/client.js";
import ProductImage from "../components/ProductImage.vue";
import StatusBadge from "../components/StatusBadge.vue";
import { friendly, formatTime, safeUrl, statusClass } from "../utils/format.js";
import { rememberTask, taskLocation } from "../utils/taskLocation.js";
const router = useRouter();
const query = ref(""),
  state = ref(""),
  page = ref(1),
  total = ref(0),
  items = ref([]),
  loading = ref(false),
  error = ref("");
const pageSize = 20;
const layout = ref("grid"),
  metadata = ref({});
let generation = 0;
onBeforeUnmount(() => {
  generation++;
});
async function loadMetadata(list) {
  const requestGeneration = ++generation;
  const queue = list.filter((item) => item.session_id);
  async function worker() {
    while (queue.length && requestGeneration === generation) {
      const item = queue.shift();
      const results = await Promise.allSettled([
        api.getSession(item.session_id),
        api.getAssets(item.session_id),
      ]);
      if (requestGeneration !== generation) return;
      const context =
        results[0].status === "fulfilled"
          ? results[0].value?.product_context
          : null;
      const image =
        results[1].status === "fulfilled"
          ? results[1].value?.find((asset) => asset.slot === "main")
          : null;
      metadata.value[item.task_id] = {
        name: context?.product_name,
        category: context?.category_intent,
        image: image
          ? "/api/v2/agent/sessions/" +
            encodeURIComponent(item.session_id) +
            "/assets/" +
            encodeURIComponent(image.asset_id) +
            "/content"
          : "",
      };
    }
  }
  await Promise.all(Array.from({ length: Math.min(4, queue.length) }, worker));
}
const attention = computed(() =>
  items.value.find((item) =>
    ["WORKFLOW_FAILED", "PUBLISH_REJECTED", "PUBLISH_UNKNOWN"].includes(
      item.state,
    ),
  ),
);
function setFilter(value) {
  state.value = value;
  search();
}
function workflowState(item, name) {
  const workflow = item.workflows?.[name];
  return workflow?.business_status === "INVALID"
    ? "INVALID"
    : workflow?.status || "NOT_STARTED";
}
const pages = computed(() => Math.max(1, Math.ceil(total.value / pageSize)));
const stats = computed(() => [
  total.value,
  items.value.filter((t) =>
    [
      "WORKFLOWS_RUNNING",
      "PUBLISHING",
      "RESULTS_READY",
      "CONTEXT_READY",
      "ASSET_PREPARING",
    ].includes(t.state),
  ).length,
  items.value.filter((t) => t.state === "PUBLISHED").length,
  items.value.filter((t) =>
    ["WORKFLOW_FAILED", "PUBLISH_REJECTED", "PUBLISH_UNKNOWN"].includes(
      t.state,
    ),
  ).length,
]);
const workflowLabels = { title: "标题", attributes: "属性", images: "图片" };
const states = [
  "READY_FOR_PUBLISH",
  "PUBLISHED",
  "WORKFLOW_FAILED",
  "WORKFLOW_STOPPED",
  "WORKFLOWS_RUNNING",
  "PUBLISH_REJECTED",
  "PUBLISH_UNKNOWN",
  "DRAFT_READY",
];
const dialog = ref(null),
  deletingTask = ref(null),
  confirmation = ref(""),
  deleting = ref(false),
  deleteError = ref("");
async function load() {
  if (loading.value) return;
  loading.value = true;
  error.value = "";
  try {
    const response = await api.listTasks({
      taskId: query.value.trim(),
      state: state.value,
      page: page.value,
      pageSize,
    });
    items.value = response.items || [];
    metadata.value = {};
    loadMetadata(items.value);
    total.value = Number(response.total || 0);
  } catch (e) {
    error.value = api.errorMessage(e);
  } finally {
    loading.value = false;
  }
}
function search(reset = false) {
  if (reset) {
    query.value = "";
    state.value = "";
  }
  page.value = 1;
  load();
}
function goTask(item) {
  rememberTask(item.task_id, item.session_id || "", item.run_id || "");
  router.push(taskLocation(item.task_id, item.session_id, item.run_id));
}
function openDelete(item) {
  if (item.can_delete !== true) return;
  deletingTask.value = item;
  confirmation.value = "";
  deleteError.value = "";
  dialog.value.showModal();
}
function closeDelete() {
  if (!deleting.value) {
    dialog.value.close();
    deletingTask.value = null;
  }
}
async function submitDelete() {
  const task = deletingTask.value;
  if (!task || confirmation.value !== task.task_id || deleting.value) return;
  deleting.value = true;
  deleteError.value = "";
  try {
    await api.deleteTask(task.task_id, confirmation.value, task.revision);
    dialog.value.close();
    deletingTask.value = null;
    if (items.value.length === 1 && page.value > 1) page.value--;
    await load();
  } catch (e) {
    deleteError.value = api.errorMessage(e);
    if (e.status === 409) {
      await load();
      deletingTask.value =
        items.value.find((t) => t.task_id === task.task_id) || task;
    }
  } finally {
    deleting.value = false;
  }
}
function paginate(delta) {
  page.value += delta;
  load();
}
onMounted(load);
</script>
<template>
  <div class="tasks-view">
    <div class="page">
      <header class="page-heading">
        <div>
          <div class="eyebrow">PRODUCT WORKSPACE</div>
          <h1>
            商品任务<span class="heading-count">{{ total }}</span>
          </h1>
          <p>查看商品制作进度，处理待确认与失败的任务。</p>
        </div>
        <RouterLink
          class="button primary create-link"
          id="create-button"
          to="/create"
          ><UiIcon name="Plus" :size="19" />新建商品</RouterLink
        >
      </header>
      <section class="overview-strip" aria-label="任务统计">
        <div
          v-for="(label, index) in [
            '查询结果',
            '本页执行中',
            '本页已发布',
            '本页待处理',
          ]"
          :key="label"
          class="overview-item"
          :data-state="['all', 'running', 'done', 'attention'][index]"
        >
          <span class="overview-label"><i></i>{{ label }}</span
          ><span
            class="overview-value"
            :id="
              [
                'stat-total',
                'stat-running',
                'stat-published',
                'stat-attention',
              ][index]
            "
            >{{ stats[index]
            }}<small>{{ index ? "个任务" : "条记录" }}</small></span
          >
        </div>
      </section>
      <div v-if="attention" class="attention-strip">
        <div>
          <UiIcon name="TriangleAlert" :size="18" /><strong
            >本页有任务需要处理</strong
          ><span>{{
            metadata[attention.task_id]?.name || attention.task_id
          }}</span>
        </div>
        <button class="text-button" @click="goTask(attention)">
          查看原因<UiIcon name="ArrowRight" :size="17" />
        </button>
      </div>
      <section class="task-collection">
        <div class="collection-toolbar">
          <div class="filter-tabs" role="group" aria-label="常用状态筛选">
            <button
              v-for="filter in [
                { value: '', label: '全部商品' },
                { value: 'WORKFLOWS_RUNNING', label: '制作中' },
                { value: 'WORKFLOW_FAILED', label: '执行失败' },
                { value: 'PUBLISHED', label: '已发布' },
              ]"
              :key="filter.value"
              :class="{ active: state === filter.value }"
              :aria-pressed="state === filter.value"
              :disabled="loading"
              @click="setFilter(filter.value)"
            >
              {{ filter.label }}
            </button>
          </div>
          <div class="collection-tools">
            <div class="view-toggle" role="group" aria-label="列表视图">
              <button
                class="icon-button"
                :class="{ selected: layout === 'grid' }"
                aria-label="网格视图"
                data-tooltip="网格视图"
                :aria-pressed="layout === 'grid'"
                @click="layout = 'grid'"
              >
                <UiIcon name="LayoutGrid" :size="18" /></button
              ><button
                class="icon-button"
                :class="{ selected: layout === 'list' }"
                aria-label="列表视图"
                data-tooltip="列表视图"
                :aria-pressed="layout === 'list'"
                @click="layout = 'list'"
              >
                <UiIcon name="List" :size="19" />
              </button>
            </div>
            <button
              class="icon-button refresh-button"
              id="refresh-button"
              :disabled="loading"
              aria-label="刷新任务"
              data-tooltip="刷新任务"
              @click="load"
            >
              <UiIcon name="RefreshCw" :class="{ spin: loading }" :size="18" />
            </button>
          </div>
        </div>
        <form
          class="task-filter-form"
          id="filter-form"
          @submit.prevent="search()"
        >
          <label class="search-field"
            ><UiIcon name="Search" :size="17" /><input
              id="query"
              v-model="query"
              placeholder="搜索任务 ID"
              aria-label="搜索任务 ID" /></label
          ><select id="state" v-model="state" aria-label="按状态筛选">
            <option value="">全部状态</option>
            <option v-for="value in states" :key="value" :value="value">
              {{ friendly(value) }}
            </option></select
          ><button class="button secondary" :disabled="loading">查询</button
          ><button
            class="text-button"
            id="clear-button"
            type="button"
            :disabled="loading"
            @click="search(true)"
          >
            重置</button
          ><span class="result" id="result-count">共 {{ total }} 条记录</span>
        </form>
        <div id="content" :aria-busy="loading">
          <div v-if="error" class="notice error" role="alert">
            <strong>任务服务暂不可用</strong>
            <p>{{ error }}</p>
            <button class="button secondary" @click="load">重新读取</button>
          </div>
          <div v-else-if="loading && !items.length" class="empty-state">
            正在读取任务记录…
          </div>
          <div v-else-if="!items.length" class="empty-state">
            <UiIcon name="Package" :size="32" />
            <h2>没有找到任务</h2>
            <RouterLink class="button primary" to="/create"
              >创建一个新任务</RouterLink
            >
          </div>
          <div
            v-else
            class="product-grid"
            :class="{ 'list-view': layout === 'list' }"
          >
            <article
              v-for="item in items"
              :key="item.task_id"
              class="product-card"
              :data-task="item.task_id"
              :data-state="
                statusClass(item.state) === 'failed'
                  ? 'attention'
                  : statusClass(item.state)
              "
            >
              <div class="product-stage">
                <StatusBadge :value="item.state" /><button
                  class="product-open"
                  :aria-label="'打开任务 ' + item.task_id"
                  @click="goTask(item)"
                >
                  <ProductImage
                    :src="metadata[item.task_id]?.image"
                    :alt="metadata[item.task_id]?.name || '商品主图'"
                  /></button
                ><span class="product-stage-index">{{ item.task_id }}</span>
              </div>
              <div class="product-body">
                <div class="product-info">
                  <div>
                    <span class="product-category">{{
                      metadata[item.task_id]?.category || "未指定类目"
                    }}</span>
                    <h2>
                      <RouterLink
                        class="task-id"
                        :to="
                          taskLocation(
                            item.task_id,
                            item.session_id,
                            item.run_id,
                          )
                        "
                        >{{
                          metadata[item.task_id]?.name ||
                          item.album_name ||
                          "商品任务"
                        }}</RouterLink
                      >
                    </h2>
                  </div>
                  <button
                    class="icon-button product-arrow"
                    :aria-label="'进入任务 ' + item.task_id"
                    data-tooltip="进入工作台"
                    @click="goTask(item)"
                  >
                    <UiIcon name="ArrowUpRight" :size="20" />
                  </button>
                </div>
                <div class="workflow-track">
                  <div
                    v-for="(label, name) in workflowLabels"
                    :key="name"
                    :class="statusClass(workflowState(item, name))"
                  >
                    <span class="workflow-line"></span
                    ><span
                      ><UiIcon
                        :name="
                          statusClass(workflowState(item, name)) === 'failed'
                            ? 'TriangleAlert'
                            : statusClass(workflowState(item, name)) ===
                                'success'
                              ? 'Check'
                              : 'Clock3'
                        "
                        :size="12"
                      />{{ label }} ·
                      {{ friendly(workflowState(item, name)) }}</span
                    >
                  </div>
                </div>
                <p v-if="item.last_error" class="task-last-error">
                  {{ item.last_error }}
                </p>
                <div class="product-foot">
                  <time>{{ formatTime(item.updated_at) }}</time
                  ><a
                    v-if="safeUrl(item.product_url)"
                    :href="safeUrl(item.product_url)"
                    target="_blank"
                    rel="noopener noreferrer"
                    >查看已发布商品<UiIcon name="ArrowUpRight" :size="12" /></a
                  ><span v-else-if="item.published_item_id">{{
                    item.published_item_id
                  }}</span
                  ><button
                    class="delete-trigger"
                    type="button"
                    :data-delete-task="item.task_id"
                    :disabled="item.can_delete !== true"
                    :title="
                      item.can_delete === true
                        ? '删除本地任务'
                        : item.delete_block_reason || '当前状态不能删除'
                    "
                    @click.stop="openDelete(item)"
                  >
                    <UiIcon name="Trash2" :size="13" />删除
                  </button>
                </div>
              </div>
            </article>
          </div>
        </div>
        <div class="pager collection-footer">
          <span>共 {{ total }} 个任务</span>
          <div>
            <button
              class="button secondary"
              id="prev-button"
              :disabled="loading || page <= 1"
              @click="paginate(-1)"
            >
              <UiIcon name="ChevronLeft" :size="15" />上一页</button
            ><span id="page-label">第 {{ page }} 页 / {{ pages }} 页</span
            ><button
              class="button secondary"
              id="next-button"
              :disabled="loading || page >= pages"
              @click="paginate(1)"
            >
              下一页<UiIcon name="ChevronRight" :size="15" />
            </button>
          </div>
        </div>
      </section>
      <dialog
        ref="dialog"
        id="delete-dialog"
        class="delete-dialog preview-dialog"
        aria-labelledby="delete-dialog-title"
        @cancel="
          (e) => {
            if (deleting) e.preventDefault();
          }
        "
      >
        <form id="delete-form" @submit.prevent="submitDelete">
          <header class="dialog-head">
            <h2 id="delete-dialog-title">删除任务</h2>
          </header>
          <div class="dialog-body">
            <p>
              将删除该任务的本地状态、事件、输入素材和产物。此操作不会删除 1688
              店铺商品。
            </p>
            <span class="dialog-task-id mono" id="delete-task-id">{{
              deletingTask?.task_id
            }}</span
            ><label for="delete-confirmation">请输入完整任务 ID 以确认</label
            ><input
              id="delete-confirmation"
              v-model="confirmation"
              :disabled="deleting"
              autocomplete="off"
            />
            <div id="delete-error" class="dialog-error" role="alert">
              {{ deleteError }}
            </div>
          </div>
          <footer class="dialog-actions">
            <button
              class="button secondary"
              type="button"
              :disabled="deleting"
              @click="closeDelete"
            >
              取消</button
            ><button
              id="delete-submit"
              class="button danger"
              :disabled="
                deleting ||
                !deletingTask ||
                confirmation !== deletingTask.task_id
              "
            >
              {{ deleting ? "正在删除…" : "删除任务" }}
            </button>
          </footer>
        </form>
      </dialog>
    </div>
  </div>
</template>
