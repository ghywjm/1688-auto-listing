// 任务详情页逻辑
// 显示任务的完整信息、状态流程、工作流结果

const { createApp, ref, reactive, computed, onMounted, onUnmounted } = Vue;

// 主流程步骤定义
const MAIN_FLOW = [
  'CREATED', 'CONTEXT_READY', 'WORKFLOWS_RUNNING', 'RESULTS_READY',
  'DRAFT_READY', 'ASSET_PREPARING', 'READY_FOR_PUBLISH', 'PUBLISHING', 'PUBLISHED',
];

const STEP_LABEL = {
  CREATED: '创建任务',
  CONTEXT_READY: '上下文就绪',
  WORKFLOWS_RUNNING: '三路工作流',
  RESULTS_READY: '结果汇合',
  DRAFT_READY: '草稿就绪',
  ASSET_PREPARING: '图片/视频上传',
  READY_FOR_PUBLISH: '发布参数就绪',
  PUBLISHING: '发布中',
  PUBLISHED: '已发布',
};

function createTaskDetailApp() {
  return {
    components: { AppSidebar: window.AppSidebar },
    setup() {
      const loading = ref(true);
      const task = ref(null);
      const pipelineStatus = ref(null);
      const error = ref(null);
      const refreshTimer = ref(null);
      const intelligentDetailDialog = ref(false);
      const intelligentDetailLoading = ref(false);
      const editorUrl = ref(null);
      const editorWindow = ref(null);

      // SPA 使用路由参数；查询参数仅作为旧链接兼容回退。
      const taskId = window.__APP_ROUTER__.currentRoute.value.params.taskId
        || new URLSearchParams(location.search).get('id');

      function goToTasks() {
        window.__APP_ROUTER__.push({ name: 'tasks' });
      }

      // 计算当前进度
      const currentStep = computed(() => {
        if (!task.value) return 0;
        return MAIN_FLOW.indexOf(task.value.state);
      });

      // 是否正在运行中
      const isRunning = computed(() => {
        if (!task.value) return false;
        return ['WORKFLOWS_RUNNING', 'ASSET_PREPARING', 'PUBLISHING'].includes(task.value.state);
      });

      // 加载任务详情
      async function loadTask() {
        if (!taskId) {
          error.value = '缺少任务 ID';
          loading.value = false;
          return;
        }

        try {
          const [taskData, statusData] = await Promise.all([
            window.API.getTask(taskId),
            window.API.getFullPipelineStatus(taskId).catch(() => null),
          ]);
          task.value = taskData;
          pipelineStatus.value = statusData;
          error.value = null;
        } catch (err) {
          error.value = err.message;
          task.value = null;
        } finally {
          loading.value = false;
        }
      }

      // 刷新任务
      async function refresh() {
        await loadTask();
        ElementPlus.ElMessage.success('已刷新');
      }

      // 自动刷新（运行中的任务）
      function startAutoRefresh() {
        if (refreshTimer.value) return;
        refreshTimer.value = setInterval(() => {
          if (isRunning.value) {
            loadTask();
          } else {
            stopAutoRefresh();
          }
        }, 10000); // 每 10 秒刷新
      }

      function stopAutoRefresh() {
        if (refreshTimer.value) {
          clearInterval(refreshTimer.value);
          refreshTimer.value = null;
        }
      }

      // 格式化工作流数据（来自 full-pipeline status）
      const workflows = computed(() => {
        const s = pipelineStatus.value;
        if (!s) return [];
        return [
          { key: 'title', label: '百炼标题', status: s.title_status },
          { key: 'images', label: 'Coze 图片', status: s.image_status },
          { key: 'attribute', label: '百炼属性', status: s.task_state },
        ];
      });

      const workflowStatusType = (status) => {
        if (status === 'COMPLETED' || status === 'DRAFT_READY') return 'success';
        if (status === 'RUNNING' || status === 'QUEUED' || status === 'CREATED') return 'warning';
        if (status === 'FAILED') return 'danger';
        return 'info';
      };

      // 格式化属性列表
      const attributes = computed(() => {
        return task.value?.draft?.attributes || [];
      });

      // 格式化 SKU 列表
      const skus = computed(() => {
        return task.value?.draft?.skus || [];
      });

      // 图片统计
      const imageStats = computed(() => {
        const imgs = task.value?.draft?.images || {};
        return {
          main: imgs.main || 0,
          detail: imgs.detail || 0,
          sku: imgs.sku || 0,
        };
      });

      // 视频信息
      const videos = computed(() => {
        return task.value?.draft?.videos || {};
      });

      // 组件挂载
      onMounted(() => {
        loadTask().then(() => {
          if (isRunning.value) {
            startAutoRefresh();
          }
        });
      });

      // 打开智能详情页编辑器
      async function openIntelligentDetail() {
        intelligentDetailLoading.value = true;
        try {
          const result = await window.API.initIntelligentDetail(taskId);
          editorUrl.value = result.editor_url;
          intelligentDetailDialog.value = true;

          // 在新窗口打开编辑器
          editorWindow.value = window.open(result.editor_url, '_blank', 'width=1200,height=800');

          ElementPlus.ElMessage.success('已打开编辑器，编辑完成后请点击"保存并提交"');
        } catch (err) {
          ElementPlus.ElMessage.error('初始化失败: ' + err.message);
        } finally {
          intelligentDetailLoading.value = false;
        }
      }

      // 监听编辑器 PostMessage（从 1688 编辑器返回 HTML）
      function handleEditorMessage(event) {
        // 这里接收来自 1688 编辑器的 PostMessage
        if (event.data && event.data.type === 'intelligent-detail-content') {
          submitIntelligentDetail(event.data.pageId, event.data.recogniseId, event.data.content);
        }
      }

      // 手动提交智能详情页内容
      async function submitIntelligentDetail(pageId, recogniseId, content) {
        try {
          await window.API.submitIntelligentDetail(taskId, {
            page_id: pageId,
            recognise_id: recogniseId,
            page_content: content,
          });

          ElementPlus.ElMessage.success('智能详情页已保存');
          intelligentDetailDialog.value = false;
          if (editorWindow.value) {
            editorWindow.value.close();
          }
          await loadTask();
        } catch (err) {
          ElementPlus.ElMessage.error('保存失败: ' + err.message);
        }
      }

      // 关闭弹窗
      function closeIntelligentDetail() {
        intelligentDetailDialog.value = false;
        if (editorWindow.value) {
          editorWindow.value.close();
        }
      }

      // 组件挂载时监听 PostMessage
      onMounted(() => {
        window.addEventListener('message', handleEditorMessage);
      });

      // 组件卸载
      onUnmounted(() => {
        stopAutoRefresh();
        window.removeEventListener('message', handleEditorMessage);
        if (editorWindow.value) {
          editorWindow.value.close();
        }
      });

      return {
        STATE_META: window.STATE_META,
        MAIN_FLOW,
        STEP_LABEL,
        loading,
        task,
        error,
        taskId,
        currentStep,
        isRunning,
        workflows,
        workflowStatusType,
        attributes,
        skus,
        imageStats,
        videos,
        refresh,
        formatTime: window.formatTime,
        formatDateTime: window.formatDateTime,
        intelligentDetailDialog,
        intelligentDetailLoading,
        editorUrl,
        openIntelligentDetail,
        closeIntelligentDetail,
        goToTasks,
      };
    },
    template: `
      <div class="app-shell">
        <app-sidebar active="tasks" />
        <div class="main-area">
          <div class="container">
            <!-- 顶部面包屑和操作 -->
            <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:20px">
              <div>
                <div class="breadcrumb">
                  <a href="#/tasks" @click.prevent="goToTasks">任务列表</a> / 任务详情
                </div>
                <div style="display:flex;align-items:center;gap:12px">
                  <div class="page-title mono">{{ taskId }}</div>
                  <el-tag v-if="task" :type="STATE_META[task.state].type" effect="light">
                    {{ STATE_META[task.state].label }}
                  </el-tag>
                </div>
              </div>
              <div style="display:flex;gap:10px">
                <el-button @click="refresh" :loading="loading">
                  <el-icon style="margin-right:5px"><Refresh /></el-icon>刷新
                </el-button>
                <el-button v-if="isRunning" type="primary" disabled>
                  <el-icon class="is-loading" style="margin-right:5px"><Loading /></el-icon>
                  进行中（自动刷新）
                </el-button>
              </div>
            </div>

            <!-- 错误提示 -->
            <el-alert v-if="error" type="error" :closable="false" style="margin-bottom:20px">
              <template #title>加载失败: {{ error }}</template>
            </el-alert>

            <!-- 加载中 -->
            <div v-if="loading && !task" v-loading="true" style="min-height:400px"></div>

            <!-- 任务详情 -->
            <template v-if="task">
              <!-- 进度条 -->
              <el-card shadow="never" style="margin-bottom:16px">
                <el-steps :active="currentStep" align-center>
                  <el-step v-for="step in MAIN_FLOW" :key="step" :title="STEP_LABEL[step]" />
                </el-steps>
              </el-card>

              <!-- 基本信息 -->
              <el-row :gutter="16" style="margin-bottom:16px">
                <el-col :span="12">
                  <el-card shadow="never">
                    <template #header><strong>基本信息</strong></template>
                    <el-descriptions :column="1" border>
                      <el-descriptions-item label="任务 ID">
                        <span class="mono">{{ task.task_id }}</span>
                      </el-descriptions-item>
                      <el-descriptions-item label="状态">
                        <el-tag :type="STATE_META[task.state].type" effect="light">
                          {{ STATE_META[task.state].label }}
                        </el-tag>
                      </el-descriptions-item>
                      <el-descriptions-item label="版本">
                        <span class="mono">{{ task.revision }}</span>
                      </el-descriptions-item>
                      <el-descriptions-item label="创建时间">
                        {{ formatDateTime(task.created_at) }}
                      </el-descriptions-item>
                      <el-descriptions-item label="更新时间">
                        {{ formatDateTime(task.updated_at) }}
                      </el-descriptions-item>
                      <el-descriptions-item label="已发布商品" v-if="task.published_item_id">
                        <span class="mono">{{ task.published_item_id }}</span>
                      </el-descriptions-item>
                    </el-descriptions>
                  </el-card>
                </el-col>

                <el-col :span="12">
                  <el-card shadow="never">
                    <template #header><strong>工作流状态</strong></template>
                    <div v-if="workflows.length === 0" style="color:var(--fg-subtle);font-size:13px">暂无数据</div>
                    <div v-for="wf in workflows" :key="wf.key"
                         style="display:flex;align-items:center;gap:10px;padding:8px 0;border-bottom:1px solid var(--border-light)">
                      <span style="flex:1;font-size:14px">{{ wf.label }}</span>
                      <el-tag :type="workflowStatusType(wf.status)" size="small" effect="plain">
                        {{ wf.status || 'UNKNOWN' }}
                      </el-tag>
                    </div>
                  </el-card>
                </el-col>
              </el-row>

              <!-- 草稿内容 -->
              <el-card shadow="never" v-if="task.draft" style="margin-bottom:16px">
                <template #header><strong>草稿内容</strong></template>

                <!-- 属性 -->
                <div class="subhead">属性</div>
                <el-table :data="attributes" size="small">
                  <el-table-column label="属性名" prop="name" width="200" />
                  <el-table-column label="值" prop="value" />
                  <el-table-column label="必填" width="80" align="center">
                    <template #default="{row}">
                      <el-tag v-if="row.required" type="danger" size="small" effect="plain">必填</el-tag>
                      <span v-else style="color:var(--fg-subtle)">—</span>
                    </template>
                  </el-table-column>
                </el-table>

                <!-- SKU -->
                <div class="subhead">SKU 列表</div>
                <el-table :data="skus" size="small">
                  <el-table-column label="规格" prop="key" />
                  <el-table-column label="价格" width="120">
                    <template #default="{row}">
                      <span class="mono">¥{{ row.price }}</span>
                    </template>
                  </el-table-column>
                  <el-table-column label="库存" width="120">
                    <template #default="{row}">
                      <span class="mono">{{ row.stock }}</span>
                    </template>
                  </el-table-column>
                </el-table>

                <!-- 图片统计 -->
                <div class="subhead">图片</div>
                <div style="display:flex;gap:20px">
                  <div><strong>主图:</strong> {{ imageStats.main }} 张</div>
                  <div><strong>详情图:</strong> {{ imageStats.detail }} 张</div>
                  <div><strong>SKU 图:</strong> {{ imageStats.sku }} 张</div>
                </div>

                <!-- 视频 -->
                <div class="subhead" v-if="Object.keys(videos).length > 0">视频</div>
                <div v-for="(video, key) in videos" :key="key" style="margin-bottom:8px">
                  <strong>{{ key }}:</strong>
                  <span class="mono" style="margin-left:8px">{{ video.videoId }}</span>
                  <span style="color:var(--fg-muted);margin-left:8px">{{ video.source }}</span>
                </div>

                <!-- 智能详情页 -->
                <div class="subhead">智能详情页</div>
                <div style="display:flex;align-items:center;gap:16px">
                  <div v-if="task.draft.intelligent_detail?.page_content">
                    <el-tag type="success" effect="plain">已配置</el-tag>
                    <span style="margin-left:8px;color:var(--fg-muted)">
                      更新时间: {{ formatDateTime(task.draft.intelligent_detail.last_updated) }}
                    </span>
                  </div>
                  <div v-else>
                    <el-tag type="info" effect="plain">未配置</el-tag>
                    <span style="margin-left:8px;color:var(--fg-muted)">将使用传统图文详情</span>
                  </div>
                  <el-button
                    size="small"
                    type="primary"
                    @click="openIntelligentDetail"
                    :loading="intelligentDetailLoading"
                  >
                    {{ task.draft.intelligent_detail?.page_content ? '重新编辑' : '配置智能详情页' }}
                  </el-button>
                </div>
              </el-card>

              <!-- 智能详情页编辑弹窗 -->
              <el-dialog
                v-model="intelligentDetailDialog"
                title="智能详情页编辑器"
                width="80%"
                :close-on-click-modal="false"
                @close="closeIntelligentDetail"
              >
                <el-alert type="info" :closable="false" style="margin-bottom:16px">
                  <p>1. 编辑器已在新窗口打开，请在新窗口中完成编辑</p>
                  <p>2. 编辑完成后，如果编辑器支持 PostMessage，内容会自动保存</p>
                  <p>3. 如果没有自动保存，请关闭此窗口后手动刷新页面查看</p>
                </el-alert>
                <div v-if="editorUrl" style="padding:12px;background:var(--bg-code);border-radius:4px">
                  <div style="font-size:13px;color:var(--fg-muted);margin-bottom:8px">编辑器地址:</div>
                  <div class="mono" style="font-size:12px;word-break:break-all">{{ editorUrl }}</div>
                </div>
                <template #footer>
                  <el-button @click="closeIntelligentDetail">关闭</el-button>
                </template>
              </el-dialog>

              <!-- 错误信息 -->
              <el-card shadow="never" v-if="task.payload?.issues?.length > 0">
                <template #header><strong>问题</strong></template>
                <el-alert v-for="(issue, index) in task.payload.issues"
                          :key="index"
                          :type="issue.severity === 'error' ? 'error' : 'warning'"
                          :title="issue.message"
                          :closable="false"
                          style="margin-bottom:8px" />
              </el-card>
            </template>
          </div>
        </div>
      </div>
    `,
  };
}

// 导出供 HTML 使用
window.createTaskDetailApp = createTaskDetailApp;
