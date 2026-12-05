<script setup>
import AppHeader from "./components/AppHeader.vue";
import ToastNotice from "./components/ToastNotice.vue";
import { useRoute } from "vue-router";
const route = useRoute();
function focusContent() {
  document.getElementById("main-content")?.focus();
}
</script>
<template>
  <a class="skip-link" href="#main-content" @click.prevent="focusContent"
    >跳转到主要内容</a
  >
  <AppHeader />
  <div class="studio-workspace">
    <main id="main-content" class="main-content" tabindex="-1">
      <RouterView v-slot="{ Component }">
        <KeepAlive include="CreateView"
          ><component
            :is="Component"
            :key="route.name === 'task' ? route.params.taskId : route.name"
        /></KeepAlive>
      </RouterView>
      <footer class="page-footer">
        <span
          >上架工作室 <span class="footer-slash">/</span> 商品发布工作空间</span
        ><span>1688 商品发布</span>
      </footer>
    </main>
  </div>
  <ToastNotice />
</template>
