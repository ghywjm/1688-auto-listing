<script setup>
import StatusBadge from "./StatusBadge.vue";
import { labels, nodeLabels } from "../utils/execution.js";
import { executionState, formatTime } from "../utils/format.js";
defineProps({ rows: Array, syncStatus: String });
function marker(status) {
  const value = executionState(status);
  return value === "FAILED"
    ? "X"
    : value === "COMPLETED"
      ? "Check"
      : value === "RUNNING"
        ? "Loader2"
        : "Clock3";
}
</script>
<template>
  <section aria-label="流式执行节点">
    <header class="section-head section-heading">
      <h2>
        执行节点<span>{{ rows.length }}</span>
      </h2>
      <span class="execution-sync" id="sync-status" role="status"
        ><UiIcon name="CheckCheck" :size="14" />{{ syncStatus }}</span
      >
    </header>
    <p v-if="!rows.length" class="muted" id="events-empty">暂无节点记录</p>
    <ol class="stream node-list" id="node-stream">
      <li
        v-for="row in rows"
        :key="row.id"
        class="stream-node"
        :data-state="executionState(row.status)"
        :data-node="row.node"
      >
        <span class="node-marker"
          ><UiIcon
            :name="marker(row.status)"
            :size="16"
            :class="{ spin: executionState(row.status) === 'RUNNING' }"
        /></span>
        <div class="node-content">
          <div class="stream-head node-heading">
            <strong
              >{{ labels[row.capability] || row.capability }} ·
              {{ nodeLabels[row.node] || row.node }}</strong
            ><StatusBadge :value="row.status" /><time>{{
              formatTime(row.updated_at || row.created_at)
            }}</time>
          </div>
          <p
            v-if="row.message"
            class="stream-message"
            :class="{
              'node-error-message': executionState(row.status) === 'FAILED',
            }"
          >
            {{ row.message }}
          </p>
          <details
            v-if="nodeLabels[row.node] || row.run_id"
            class="stream-technical"
          >
            <summary>执行详情<UiIcon name="ChevronDown" :size="12" /></summary>
            <code class="stream-code"
              >{{ row.node
              }}<template v-if="row.run_id"> · {{ row.run_id }}</template></code
            >
          </details>
        </div>
      </li>
    </ol>
  </section>
</template>
