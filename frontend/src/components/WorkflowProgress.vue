<script setup>
import { computed } from "vue";
import StatusBadge from "./StatusBadge.vue";
import { labels, nodeLabels } from "../utils/execution.js";
import { executionState } from "../utils/format.js";
import { branchNodes, branchState } from "../utils/workflowProgress.js";
const props = defineProps({
  branches: Array,
  rows: Array,
  runId: String,
  review: Object,
  settled: Boolean,
});
const emit = defineEmits(["action"]);
const lanes = computed(() =>
  (props.branches || []).map((branch) => {
    const nodes = branchNodes(props.rows || [], branch.name, props.runId);
    const completed = nodes.filter(
      (n) => executionState(n.status) === "COMPLETED",
    );
    const skipped = nodes.filter((n) =>
      String(n.message || "").includes("等待人工补全依赖"),
    );
    const ended = nodes.filter(
      (n) => props.settled && String(n.status).startsWith("WAITING"),
    );
    const active = nodes.filter(
      (n) =>
        executionState(n.status) !== "COMPLETED" &&
        !skipped.includes(n) &&
        !ended.includes(n),
    );
    return {
      ...branch,
      state: branchState(
        branch.name,
        props.review,
        branch.value,
        props.settled,
      ),
      active,
      skipped,
      ended,
      completed,
      tail: props.settled ? [] : completed.slice(-2),
    };
  }),
);
function symbol(status) {
  const value = executionState(status);
  return value === "COMPLETED"
    ? "Check"
    : value === "FAILED"
      ? "TriangleAlert"
      : value === "RUNNING"
        ? "LoaderCircle"
        : "Clock3";
}
</script>
<template>
  <section class="workflow-branches" aria-label="标题与属性执行流程">
    <article
      v-for="lane in lanes"
      :key="lane.name"
      class="workflow-lane"
      :data-capability="lane.name"
      :data-state="executionState(lane.state)"
    >
      <header>
        <h2>{{ labels[lane.name] }}</h2>
        <span v-if="lane.state === 'NEEDS_INPUT'" class="workflow-warning"
          >已结束，待补全</span
        ><StatusBadge v-else :value="lane.state" />
      </header>
      <ol class="workflow-nodes">
        <li
          v-for="node in [...lane.tail, ...lane.active]"
          :key="node.node"
          :data-node="node.node"
          :data-state="executionState(node.status)"
        >
          <UiIcon
            :name="symbol(node.status)"
            :size="15"
            :class="{ spin: executionState(node.status) === 'RUNNING' }"
          />
          <div>
            <strong>{{ nodeLabels[node.node] || node.node }}</strong>
            <span
              v-if="executionState(node.status) === 'FAILED'"
              class="workflow-warning"
              >该节点失败{{ settled ? "，待人工补全" : "，其他节点继续" }}</span
            >
            <span v-else-if="String(node.status).startsWith('WAITING')">{{
              settled ? "自动处理已结束" : "等待外部结果"
            }}</span>
            <details
              v-if="node.message && executionState(node.status) !== 'COMPLETED'"
            >
              <summary>节点详情</summary>
              <p>{{ node.message }}</p>
            </details>
          </div>
        </li>
      </ol>
      <p v-if="!lane.active.length && !lane.tail.length" class="review-muted">
        {{
          settled
            ? lane.state === "COMPLETED"
              ? "已有可用结果"
              : "需要补全该链路资料"
            : lane.detail || lane.message || "等待节点结果"
        }}
      </p>
      <details
        v-if="lane.completed.length > lane.tail.length"
        class="workflow-completed"
      >
        <summary>已完成 {{ lane.completed.length }} 个节点</summary>
        <ol>
          <li
            v-for="node in lane.tail.length
              ? lane.completed.slice(0, -lane.tail.length)
              : lane.completed"
            :key="node.node"
          >
            <UiIcon name="Check" :size="13" />{{
              nodeLabels[node.node] || node.node
            }}
          </li>
        </ol>
      </details>
      <details v-if="lane.skipped.length" class="workflow-completed">
        <summary>{{ lane.skipped.length }} 个依赖节点待补全</summary>
        <ol>
          <li v-for="node in lane.skipped" :key="node.node">
            <UiIcon name="Minus" :size="13" />{{
              nodeLabels[node.node] || node.node
            }}
          </li>
        </ol>
      </details>
      <details v-if="lane.ended.length" class="workflow-completed">
        <summary>{{ lane.ended.length }} 个等待节点已结束</summary>
        <ol>
          <li v-for="node in lane.ended" :key="node.node">
            <UiIcon name="Minus" :size="13" />{{
              nodeLabels[node.node] || node.node
            }}
          </li>
        </ol>
      </details>
      <div v-if="!settled && lane.actions?.length" class="workflow-actions">
        <button
          v-for="action in lane.actions"
          :key="action"
          class="button secondary"
          @click="emit('action', lane.name, action)"
        >
          <UiIcon
            :name="action === 'resume' ? 'Play' : 'RefreshCw'"
            :size="14"
          />{{
            { resume: "继续执行", retry: "重试节点", refresh: "查询结果" }[
              action
            ]
          }}
        </button>
      </div>
      <footer>
        <UiIcon name="ArrowDown" :size="16" /><span>{{
          settled
            ? lane.state === "COMPLETED"
              ? "结果已汇入"
              : "缺项已汇入"
            : "完成后汇入"
        }}</span>
      </footer>
    </article>
  </section>
</template>
