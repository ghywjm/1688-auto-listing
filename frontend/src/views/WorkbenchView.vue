<script setup>
import { computed, ref } from "vue";
import { useWorkbench } from "../composables/useWorkbench.js";
import ProductImage from "../components/ProductImage.vue";
import StatusBadge from "../components/StatusBadge.vue";
import ExecutionStream from "../components/ExecutionStream.vue";
import WorkflowProgress from "../components/WorkflowProgress.vue";
import ListingReview from "../components/ListingReview.vue";
import ImageGenerationWorkbench from "../components/ImageGenerationWorkbench.vue";
import { compactHistory } from "../utils/workflowProgress.js";
import { friendly, safeUrl } from "../utils/format.js";
import "../assets/styles/workflow.css";
const {
  taskId,
  sessionId,
  runId,
  task,
  session,
  run,
  disconnected,
  actionBusy,
  loading,
  loadError,
  syncStatus,
  interaction,
  isConfirmation,
  hasContent,
  empty,
  mainImage,
  branches,
  rows,
  refresh,
  capabilityAction,
  resolveInteraction,
  stop,
} = useWorkbench();
const review = ref(null);
const running = computed(() =>
  ["PENDING", "RUNNING", "WAITING_EXTERNAL"].includes(run.value?.status),
);
const settled = computed(
  () =>
    !running.value &&
    (review.value?.collection_complete ||
      [
        "REVIEW_REQUIRED",
        "DRAFT_READY",
        "ASSET_PREPARING",
        "READY_FOR_PUBLISH",
        "PUBLISHING",
        "PUBLISHED",
        "PUBLISH_UNKNOWN",
      ].includes(task.value?.state)),
);
const history = computed(() => compactHistory(rows.value, runId.value));
const taskError = computed(() =>
  task.value?.state === "PUBLISH_UNKNOWN"
    ? "发布结果未知，请到 1688 后台核查商品，避免重复发布。"
    : settled.value
      ? ""
      : task.value?.last_error || run.value?.error || "",
);
</script>
<template>
  <div class="workbench-view">
    <div class="page">
      <RouterLink class="back-link" to="/tasks"
        ><UiIcon name="ArrowLeft" :size="16" />商品任务<span>/</span
        >{{ taskId || "执行工作台" }}</RouterLink
      >
      <header class="page-heading workbench-heading">
        <div>
          <h1 id="identity-name">
            {{
              session?.product_context?.product_name ||
              task?.album_name ||
              "执行工作台"
            }}
          </h1>
          <p>
            <StatusBadge
              v-if="hasContent"
              :value="running ? run.status : task?.state || session?.status"
            /><span class="inline-slash">/</span
            ><span id="identity-category">{{
              session?.product_context?.category_intent || "未指定类目"
            }}</span>
          </p>
        </div>
        <div class="toolbar">
          <button
            id="refresh-button"
            class="button secondary"
            :disabled="loading || empty"
            @click="refresh"
          >
            <UiIcon
              name="RefreshCw"
              :size="16"
              :class="{ spin: loading }"
            />刷新状态</button
          ><button
            v-if="!settled"
            id="stop-button"
            class="button secondary"
            :disabled="
              actionBusy ||
              disconnected ||
              ![
                'CREATED',
                'CONTEXT_READY',
                'WORKFLOWS_RUNNING',
                'WORKFLOW_FAILED',
                'REVIEW_REQUIRED',
              ].includes(task?.state)
            "
            @click="stop"
          >
            <UiIcon name="Square" :size="15" />停止任务
          </button>
        </div>
      </header>
      <div
        class="notice error"
        id="load-error"
        role="alert"
        :hidden="!loadError"
      >
        {{ loadError }}
      </div>
      <section class="empty-state empty" id="empty-state" :hidden="!empty">
        <UiIcon name="Layers3" :size="30" />
        <h2>尚未选择执行任务</h2>
        <RouterLink class="button primary" to="/tasks">查看任务列表</RouterLink>
      </section>
      <div id="task-content" :hidden="!hasContent">
        <div class="notice error" id="task-error" :hidden="!taskError">
          {{ taskError }}
        </div>
        <details v-if="!settled" class="workflow-context">
          <summary>
            <ProductImage :src="mainImage" alt="商品主图" /><span>商品输入</span
            ><span>{{ session?.product_context?.category_intent }}</span
            ><UiIcon name="ChevronDown" :size="14" />
          </summary>
          <dl class="facts">
            <div class="fact">
              <dt>任务编号</dt>
              <dd>{{ taskId }}</dd>
            </div>
            <div class="fact">
              <dt>SKU 颜色</dt>
              <dd>
                {{
                  session?.product_context?.sku_colors?.join("、") || "未指定"
                }}
              </dd>
            </div>
            <div class="fact">
              <dt>运行状态</dt>
              <dd>{{ friendly(run?.status) }}</dd>
            </div>
          </dl>
        </details>
        <WorkflowProgress
          v-if="!settled"
          :branches="branches"
          :rows="rows"
          :run-id="runId"
          :review="review"
          :settled="settled"
          @action="capabilityAction"
        />
        <ImageGenerationWorkbench
          v-if="taskId"
          :key="'images-' + taskId"
          :task-id="taskId"
          :session-id="sessionId"
          :state="task?.state"
          :product-name="session?.product_context?.product_name"
          :colors="session?.product_context?.sku_colors?.join('、')"
          @changed="refresh"
        />
        <ListingReview
          v-if="taskId"
          :key="taskId"
          :task-id="taskId"
          :state="task?.state"
          :collecting="!settled"
          @snapshot="review = $event"
          @changed="refresh"
        />
        <div
          v-if="interaction && !isConfirmation"
          class="interaction-gate"
          id="interaction-gate"
        >
          <strong>外部任务需要人工处理</strong>
          <p>{{ interaction.message }}</p>
          <button
            class="button secondary"
            :disabled="actionBusy || disconnected"
            @click="resolveInteraction"
          >
            <UiIcon name="Play" :size="15" />已处理，继续执行
          </button>
        </div>
        <a
          v-if="safeUrl(task?.product_url)"
          class="button secondary"
          :href="safeUrl(task.product_url)"
          target="_blank"
          rel="noopener noreferrer"
          >查看已发布商品<UiIcon name="ArrowUpRight" :size="15"
        /></a>
        <details id="run-history" class="workflow-history">
          <summary>
            <UiIcon name="ListTree" :size="16" />运行记录<span
              >当前轮次 · {{ history.length }} 个节点</span
            ><UiIcon name="ChevronDown" :size="14" />
          </summary>
          <WorkflowProgress
            v-if="settled"
            :branches="branches"
            :rows="rows"
            :run-id="runId"
            :review="review"
            :settled="settled"
            @action="capabilityAction"
          />
          <ExecutionStream :rows="history" :sync-status="syncStatus" />
        </details>
      </div>
    </div>
  </div>
</template>
