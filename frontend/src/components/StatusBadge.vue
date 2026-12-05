<script setup>
import { friendly, executionState, statusClass } from "../utils/format.js";
defineProps({ value: String });
</script>
<template>
  <span
    class="status"
    :class="statusClass(value)"
    :data-state="executionState(value)"
    >{{ friendly(value) }}</span
  >
</template>
