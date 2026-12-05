<script setup>
import { ref, watch } from "vue";
const props = defineProps({
  src: String,
  alt: { type: String, default: "商品主图" },
});
const failed = ref(false);
watch(
  () => props.src,
  () => {
    failed.value = false;
  },
);
</script>
<template>
  <img
    v-if="src && !failed"
    :src="src"
    :alt="alt"
    loading="lazy"
    @error="failed = true"
  />
  <span v-else class="image-placeholder"
    ><UiIcon name="Image" :size="30" /><span>{{
      failed ? "图片暂不可用" : "暂无主图"
    }}</span></span
  >
</template>
