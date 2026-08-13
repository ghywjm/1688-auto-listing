// 共享侧边栏组件 + 跨页面示例数据。静态预览专用，所有数据均为示例，不发起网络请求。

// ---- 全局共享的示例任务列表（跨 index / task / image-review / new-task 复用同一份数据） ----
// STATE_META 已在 state-meta.js 中定义并导出到 window.STATE_META

const RECENT_TASKS = [
  { id: 'JOB-2026-0801-001', state: 'PUBLISHED' },
  { id: 'JOB-2026-0801-004', state: 'DRAFT_READY' },
  { id: 'JOB-2026-0801-005', state: 'READY_FOR_PUBLISH' },
  { id: 'JOB-2026-0801-006', state: 'PUBLISHING' },
  { id: 'JOB-2026-0801-009', state: 'PUBLISH_REJECTED' },
];

// 待人工审核的图片优化任务数（侧边栏徽标用）
const PENDING_IMAGE_REVIEW_COUNT = 2;

const AppSidebar = {
  props: { active: { type: String, required: true } },
  emits: [],
  setup() {
    function go(url) { location.href = url; }
    return { RECENT_TASKS, STATE_META: window.STATE_META, PENDING_IMAGE_REVIEW_COUNT, go };
  },
  template: `
    <div class="sidebar">
      <div class="sidebar-brand" @click="go('index.html')">
        <span>1688 自动上架控制台</span>
      </div>
      <div class="sidebar-nav">
        <div class="sidebar-nav-item" :class="{active: active==='tasks'}" @click="go('index.html')">
          <el-icon><Tickets /></el-icon> 任务列表
        </div>
        <div class="sidebar-nav-item" :class="{active: active==='new-task'}" @click="go('new-task.html')">
          <el-icon><CirclePlus /></el-icon> 新建任务
        </div>
        <div class="sidebar-nav-item" :class="{active: active==='image-review'}" @click="go('image-review.html')">
          <el-icon><Picture /></el-icon> 图片优化
          <span v-if="PENDING_IMAGE_REVIEW_COUNT" class="sidebar-nav-badge">{{ PENDING_IMAGE_REVIEW_COUNT }}</span>
        </div>
        <div class="sidebar-nav-item" :class="{active: active==='operations-config'}" @click="go('operations-config.html')">
          <el-icon><Setting /></el-icon> 运营配置
        </div>
      </div>
      <div class="sidebar-section-label">最近任务</div>
      <div class="sidebar-recent">
        <div v-for="t in RECENT_TASKS" :key="t.id" class="sidebar-recent-item"
             :class="{active: active==='task-detail' && t.id===$root.currentTaskId}"
             @click="go('task.html?id=' + t.id)">
          {{ t.id }}
        </div>
      </div>
      <div class="sidebar-foot">静态预览 · 非真实数据</div>
    </div>
  `,
};

// 导出到全局
window.AppSidebar = AppSidebar;
