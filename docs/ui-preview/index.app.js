// 静态预览专用：Vue 3 + Element Plus（CDN），所有数据为示例，不发起网络请求。

const { createApp, ref, computed } = Vue;
const _iconsLib = window.ElementPlusIconsVue;

const ALL_TASKS = [
  { id: 'JOB-2026-0801-001', state: 'PUBLISHED',         item: '968812345678', created: '08-01 09:12', updated: '08-01 09:47' },
  { id: 'JOB-2026-0801-002', state: 'WORKFLOWS_RUNNING',  item: '—',            created: '08-01 10:03', updated: '08-01 10:05' },
  { id: 'JOB-2026-0801-003', state: 'READY_FOR_PUBLISH',  item: '—',            created: '08-01 10:20', updated: '08-01 10:41' },
  { id: 'JOB-2026-0801-004', state: 'PUBLISH_UNKNOWN',    item: '—',            created: '07-31 16:55', updated: '07-31 17:02' },
  { id: 'JOB-2026-0801-005', state: 'DRAFT_READY',        item: '—',            created: '08-01 11:02', updated: '08-01 11:15' },
  { id: 'JOB-2026-0801-006', state: 'PUBLISHING',         item: '—',            created: '08-01 11:30', updated: '08-01 11:32' },
  { id: 'JOB-2026-0801-007', state: 'PUBLISHED',          item: '968812349911', created: '07-31 09:00', updated: '07-31 09:38' },
  { id: 'JOB-2026-0801-008', state: 'CONTEXT_READY',      item: '—',            created: '08-01 12:00', updated: '08-01 12:00' },
  { id: 'JOB-2026-0801-009', state: 'PUBLISH_REJECTED',   item: '—',            created: '07-30 14:20', updated: '07-30 14:44' },
  { id: 'JOB-2026-0801-010', state: 'PUBLISHED',          item: '968812350102', created: '07-30 08:10', updated: '07-30 08:50' },
];

const App = {
  components: { AppSidebar },
  setup() {
    const currentTaskId = ref(null);
    const tasks = ref(ALL_TASKS);

    const counts = computed(() => ({
      total: tasks.value.length,
      running: tasks.value.filter(t => ['WORKFLOWS_RUNNING','ASSET_PREPARING','PUBLISHING','RESULTS_READY','CONTEXT_READY'].includes(t.state)).length,
      published: tasks.value.filter(t => t.state === 'PUBLISHED').length,
      needsAttention: tasks.value.filter(t => t.state === 'PUBLISH_UNKNOWN').length,
    }));

    function openTask(id) { location.href = `task.html?id=${id}`; }

    return { STATE_META, currentTaskId, tasks, counts, openTask };
  },
  template: `
    <div class="app-shell">
      <app-sidebar active="tasks" />
      <div class="main-area">
        <div class="container">
          <div style="display:flex;align-items:flex-end;justify-content:space-between;margin-bottom:20px">
            <div>
              <div class="page-title">任务列表</div>
              <div class="page-sub">标题 / 图片 / 属性三路工作流并行执行，全部完成后汇合草稿并发布</div>
            </div>
            <el-button type="primary" @click="location.href='new-task.html'">
              <el-icon style="margin-right:5px"><Plus /></el-icon>新建任务
            </el-button>
          </div>

          <el-row :gutter="14" style="margin-bottom:24px">
            <el-col :span="6">
              <el-card shadow="never" :body-style="{padding:'16px 18px'}">
                <div style="font-size:12px;color:var(--fg-muted)">全部任务</div>
                <div class="mono" style="font-size:26px;font-weight:600;margin-top:6px">{{ counts.total }}</div>
              </el-card>
            </el-col>
            <el-col :span="6">
              <el-card shadow="never" :body-style="{padding:'16px 18px'}">
                <div style="font-size:12px;color:var(--fg-muted);display:flex;align-items:center;gap:6px"><el-icon><Clock /></el-icon>进行中</div>
                <div class="mono" style="font-size:26px;font-weight:600;margin-top:6px;color:var(--s-blue)">{{ counts.running }}</div>
              </el-card>
            </el-col>
            <el-col :span="6">
              <el-card shadow="never" :body-style="{padding:'16px 18px'}">
                <div style="font-size:12px;color:var(--fg-muted)">已发布</div>
                <div class="mono" style="font-size:26px;font-weight:600;margin-top:6px;color:var(--s-green)">{{ counts.published }}</div>
              </el-card>
            </el-col>
            <el-col :span="6">
              <el-card shadow="never" :body-style="{padding:'16px 18px'}">
                <div style="font-size:12px;color:var(--fg-muted);display:flex;align-items:center;gap:6px"><el-icon><Warning /></el-icon>需人工介入</div>
                <div class="mono" style="font-size:26px;font-weight:600;margin-top:6px;color:var(--s-red)">{{ counts.needsAttention }}</div>
              </el-card>
            </el-col>
          </el-row>

          <el-card shadow="never" :body-style="{padding:'0'}">
            <el-table :data="tasks" @row-click="row => openTask(row.id)" style="cursor:pointer">
              <el-table-column label="任务 ID" min-width="200">
                <template #default="{row}"><span class="mono" style="font-weight:500">{{ row.id }}</span></template>
              </el-table-column>
              <el-table-column label="状态" width="200">
                <template #default="{row}">
                  <el-tag :type="STATE_META[row.state].type" effect="light" size="small">
                    <el-icon v-if="row.state==='PUBLISH_UNKNOWN'" style="margin-right:3px;vertical-align:-2px"><Warning /></el-icon>
                    {{ STATE_META[row.state].label }}
                  </el-tag>
                </template>
              </el-table-column>
              <el-table-column label="已发布商品" width="160"><template #default="{row}"><span class="mono" style="color:var(--fg-subtle)">{{ row.item }}</span></template></el-table-column>
              <el-table-column label="创建时间" width="140"><template #default="{row}"><span class="mono" style="color:var(--fg-subtle);font-size:12.5px">{{ row.created }}</span></template></el-table-column>
              <el-table-column label="更新时间" width="140"><template #default="{row}"><span class="mono" style="color:var(--fg-subtle);font-size:12.5px">{{ row.updated }}</span></template></el-table-column>
              <el-table-column width="110" align="right">
                <template #default="{row}"><el-button size="small" @click.stop="openTask(row.id)">查看详情</el-button></template>
              </el-table-column>
            </el-table>
          </el-card>
        </div>
      </div>
    </div>
  `,
};

const app = createApp(App);
app.use(ElementPlus);
app.component('AppSidebar', AppSidebar);
for (const [key, component] of Object.entries(_iconsLib)) {
  app.component(key, component);
}
app.mount('#app');
