// 任务列表页 - 对接真实后端 API

const { createApp, ref, computed, onMounted } = Vue;
const _iconsLib = window.ElementPlusIconsVue;

// 本地存储管理任务列表（localStorage）
const TaskStorage = {
  KEY: '1688_task_list',

  getAll() {
    const data = localStorage.getItem(this.KEY);
    return data ? JSON.parse(data) : [];
  },

  add(taskId) {
    const tasks = this.getAll();
    if (!tasks.includes(taskId)) {
      tasks.unshift(taskId); // 新任务放前面
      localStorage.setItem(this.KEY, JSON.stringify(tasks));
    }
  },

  remove(taskId) {
    const tasks = this.getAll().filter(id => id !== taskId);
    localStorage.setItem(this.KEY, JSON.stringify(tasks));
  },
};

const App = {
  components: { AppSidebar, ShopSelector },
  setup() {
    const loading = ref(false);
    const tasks = ref([]);
    const selectedShopId = ref('');

    const counts = computed(() => ({
      total: tasks.value.length,
      running: tasks.value.filter(t => ['WORKFLOWS_RUNNING','ASSET_PREPARING','PUBLISHING','RESULTS_READY','CONTEXT_READY'].includes(t.state)).length,
      published: tasks.value.filter(t => t.state === 'PUBLISHED').length,
      needsAttention: tasks.value.filter(t => t.state === 'PUBLISH_UNKNOWN').length,
    }));

    // 加载任务列表
    async function loadTasks() {
      loading.value = true;
      try {
        const taskIds = TaskStorage.getAll();

        // 并发获取所有任务详情
        const results = await Promise.allSettled(
          taskIds.map(id => window.API.getTask(id))
        );

        // 过滤成功的任务，失败的从存储中移除
        const validTasks = [];
        results.forEach((result, index) => {
          if (result.status === 'fulfilled') {
            const task = result.value;
            validTasks.push({
              id: task.job_id,
              state: task.state,
              item: task.published_offer_id || '—',
              created: formatTime(task.created_at),
              updated: formatTime(task.updated_at),
              revision: task.revision,
            });
          } else {
            // 任务不存在或出错，从存储中移除
            console.warn(`任务 ${taskIds[index]} 加载失败:`, result.reason);
            TaskStorage.remove(taskIds[index]);
          }
        });

        tasks.value = validTasks;
      } catch (error) {
        ElementPlus.ElMessage.error(`加载任务列表失败: ${error.message}`);
      } finally {
        loading.value = false;
      }
    }

    // 格式化时间戳为友好格式
    function formatTime(timestamp) {
      if (!timestamp) return '—';
      const date = new Date(timestamp);
      const now = new Date();
      const isToday = date.toDateString() === now.toDateString();

      if (isToday) {
        return date.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' });
      } else {
        return date.toLocaleDateString('zh-CN', { month: '2-digit', day: '2-digit' }) + ' ' +
               date.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' });
      }
    }

    function openTask(id) {
      location.href = `task.html?id=${id}`;
    }

    // 刷新任务列表
    function refresh() {
      loadTasks();
    }

    // 组件挂载时加载
    onMounted(() => {
      loadTasks();
    });

    function handleShopChange(shopId) {
      console.log('店铺切换:', shopId);
      selectedShopId.value = shopId;
      // 店铺切换后可以重新加载任务列表（如果需要按店铺过滤）
    }

    return { STATE_META, loading, tasks, counts, openTask, refresh, selectedShopId, handleShopChange };
  },
  template: `
    <div class="app-shell">
      <app-sidebar active="tasks" />
      <div class="main-area">
        <shop-selector v-model="selectedShopId" @change="handleShopChange" />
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
