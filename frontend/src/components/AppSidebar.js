// 生产侧边栏：只保留第一版上线页面，所有跳转交给 Vue Router。

const AppSidebar = {
  props: { active: { type: String, required: true } },
  setup() {
    function go(route) {
      window.__APP_ROUTER__.push(route);
    }

    return { go };
  },
  template: `
    <aside class="sidebar" aria-label="主导航">
      <button type="button" class="sidebar-brand sidebar-button" @click="go('/tasks')">
        <span>1688 自动上架控制台</span>
      </button>
      <nav class="sidebar-nav">
        <button type="button" class="sidebar-nav-item sidebar-button" :class="{active: active==='tasks'}"
                :aria-current="active==='tasks' ? 'page' : null" @click="go('/tasks')">
          <el-icon><Tickets /></el-icon> 任务列表
        </button>
        <button type="button" class="sidebar-nav-item sidebar-button" :class="{active: active==='new-task'}"
                :aria-current="active==='new-task' ? 'page' : null" @click="go('/create')">
          <el-icon><CirclePlus /></el-icon> 新建任务
        </button>
        <button type="button" class="sidebar-nav-item sidebar-button" :class="{active: active==='operations-config'}"
                :aria-current="active==='operations-config' ? 'page' : null" @click="go('/operations')">
          <el-icon><Setting /></el-icon> 运营配置
        </button>
        <button type="button" class="sidebar-nav-item sidebar-button" :class="{active: active==='shops'}"
                :aria-current="active==='shops' ? 'page' : null" @click="go('/shops')">
          <el-icon><Shop /></el-icon> 店铺管理
        </button>
      </nav>
      <div class="sidebar-foot">第一版生产控制台</div>
    </aside>
  `,
};

window.AppSidebar = AppSidebar;
