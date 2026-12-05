<script setup>
import {
  computed,
  nextTick,
  onBeforeUnmount,
  onMounted,
  ref,
  watch,
} from "vue";
import { useRoute } from "vue-router";
const route = useRoute();
const contact = ref(null);
const mobileMenu = ref(false);
const sidebarPreferenceKey = "listing_studio_sidebar_collapsed_v1";
function readSidebarPreference() {
  try {
    return localStorage.getItem(sidebarPreferenceKey) === "true";
  } catch {
    return false;
  }
}
const sidebarCollapsed = ref(readSidebarPreference());
const menuButton = ref(null);
const navigation = ref(null);
const links = [
  { path: "/tasks", label: "商品任务", icon: "LayoutGrid" },
  { path: "/create", label: "新建商品", icon: "Plus" },
  { path: "/workbench", label: "执行工作台", icon: "Layers3" },
  { path: "/operations", label: "运营配置", icon: "SlidersHorizontal" },
];
const workbenchActive = computed(() =>
  ["task", "workbench"].includes(route.name),
);
const currentLabel = computed(() =>
  route.name === "help"
    ? "使用教程"
    : workbenchActive.value
      ? "执行工作台"
      : links.find((link) => link.path === route.path)?.label || "商品任务",
);
function active(link) {
  return (
    route.path === link.path ||
    (link.path === "/workbench" && workbenchActive.value)
  );
}
watch(
  () => route.fullPath,
  () => {
    mobileMenu.value = false;
  },
);
watch(mobileMenu, async (value) => {
  const restoreFocus = navigation.value?.contains(document.activeElement);
  document.body.classList.toggle("navigation-open", value);
  await nextTick();
  if (value) navigation.value?.querySelector(".nav-item")?.focus();
  else if (restoreFocus) menuButton.value?.focus();
});
watch(sidebarCollapsed, (value) => {
  document.documentElement.classList.toggle("sidebar-collapsed", value);
  try {
    localStorage.setItem(sidebarPreferenceKey, String(value));
  } catch {
    // 浏览器禁用本地存储时，当前页面仍可正常收起和展开。
  }
});
function closeOnEscape(event) {
  if (event.key === "Escape") mobileMenu.value = false;
}
onMounted(() => {
  document.documentElement.classList.toggle(
    "sidebar-collapsed",
    sidebarCollapsed.value,
  );
  window.addEventListener("keydown", closeOnEscape);
});
onBeforeUnmount(() => {
  window.removeEventListener("keydown", closeOnEscape);
  document.body.classList.remove("navigation-open");
  document.documentElement.classList.remove("sidebar-collapsed");
});
function showContact() {
  mobileMenu.value = false;
  contact.value.showModal();
}
</script>
<template>
  <button
    v-if="mobileMenu"
    class="menu-scrim"
    aria-label="关闭导航"
    @click="mobileMenu = false"
  ></button>
  <aside
    ref="navigation"
    id="studio-navigation"
    :class="['sidebar', { 'is-open': mobileMenu }]"
  >
    <RouterLink class="brand" to="/tasks" aria-label="上架工作室首页"
      ><span class="brand-symbol"><UiIcon name="Layers3" :size="25" /></span
      ><span
        ><strong>上架工作室</strong><small>LISTING STUDIO</small></span
      ></RouterLink
    >
    <button
      class="icon-button mobile-sidebar-close"
      aria-label="收起导航"
      type="button"
      @click="mobileMenu = false"
    >
      <UiIcon name="X" :size="19" />
    </button>
    <div class="workspace-name">
      <UiIcon name="Store" :size="19" /><span
        >1688 工作空间<small>商品发布</small></span
      ><span class="workspace-index">01</span>
    </div>
    <div class="nav-label">工作台</div>
    <nav class="topnav" aria-label="主导航">
      <RouterLink
        v-for="link in links.slice(0, 3)"
        :key="link.path"
        :to="link.path"
        :class="['nav-item', { active: active(link) }]"
        :aria-current="active(link) ? 'page' : undefined"
        :aria-label="link.label"
        :title="sidebarCollapsed ? link.label : undefined"
        ><UiIcon :name="link.icon" /><span>{{ link.label }}</span></RouterLink
      >
      <div class="nav-label resources-label">管理与资源</div>
      <RouterLink
        to="/operations"
        :class="['nav-item', { active: route.name === 'operations' }]"
        aria-label="运营配置"
        :title="sidebarCollapsed ? '运营配置' : undefined"
        ><UiIcon name="SlidersHorizontal" /><span>运营配置</span></RouterLink
      >
      <RouterLink
        to="/help"
        :class="['nav-item', { active: route.name === 'help' }]"
        aria-label="使用教程"
        :title="sidebarCollapsed ? '使用教程' : undefined"
        ><UiIcon name="BookOpen" /><span>使用教程</span></RouterLink
      >
    </nav>
    <div class="sidebar-bottom">
      <div class="sidebar-caption">
        <span class="small-square"></span>让商品，准备就绪。
      </div>
      <button
        class="nav-item"
        type="button"
        aria-label="联系客服"
        :title="sidebarCollapsed ? '联系客服' : undefined"
        @click="showContact"
      >
        <UiIcon name="Headphones" /><span>联系客服</span
        ><UiIcon name="ArrowUpRight" :size="15" /></button
      ><a
        class="nav-item"
        href="https://app.1688.com/"
        target="_blank"
        rel="noopener noreferrer"
        aria-label="更多工具"
        :title="sidebarCollapsed ? '更多工具' : undefined"
        ><UiIcon name="Box" /><span>更多工具</span
        ><UiIcon name="ArrowUpRight" :size="15"
      /></a>
      <div class="sidebar-foot">
        <span>上架工作室</span><span>商品发布</span>
      </div>
    </div>
  </aside>
  <header class="topbar studio-topbar">
    <div class="breadcrumb">
      <button
        type="button"
        class="icon-button desktop-sidebar-toggle"
        :aria-label="sidebarCollapsed ? '展开侧边栏' : '收起侧边栏'"
        :data-tooltip="sidebarCollapsed ? '展开侧边栏' : '收起侧边栏'"
        :aria-expanded="!sidebarCollapsed"
        aria-controls="studio-navigation"
        @click="sidebarCollapsed = !sidebarCollapsed"
      >
        <UiIcon :name="sidebarCollapsed ? 'PanelLeftOpen' : 'PanelLeftClose'" />
      </button>
      <button
        ref="menuButton"
        class="icon-button mobile-menu-button"
        aria-label="打开导航"
        data-tooltip="打开导航"
        aria-controls="studio-navigation"
        :aria-expanded="mobileMenu"
        @click="mobileMenu = !mobileMenu"
      >
        <UiIcon name="Menu" /></button
      ><span class="breadcrumb-root">工作空间</span
      ><UiIcon
        class="breadcrumb-divider"
        name="ChevronRight"
        :size="14"
      /><span>{{ currentLabel }}</span>
    </div>
    <div class="topbar-actions">
      <nav class="marketplace-support" aria-label="帮助与服务">
        <RouterLink to="/help">使用教程</RouterLink
        ><button type="button" id="contact-support" @click="showContact">
          联系客服</button
        ><a
          class="marketplace-link"
          href="https://app.1688.com/"
          target="_blank"
          rel="noopener noreferrer"
          >更多工具<UiIcon name="ArrowUpRight" :size="12"
        /></a>
      </nav>
      <span class="user-mark" aria-label="上架工作室">上</span>
    </div>
  </header>
  <dialog
    ref="contact"
    class="marketplace-contact-dialog preview-dialog"
    id="marketplace-contact-dialog"
    aria-labelledby="contact-title"
    @click="
      (e) => {
        if (e.target === contact) contact.close();
      }
    "
  >
    <header class="marketplace-contact-head dialog-head">
      <h2 id="contact-title">联系客服</h2>
      <button
        type="button"
        class="marketplace-contact-close icon-button"
        aria-label="关闭客服窗口"
        data-tooltip="关闭"
        @click="contact.close()"
      >
        <UiIcon name="X" />
      </button>
    </header>
    <div class="marketplace-contact-body support-dialog-body">
      <span class="support-symbol"
        ><UiIcon name="Headphones" :size="28"
      /></span>
      <p>客服电话</p>
      <a class="support-phone" href="tel:18886004398">18886004398</a>
      <p class="muted">客服时间 09:00-18:30</p>
      <a class="button primary marketplace-call" href="tel:18886004398"
        ><UiIcon name="Headphones" :size="18" />拨打客服电话</a
      >
    </div>
  </dialog>
</template>
