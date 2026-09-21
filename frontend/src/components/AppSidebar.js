// Listing Command 共享导航：只展示当前真实可用的生产页面。

const AppSidebar = {
  props: { active: { type: String, required: true } },
  setup() {
    function go(route) {
      window.__APP_ROUTER__.push(route);
    }

    return { go };
  },
  template: `
    <aside class="sidebar command-rail" aria-label="主导航">
      <button type="button" class="sidebar-brand sidebar-button" @click="go('/tasks')" aria-label="返回商品任务">
        <span class="sidebar-brand-mark">1688</span>
        <span class="sidebar-brand-copy">
          <strong>Listing Command</strong>
          <small>商品发布指挥台</small>
        </span>
      </button>
      <div class="sidebar-section-label">Workspace</div>
      <nav class="sidebar-nav">
        <button type="button" class="sidebar-nav-item sidebar-button" :class="{active: active==='tasks'}"
                :aria-current="active==='tasks' ? 'page' : null" @click="go('/tasks')">
          <el-icon><Tickets /></el-icon><span>商品任务</span>
        </button>
        <button type="button" class="sidebar-nav-item sidebar-button" :class="{active: active==='create'}"
                :aria-current="active==='create' ? 'page' : null" @click="go('/create')">
          <el-icon><CirclePlus /></el-icon><span>创建任务</span>
        </button>
      </nav>
      <div class="sidebar-section-label">Control</div>
      <nav class="sidebar-nav sidebar-nav-control">
        <button type="button" class="sidebar-nav-item sidebar-button" :class="{active: active==='operations-config'}"
                :aria-current="active==='operations-config' ? 'page' : null" @click="go('/operations')">
          <el-icon><Setting /></el-icon><span>运营配置</span>
        </button>
      </nav>
      <div class="sidebar-foot">
        <span class="sidebar-foot-mark">BL</span>
        <span class="sidebar-foot-copy"><strong>本地工作区</strong><small>生产链路</small></span>
      </div>
    </aside>
  `,
};

window.AppSidebar = AppSidebar;
