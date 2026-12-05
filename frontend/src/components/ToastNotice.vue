<script setup>
import { toast } from "../composables/useToast.js";
</script>
<template>
  <div
    id="toast"
    class="app-toast"
    :class="{ show: toast, error: toast?.error }"
    role="status"
    aria-live="polite"
  >
    {{ toast?.message }}
  </div>
</template>
