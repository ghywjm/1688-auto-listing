// 任务列表页：服务端筛选、稳定分页和三路工作流执行摘要。

const { createApp, ref, computed, onMounted, onBeforeUnmount } = Vue;

const RUNNING_STATES = new Set([
  'CONTEXT_READY',
  'WORKFLOWS_RUNNING',
  'RESULTS_READY',
  'ASSET_PREPARING',
  'PUBLISHING',
]);

const WORKFLOW_LABELS = {
  title: '标题',
  images: '图片',
  attributes: '属性',
};

function createTaskListApp() {
  return {
    components: { AppSidebar: window.AppSidebar },
    setup() {
      const loading = ref(false);
      const tasks = ref([]);
      const query = ref('');
      const stateFilter = ref('');
      const page = ref(1);
      const pageSize = ref(20);
      const total = ref(0);
      const serviceError = ref('');
      const deletingIds = ref(new Set());
      let requestController = null;

      const stateOptions = computed(() => Object.entries(window.STATE_META).map(
        ([value, meta]) => ({ value, label: meta.label })
      ));

      const counts = computed(() => ({
        total: total.value,
        running: tasks.value.filter(task => RUNNING_STATES.has(task.state)).length,
        published: tasks.value.filter(task => task.state === 'PUBLISHED').length,
        needsAttention: tasks.value.filter(
          task => ['WORKFLOW_FAILED', 'PUBLISH_UNKNOWN'].includes(task.state)
        ).length,
      }));

      function stateMeta(state) {
        return window.STATE_META[state] || { label: state || '未知状态', type: 'info' };
      }

      function workflowRows(workflows = {}) {
        return Object.entries(WORKFLOW_LABELS).map(([key, label]) => {
          const summary = workflows[key] || {};
          return {
            key,
            label,
            status: summary.status || 'NOT_STARTED',
            attempts: Number(summary.attempts_used || 0),
            maxAttempts: Number(summary.max_attempts || 3),
          };
        });
      }

      function mapTask(task) {
        return {
          id: task.task_id,
          state: task.state,
          item: task.published_item_id || '—',
          created: window.formatTime(task.created_at),
          updated: window.formatTime(task.updated_at),
          revision: task.revision,
          lastError: task.last_error,
          workflows: workflowRows(task.workflows),
          canDelete: task.can_delete,
          deleteBlockReason: task.delete_block_reason,
        };
      }

      async function loadTasks({ resetPage = false } = {}) {
        if (resetPage) page.value = 1;
        if (requestController) requestController.abort();
        const activeController = new AbortController();
        requestController = activeController;
        loading.value = true;

        try {
          const response = await window.API.listTasks({
            taskId: query.value.trim(),
            state: stateFilter.value,
            page: page.value,
            pageSize: pageSize.value,
            signal: activeController.signal,
          });
          tasks.value = response.items.map(mapTask);
          total.value = response.total;
          serviceError.value = '';
        } catch (error) {
          if (!activeController.signal.aborted) {
            serviceError.value = error.message || '无法连接任务服务';
          }
        } finally {
          if (requestController === activeController) {
            requestController = null;
            loading.value = false;
          }
        }
      }

      function openTask(id) {
        window.__APP_ROUTER__.push({ name: 'task', params: { taskId: id } });
      }

      function createTask() {
        window.__APP_ROUTER__.push({ name: 'create' });
      }

      function setDeleting(id, deleting) {
        const next = new Set(deletingIds.value);
        if (deleting) next.add(id);
        else next.delete(id);
        deletingIds.value = next;
      }

      async function confirmDelete(row) {
        if (!row.canDelete || deletingIds.value.has(row.id)) return;
        try {
          const { value } = await ElementPlus.ElMessageBox.prompt(
            `该操作将删除后端任务状态、状态事件、输入素材和本地产物；不会删除 1688 店铺商品。正在运行的远程工作流无法撤销，但远程工作流结果将被忽略。请输入任务 ID：${row.id}`,
            '确认删除任务',
            {
              confirmButtonText: '删除',
              cancelButtonText: '取消',
              confirmButtonClass: 'el-button--danger',
              inputPlaceholder: row.id,
              inputValidator: input => input === row.id || '请输入完整任务 ID',
              type: 'warning',
              closeOnClickModal: false,
            },
          );
          setDeleting(row.id, true);
          await window.API.deleteTask(row.id, {
            confirmation: value,
            expectedRevision: row.revision,
          });
          ElementPlus.ElMessage.success(`任务 ${row.id} 已删除`);
          if (tasks.value.length === 1 && page.value > 1) page.value -= 1;
          await loadTasks();
        } catch (error) {
          if (error === 'cancel' || error === 'close') return;
          ElementPlus.ElMessage.error(`删除任务失败：${error.message || error}`);
          if (error?.status === 409) await loadTasks();
        } finally {
          setDeleting(row.id, false);
        }
      }

      function applyFilters() {
        loadTasks({ resetPage: true });
      }

      function clearFilters() {
        query.value = '';
        stateFilter.value = '';
        loadTasks({ resetPage: true });
      }

      function changePage(nextPage) {
        page.value = nextPage;
        loadTasks();
      }

      onMounted(loadTasks);
      onBeforeUnmount(() => requestController?.abort());

      return {
        loading,
        tasks,
        query,
        stateFilter,
        stateOptions,
        page,
        pageSize,
        total,
        serviceError,
        deletingIds,
        counts,
        stateMeta,
        openTask,
        createTask,
        confirmDelete,
        applyFilters,
        clearFilters,
        changePage,
        refresh: loadTasks,
      };
    },
    template: `
      <div class="app-shell">
        <app-sidebar active="tasks" />
        <main class="main-area">
          <div class="container">
            <header class="task-list-header">
              <div>
                <h1 class="page-title">任务列表</h1>
                <p class="page-sub">服务端记录全部任务；标题、图片、属性三路工作流每路最多执行 3 次</p>
              </div>
              <div class="task-list-actions">
                <el-button class="touch-target" @click="refresh" :loading="loading" aria-label="刷新任务列表">
                  <el-icon style="margin-right:5px"><Refresh /></el-icon>刷新
                </el-button>
                <el-button class="touch-target" type="primary" @click="createTask">
                  <el-icon style="margin-right:5px"><Plus /></el-icon>新建任务
                </el-button>
              </div>
            </header>

            <el-row :gutter="14" class="task-stat-grid">
              <el-col :xs="12" :sm="6">
                <el-card shadow="never" :body-style="{padding:'16px 18px'}">
                  <div class="task-stat-label">全部任务</div>
                  <div class="task-stat-value mono">{{ counts.total }}</div>
                </el-card>
              </el-col>
              <el-col :xs="12" :sm="6">
                <el-card shadow="never" :body-style="{padding:'16px 18px'}">
                  <div class="task-stat-label"><el-icon><Clock /></el-icon>当前页进行中</div>
                  <div class="task-stat-value mono" style="color:var(--s-blue)">{{ counts.running }}</div>
                </el-card>
              </el-col>
              <el-col :xs="12" :sm="6">
                <el-card shadow="never" :body-style="{padding:'16px 18px'}">
                  <div class="task-stat-label">当前页已发布</div>
                  <div class="task-stat-value mono" style="color:var(--s-green)">{{ counts.published }}</div>
                </el-card>
              </el-col>
              <el-col :xs="12" :sm="6">
                <el-card shadow="never" :body-style="{padding:'16px 18px'}">
                  <div class="task-stat-label"><el-icon><Warning /></el-icon>当前页需介入</div>
                  <div class="task-stat-value mono" style="color:var(--s-red)">{{ counts.needsAttention }}</div>
                </el-card>
              </el-col>
            </el-row>

            <el-card shadow="never" :body-style="{padding:'0'}" v-loading="loading">
              <form class="task-filter-bar" @submit.prevent="applyFilters">
                <el-input
                  v-model="query"
                  clearable
                  aria-label="按任务 ID 搜索"
                  placeholder="搜索任务 ID"
                  style="width:260px"
                  @clear="applyFilters"
                />
                <el-select
                  v-model="stateFilter"
                  clearable
                  aria-label="按任务状态筛选"
                  placeholder="全部状态"
                  style="width:200px"
                  @clear="applyFilters"
                >
                  <el-option v-for="option in stateOptions" :key="option.value" :label="option.label" :value="option.value" />
                </el-select>
                <el-button class="touch-target" type="primary" native-type="submit">查询</el-button>
                <el-button class="touch-target" @click="clearFilters">重置</el-button>
                <span class="task-filter-result">共 {{ total }} 条服务端记录</span>
              </form>

              <div v-if="serviceError && !tasks.length && !loading" class="service-state" role="alert"><strong>服务暂不可用</strong><p>{{ serviceError }}</p><el-button @click="refresh">重新连接</el-button></div>
              <el-table v-else :data="tasks" @row-click="row => openTask(row.id)" style="cursor:pointer" row-key="id">
                <el-table-column label="任务 ID" min-width="190">
                  <template #default="{row}">
                    <span class="mono" style="font-weight:500">{{ row.id }}</span>
                  </template>
                </el-table-column>
                <el-table-column label="状态" width="170">
                  <template #default="{row}">
                    <el-tag :type="stateMeta(row.state).type" effect="light" size="small">
                      <el-icon v-if="row.state==='PUBLISH_UNKNOWN'" style="margin-right:3px;vertical-align:-2px"><Warning /></el-icon>
                      {{ stateMeta(row.state).label }}
                    </el-tag>
                  </template>
                </el-table-column>
                <el-table-column label="工作流执行次数" min-width="245">
                  <template #default="{row}">
                    <div class="workflow-attempts" aria-label="三路工作流执行次数">
                      <span v-for="workflow in row.workflows" :key="workflow.key" class="workflow-attempt-item">
                        {{ workflow.label }} <strong class="mono">{{ workflow.attempts }}/{{ workflow.maxAttempts }}</strong>
                      </span>
                    </div>
                  </template>
                </el-table-column>
                <el-table-column label="已发布商品" width="145">
                  <template #default="{row}"><span class="mono task-muted">{{ row.item }}</span></template>
                </el-table-column>
                <el-table-column label="更新时间" width="150">
                  <template #default="{row}"><span class="mono task-muted">{{ row.updated }}</span></template>
                </el-table-column>
                <el-table-column label="操作" width="205" align="right">
                  <template #default="{row}">
                    <el-button class="touch-target" size="small" @click.stop="openTask(row.id)" :aria-label="'查看任务 ' + row.id + ' 详情'">查看详情</el-button>
                    <span
                      @click.stop
                      :title="row.deleteBlockReason || '删除本地任务记录'"
                      style="display:inline-block;margin-left:8px"
                    >
                      <el-button
                        class="touch-target"
                        size="small"
                        type="danger"
                        plain
                        :disabled="!row.canDelete"
                        :loading="deletingIds.has(row.id)"
                        :aria-label="row.deleteBlockReason || ('删除任务 ' + row.id)"
                        @click.stop="confirmDelete(row)"
                      >删除</el-button>
                    </span>
                  </template>
                </el-table-column>
              </el-table>
              <div v-if="!loading && !serviceError && tasks.length === 0" class="task-queue-empty"><strong>当前队列为空</strong><p>没有找到任务，可调整筛选条件或新建任务。</p><el-button type="primary" @click="createTask">创建任务</el-button></div>
              <div v-if="total > pageSize" class="task-pagination">
                <el-pagination
                  background
                  layout="total, prev, pager, next"
                  :current-page="page"
                  :page-size="pageSize"
                  :total="total"
                  @current-change="changePage"
                />
              </div>
            </el-card>
          </div>
        </main>
      </div>
    `,
  };
}

window.createTaskListApp = createTaskListApp;
