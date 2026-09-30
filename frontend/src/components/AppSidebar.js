// Listing Command 顶部导航：保持昨天确认的产品发布工作台视觉结构。
// Workspace / Control 分组语义保留在导航契约中；桌面端呈现为顶部导航。

const AppSidebar = {
  props: { active: { type: String, required: true } },
  setup() {
    function go(route) {
      window.__APP_ROUTER__.push(route);
    }

    return { go };
  },
  template: `
    <header class="topbar command-rail" aria-label="主导航">
      <button type="button" class="brand sidebar-button" @click="go('/tasks')" aria-label="返回商品任务">
        <span class="brand-mark">LC</span>
        <span><strong class="brand-name">LISTING COMMAND</strong><small class="brand-sub">商品发布指挥台</small></span>
      </button>
      <nav class="topnav">
        <button type="button" class="topnav-link sidebar-button" :class="{active: active==='tasks'}"
                :aria-current="active==='tasks' ? 'page' : null" @click="go('/tasks')">
          商品任务
        </button>
        <button type="button" class="topnav-link sidebar-button" :class="{active: active==='create'}"
                :aria-current="active==='create' ? 'page' : null" @click="go('/create')">
          创建任务
        </button>
        <button type="button" class="topnav-link sidebar-button" :class="{active: active==='operations-config'}"
                :aria-current="active==='operations-config' ? 'page' : null" @click="go('/operations')">
          运营配置
        </button>
      </nav>
      <div class="topbar-meta"><span class="service-pill"><i aria-hidden="true"></i>服务在线</span><span class="profile" aria-label="当前用户 BL">BL</span></div>
    </header>
  `,
};

window.AppSidebar = AppSidebar;
