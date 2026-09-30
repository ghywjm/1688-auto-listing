// 任务详情页逻辑
// 显示任务的完整信息、状态流程、工作流结果

const { createApp, ref, computed, onMounted, onUnmounted } = Vue;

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
      const error = ref(null);
      const refreshTimer = ref(null);
      const workflowAction = ref(null);
      const stopping = ref(false);
      const assembling = ref(false);
      const partialEditing = ref(false);
      const partialSaving = ref(false);
      const partialTitle = ref('');
      const partialAttributes = ref({});
      const preparingPayload = ref(false);
      const publishDialog = ref(false);
      const publishing = ref(false);
      const confirmation = ref('');
      const validationIssues = ref([]);
      const preparedPayload = ref(null);
      const publishResult = ref(null);
      const intelligentDetailDialog = ref(false);
      const intelligentDetailLoading = ref(false);
      const intelligentDetailDowngrading = ref(false);
      const editorUrl = ref(null);
      const editorWindow = ref(null);
      const editorOrigin = ref(null);
      const expectedRecogniseId = ref(null);
      const agentSession = ref(null);
      const agentRun = ref(null);
      const agentEvents = ref([]);
      const pendingInteractions = ref([]);
      const agentContextLoading = ref(false);
      const agentContextError = ref(null);

      // SPA 使用路由参数；查询参数仅作为旧链接兼容回退。
      const route = window.__APP_ROUTER__.currentRoute.value;
      const taskId = route.params.taskId
        || new URLSearchParams(location.search).get('id');
      const sessionId = route.query.session || '';
      const runId = ref(route.query.run || '');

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
        return !error.value && shouldAutoRefresh.value;
      });

      const shouldAutoRefresh = computed(() => {
        if (!task.value || task.value.automation_halted) return false;
        if (task.value.state === 'READY_FOR_PUBLISH') return Boolean(task.value.auto_publish);
        return [
          'CONTEXT_READY', 'WORKFLOWS_RUNNING', 'RESULTS_READY', 'DRAFT_READY',
          'ASSET_PREPARING', 'PUBLISHING',
        ].includes(task.value.state);
      });

      const canUseManualRecovery = computed(() => (
        !task.value?.auto_publish || task.value?.automation_halted
      ));
      const canAssemble = computed(() => (
        task.value?.state === 'RESULTS_READY' && canUseManualRecovery.value
      ));
      const canStop = computed(() => (
        ['CONTEXT_READY', 'WORKFLOWS_RUNNING', 'WORKFLOW_FAILED'].includes(task.value?.state)
      ));
      const canEditIntelligentDetail = computed(() => task.value?.state === 'DRAFT_READY');
      const canPreparePayload = computed(() => (
        ['DRAFT_READY', 'ASSET_PREPARING'].includes(task.value?.state)
        && canUseManualRecovery.value
      ));
      const canPublish = computed(() => (
        task.value?.state === 'READY_FOR_PUBLISH' && !task.value?.auto_publish
      ));
      const expectedConfirmation = computed(() => `PUBLISH-${taskId}`);
      const confirmationMatches = computed(() => confirmation.value.trim() === expectedConfirmation.value);

      // 加载任务详情
      async function loadTask() {
        if (!taskId) {
          error.value = '缺少任务 ID';
          loading.value = false;
          return;
        }

        try {
          const taskData = await window.API.getTask(taskId);
          task.value = taskData;
          if (!partialEditing.value && taskData.draft && !taskData.draft.confirmed) {
            partialTitle.value = taskData.draft.selected_title || '';
            partialAttributes.value = Object.fromEntries(
              Object.entries(taskData.draft.attributes || {}).map(([name, item]) => [
                name,
                item.text || (item.value == null ? '' : String(item.value)),
              ])
            );
          }
          error.value = null;
          if (['ASSET_PREPARING', 'READY_FOR_PUBLISH', 'PUBLISHING', 'PUBLISHED', 'PUBLISH_REJECTED', 'PUBLISH_UNKNOWN'].includes(taskData.state)) {
            await loadValidation();
          }
        } catch (err) {
          error.value = err.message;
        } finally {
          loading.value = false;
        }
      }

      // 只读取后端已协调的任务事实。
      async function refresh() {
        await Promise.all([loadTask(), loadAgentContext()]);
        scheduleAutoRefresh();
        ElementPlus.ElMessage.success('已刷新');
      }

      // 前台 10 秒、后台 30 秒，终态停止轮询。
      function scheduleAutoRefresh() {
        stopAutoRefresh();
        if (!shouldAutoRefresh.value) return;
        refreshTimer.value = setTimeout(async () => {
          await Promise.all([loadTask(), loadAgentContext()]);
          scheduleAutoRefresh();
        }, document.hidden ? 30000 : 10000);
      }

      const recentAgentEvents = computed(() => [...agentEvents.value].reverse().slice(0, 8));
      const hasAgentContext = computed(() => Boolean(sessionId || runId.value));

      function agentStatusType(status) {
        if (status === 'COMPLETED') return 'success';
        if (['PENDING', 'RUNNING', 'EXECUTING'].includes(status)) return 'warning';
        if (['WAITING_USER', 'WAITING_EXTERNAL', 'WAITING_FOR_USER'].includes(status)) return 'info';
        if (['FAILED', 'ERROR', 'CANCELLED'].includes(status)) return 'danger';
        return 'info';
      }

      async function loadAgentContext() {
        if (!hasAgentContext.value) return;
        agentContextLoading.value = true;
        const requests = [];
        const keys = [];
        if (sessionId) {
          keys.push('session', 'events', 'interactions');
          requests.push(
            window.API.getAgentSession(sessionId),
            window.API.getAgentEvents(sessionId),
            window.API.getPendingInteractions(sessionId),
          );
        }
        if (runId.value) {
          keys.push('run');
          requests.push(window.API.getAgentRun(runId.value));
        }
        const results = await Promise.allSettled(requests);
        const errors = [];
        results.forEach((result, index) => {
          if (result.status === 'rejected') {
            errors.push(`${keys[index]}: ${result.reason?.message || result.reason}`);
            return;
          }
          if (keys[index] === 'session') agentSession.value = result.value;
          if (keys[index] === 'events') agentEvents.value = result.value;
          if (keys[index] === 'interactions') pendingInteractions.value = result.value;
          if (keys[index] === 'run') agentRun.value = result.value;
        });
        agentContextError.value = errors.length ? errors.join('；') : null;
        agentContextLoading.value = false;
      }

      async function resolveInteraction(interaction) {
        try {
          let body;
          if (interaction.type === 'HUMAN_ACTION') {
            const peerTaskId = interaction.options?.find(option => option.peer_task_id)?.peer_task_id;
            if (!peerTaskId) throw new Error('交互中缺少同行任务 ID');
            body = { peer_task_id: peerTaskId };
          } else if (interaction.type === 'CONFIRMATION') {
            await ElementPlus.ElMessageBox.confirm(
              '确认后 Agent 将继续正式发布流程。',
              '确认继续发布',
              { type: 'warning', confirmButtonText: '确认继续' },
            );
            body = { confirmed: true };
          } else {
            throw new Error('当前交互需要在对应业务页面处理');
          }
          const started = await window.API.resolveAgentInteraction(
            sessionId,
            interaction.interaction_id,
            body,
          );
          runId.value = started.run_id;
          await window.__APP_ROUTER__.replace({
            name: 'task',
            params: { taskId },
            query: { ...route.query, session: sessionId, run: runId.value },
          });
          await loadAgentContext();
          scheduleAutoRefresh();
          ElementPlus.ElMessage.success('已恢复 Agent 执行');
        } catch (error) {
          if (error !== 'cancel' && error !== 'close') {
            ElementPlus.ElMessage.error(`恢复执行失败：${error.message || error}`);
          }
        }
      }

      function stopAutoRefresh() {
        if (refreshTimer.value) {
          clearTimeout(refreshTimer.value);
          refreshTimer.value = null;
        }
      }

      function handleVisibilityChange() {
        scheduleAutoRefresh();
      }

      async function confirmStop() {
        try {
          await ElementPlus.ElMessageBox.confirm(
            '停止后后端将不再查询或重试该任务；已提交到外部平台的执行可能仍会完成，但迟到结果不会写回。',
            '确认停止任务',
            { type: 'warning', confirmButtonText: '停止任务' },
          );
          stopping.value = true;
          await window.API.stopTask(taskId, task.value.revision);
          stopAutoRefresh();
          await loadTask();
          ElementPlus.ElMessage.success('任务已停止');
        } catch (err) {
          if (err !== 'cancel' && err !== 'close') {
            ElementPlus.ElMessage.error(`停止任务失败：${err.message || err}`);
          }
        } finally {
          stopping.value = false;
        }
      }

      // 三路执行事实直接来自 v2 任务响应。
      const workflows = computed(() => {
        const summaries = task.value?.workflows || {};
        return [
          { key: 'title', label: '百炼标题' },
          { key: 'images', label: 'Coze 图片' },
          { key: 'attributes', label: '百炼属性' },
        ].map(item => {
          const summary = summaries[item.key] || {};
          const status = summary.status || 'NOT_STARTED';
          return {
            ...item,
            status,
            remoteId: summary.remote_id || null,
            attemptsUsed: summary.attempts_used || 0,
            remainingAttempts: summary.remaining_attempts ?? 3,
            maxAttempts: summary.max_attempts || 3,
            lastError: summary.last_error || null,
            canRetry: ['CONTEXT_READY', 'WORKFLOWS_RUNNING'].includes(task.value?.state)
              && ['NOT_STARTED', 'FAILED', 'CANCELLED'].includes(status)
              && (summary.remaining_attempts ?? 3) > 0,
          };
        });
      });

      const workflowStatusType = (status) => {
        if (status === 'COMPLETED' || status === 'DRAFT_READY') return 'success';
        if (status === 'RUNNING' || status === 'QUEUED' || status === 'CREATED') return 'warning';
        if (status === 'FAILED' || status === 'CANCELLED' || status === 'INVALID') return 'danger';
        return 'info';
      };

      async function retryWorkflow(workflow) {
        workflowAction.value = workflow.key;
        try {
          if (workflow.key === 'title') {
            await window.API.submitTitleFromDirectory(taskId, taskId);
          } else if (workflow.key === 'images') {
            await window.API.submitImagesFromDirectory(taskId, taskId);
          } else {
            await window.API.submitAttributesFromDirectory(taskId, taskId, taskId);
          }
          ElementPlus.ElMessage.success(`${workflow.label}已提交`);
          await loadTask();
          scheduleAutoRefresh();
        } catch (err) {
          ElementPlus.ElMessage.error(`${workflow.label}提交失败：${err.message}`);
        } finally {
          workflowAction.value = null;
        }
      }

      async function assembleDraft() {
        assembling.value = true;
        try {
          await window.API.assembleDraft(taskId);
          ElementPlus.ElMessage.success('草稿组装完成，运营配置已锁定');
          await loadTask();
        } catch (err) {
          ElementPlus.ElMessage.error(`草稿组装失败：${err.message}`);
        } finally {
          assembling.value = false;
        }
      }

      function startPartialEdit() {
        if (!task.value?.draft || task.value.draft.confirmed) return;
        partialTitle.value = task.value.draft.selected_title || '';
        partialAttributes.value = Object.fromEntries(
          Object.entries(task.value.draft.attributes || {}).map(([name, item]) => [
            name,
            item.text || (item.value == null ? '' : String(item.value)),
          ])
        );
        partialEditing.value = true;
      }

      function cancelPartialEdit() {
        partialEditing.value = false;
      }

      async function savePartialDraft(andAssemble = false) {
        if (!task.value?.draft || partialSaving.value) return;
        partialSaving.value = true;
        try {
          await window.API.updatePartialDraft(
            taskId,
            task.value.draft.revision,
            partialTitle.value,
            partialAttributes.value,
          );
          partialEditing.value = false;
          await loadTask();
          if (andAssemble) {
            await window.API.assembleDraft(taskId);
            ElementPlus.ElMessage.success('草稿组装完成，运营配置已锁定');
            await loadTask();
          } else {
            ElementPlus.ElMessage.success('草稿修改已保存');
          }
        } catch (err) {
          ElementPlus.ElMessage.error(`保存草稿失败：${err.message || err}`);
          await loadTask();
        } finally {
          partialSaving.value = false;
        }
      }

      function normalizeIssue(issue) {
        if (typeof issue === 'string') {
          return { code: 'VALIDATION', field: '', message: issue, severity: 'error' };
        }
        return {
          code: issue.code || 'VALIDATION',
          field: issue.field || '',
          message: issue.message || String(issue),
          severity: issue.severity || 'error',
        };
      }

      async function loadValidation() {
        try {
          validationIssues.value = (await window.API.getValidation(taskId)).map(normalizeIssue);
        } catch (_) {
          // 校验产物尚未生成时保持已有页面数据，不覆盖主任务加载结果。
        }
      }

      async function preparePayload() {
        preparingPayload.value = true;
        validationIssues.value = [];
        try {
          preparedPayload.value = await window.API.preparePayload(taskId);
          await loadTask();
          ElementPlus.ElMessage.success('图片与视频已准备完成，发布参数校验通过');
        } catch (err) {
          if (Array.isArray(err.issues) && err.issues.length) {
            validationIssues.value = err.issues.map(normalizeIssue);
          } else if (Array.isArray(err.detail)) {
            validationIssues.value = err.detail.map(normalizeIssue);
          } else {
            validationIssues.value = [normalizeIssue(err.message)];
          }
          await loadValidation();
          await loadTask();
          ElementPlus.ElMessage.error('发布参数准备失败，请按问题列表修正后续跑');
        } finally {
          preparingPayload.value = false;
        }
      }

      function openPublishDialog() {
        confirmation.value = '';
        publishDialog.value = true;
      }

      async function publishTask() {
        if (!confirmationMatches.value || !canPublish.value) return;
        publishing.value = true;
        try {
          publishResult.value = await window.API.publishTask(taskId, confirmation.value);
          publishDialog.value = false;
          await loadTask();
          ElementPlus.ElMessage.success('商品已发布');
        } catch (err) {
          publishDialog.value = false;
          await loadTask();
          if (task.value?.state === 'PUBLISH_UNKNOWN') {
            ElementPlus.ElMessage.warning('发布结果未知，已禁止再次发布，请先到 1688 后台人工核查');
          } else {
            ElementPlus.ElMessage.error(`发布失败：${err.message}`);
          }
        } finally {
          publishing.value = false;
        }
      }

      // 格式化属性列表
      const attributes = computed(() => {
        return Object.entries(task.value?.draft?.attributes || {}).map(([name, attribute]) => ({
          ...attribute,
          name,
          displayValue: attribute.text || attribute.value,
        }));
      });

      // 格式化 SKU 列表
      const skus = computed(() => {
        return task.value?.draft?.skus || [];
      });

      // 图片统计
      const imageStats = computed(() => {
        const imgs = task.value?.draft?.images || {};
        return {
          main: imgs.main_images?.length || 0,
          detail: imgs.detail_images?.length || 0,
          sku: imgs.sku_images?.length || 0,
        };
      });

      // 视频信息
      const videos = computed(() => {
        const value = task.value?.draft?.videos || {};
        const result = [];
        const mainSource = value.main_video_local_path || value.main_video_url;
        const introSource = value.intro_video_local_path || value.intro_video_url;
        if (mainSource) result.push({ key: 'main', label: '主图视频', source: mainSource });
        if (introSource) result.push({ key: 'intro', label: '介绍视频', source: introSource });
        return result;
      });

      // 组件挂载
      onMounted(() => {
        Promise.all([loadTask(), loadAgentContext()]).then(() => {
          scheduleAutoRefresh();
        });
      });

      // 打开智能详情页编辑器
      async function openIntelligentDetail() {
        intelligentDetailLoading.value = true;
        try {
          const result = await window.API.initIntelligentDetail(taskId);
          editorUrl.value = result.editor_url;
          editorOrigin.value = new URL(result.editor_url).origin;
          expectedRecogniseId.value = result.recognise_id;
          intelligentDetailDialog.value = true;

          // 在新窗口打开编辑器
          editorWindow.value = window.open(result.editor_url, '_blank', 'width=1200,height=800');

          ElementPlus.ElMessage.success('已打开编辑器，编辑完成后请点击"保存并提交"');
        } catch (err) {
          await downgradeIntelligentDetail(`初始化失败: ${err.message}`, false);
          ElementPlus.ElMessage.warning('智能详情页初始化失败，已降级使用传统图文详情');
        } finally {
          intelligentDetailLoading.value = false;
        }
      }

      // 监听编辑器 PostMessage（从 1688 编辑器返回 HTML）
      function handleEditorMessage(event) {
        if (!editorWindow.value || event.source !== editorWindow.value) return;
        if (!editorOrigin.value || event.origin !== editorOrigin.value) return;
        if (!event.data || event.data.type !== 'intelligent-detail-content') return;
        if (event.data.recogniseId !== expectedRecogniseId.value) return;
        if (!event.data.pageId || !event.data.content) return;
        submitIntelligentDetail(event.data.pageId, event.data.recogniseId, event.data.content);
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
          await downgradeIntelligentDetail(`保存失败: ${err.message}`, false);
          ElementPlus.ElMessage.warning('智能详情页保存失败，已降级使用传统图文详情');
        }
      }

      async function downgradeIntelligentDetail(reason = '运营人员主动跳过', notify = true) {
        intelligentDetailDowngrading.value = true;
        try {
          await window.API.downgradeIntelligentDetail(taskId, reason);
          closeIntelligentDetail();
          await loadTask();
          if (notify) ElementPlus.ElMessage.success('已改用传统图文详情，不影响正常发布');
        } catch (err) {
          ElementPlus.ElMessage.error(`记录降级失败：${err.message}`);
        } finally {
          intelligentDetailDowngrading.value = false;
        }
      }

      async function confirmDowngrade() {
        try {
          await ElementPlus.ElMessageBox.confirm(
            '将跳过智能详情页并使用现有详情图，仍可继续准备和发布商品。',
            '确认降级',
            { type: 'warning', confirmButtonText: '使用传统图文详情' },
          );
          await downgradeIntelligentDetail();
        } catch (_) {}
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
        document.addEventListener('visibilitychange', handleVisibilityChange);
      });

      // 组件卸载
      onUnmounted(() => {
        stopAutoRefresh();
        window.removeEventListener('message', handleEditorMessage);
        document.removeEventListener('visibilitychange', handleVisibilityChange);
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
        sessionId,
        runId,
        agentSession,
        agentRun,
        agentEvents,
        recentAgentEvents,
        pendingInteractions,
        agentContextLoading,
        agentContextError,
        hasAgentContext,
        agentStatusType,
        resolveInteraction,
        currentStep,
        isRunning,
        canAssemble,
        canStop,
        canPreparePayload,
        canPublish,
        expectedConfirmation,
        confirmationMatches,
        canEditIntelligentDetail,
        workflows,
        workflowStatusType,
        workflowAction,
        stopping,
        assembling,
        partialEditing,
        partialSaving,
        partialTitle,
        partialAttributes,
        preparingPayload,
        publishDialog,
        publishing,
        confirmation,
        validationIssues,
        preparedPayload,
        publishResult,
        retryWorkflow,
        assembleDraft,
        startPartialEdit,
        cancelPartialEdit,
        savePartialDraft,
        preparePayload,
        openPublishDialog,
        publishTask,
        attributes,
        skus,
        imageStats,
        videos,
        refresh,
        confirmStop,
        formatTime: window.formatTime,
        formatDateTime: window.formatDateTime,
        intelligentDetailDialog,
        intelligentDetailLoading,
        intelligentDetailDowngrading,
        editorUrl,
        openIntelligentDetail,
        closeIntelligentDetail,
        confirmDowngrade,
        goToTasks,
      };
    },
    template: `
      <div class="app-shell">
        <app-sidebar active="tasks" />
        <main class="main-area execution-workspace-page">
          <div class="container execution-workspace-container">
            <!-- 顶部面包屑和操作 -->
            <header class="execution-command-header" style="display:flex;align-items:center;justify-content:space-between;margin-bottom:20px">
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
                <el-button v-if="task?.draft && !task.draft.confirmed && task.state === 'RESULTS_READY' && !partialEditing"
                           @click="startPartialEdit">
                  编辑部分草稿
                </el-button>
                <el-button v-if="partialEditing" @click="cancelPartialEdit" :disabled="partialSaving">
                  取消修改
                </el-button>
                <el-button v-if="partialEditing" type="primary" @click="savePartialDraft(false)" :loading="partialSaving">
                  保存修改
                </el-button>
                <el-button v-if="partialEditing" type="success" @click="savePartialDraft(true)" :loading="partialSaving">
                  保存并组装草稿
                </el-button>
                <el-button v-if="canAssemble" type="primary" @click="assembleDraft" :loading="assembling">
                  组装草稿
                </el-button>
                <el-button v-if="canPreparePayload" type="primary" @click="preparePayload" :loading="preparingPayload">
                  {{ task?.state === 'ASSET_PREPARING' ? '继续准备发布参数' : '准备发布参数' }}
                </el-button>
                <el-button v-if="canPublish" type="danger" @click="openPublishDialog">
                  正式发布
                </el-button>
                <el-button v-if="canStop" type="warning" plain @click="confirmStop" :loading="stopping">
                  停止任务
                </el-button>
                <el-button @click="refresh" :loading="loading">
                  <el-icon style="margin-right:5px"><Refresh /></el-icon>刷新
                </el-button>
                <el-button v-if="isRunning" type="primary" disabled>
                  <el-icon class="is-loading" style="margin-right:5px"><Loading /></el-icon>
                  进行中（自动刷新）
                </el-button>
              </div>
            </header>

            <!-- 错误提示 -->
            <div v-if="error" class="service-state execution-service-error" role="alert"><strong>任务服务暂不可用</strong><p>{{ error }}</p><el-button @click="refresh">重新连接</el-button></div>

            <!-- 加载中 -->
            <div v-if="loading && !task" v-loading="true" style="min-height:400px"></div>

            <!-- 任务详情 -->
            <template v-if="task">
              <section class="run-flow-shell" aria-label="执行工作流">
                <div class="run-flow-canvas">
                  <div class="run-flow-node run-input"><span>01</span><small>Completed / input</small><strong>商品输入</strong><em>主图 · 名称 · 类目</em></div>
                  <div class="run-flow-node run-title"><span>02</span><small>Title capability</small><strong>标题生成</strong><em>{{ task.workflows?.title?.status || 'READY' }}</em></div>
                  <div class="run-flow-node run-attribute"><span>03</span><small>Attribute capability</small><strong>属性填写</strong><em>{{ task.workflows?.attributes?.status || 'READY' }}</em></div>
                  <div class="run-flow-node run-images"><span>04</span><small>Image capability</small><strong>图片处理</strong><em>{{ task.workflows?.images?.status || 'READY' }}</em></div>
                  <div class="run-flow-node run-join"><span>05</span><small>Prepare / draft</small><strong>草稿组装</strong><em>{{ task.state === 'RESULTS_READY' ? 'READY' : task.state }}</em></div>
                  <div class="run-flow-node run-release"><span>06</span><small>Release / gate</small><strong>核验与发布</strong><em>{{ task.auto_publish ? 'AUTO' : 'CONFIRM' }}</em></div>
                  <svg class="run-flow-lines" viewBox="0 0 1000 360" preserveAspectRatio="none" aria-hidden="true"><path d="M165 180 C230 180,240 80,315 80"/><path d="M165 180 C230 180,240 180,315 180"/><path d="M165 180 C230 180,240 280,315 280"/><path d="M485 80 C555 80,570 180,650 180"/><path d="M485 180 C555 180,570 180,650 180"/><path d="M485 280 C555 280,570 180,650 180"/><path d="M815 180 C855 180,865 180,900 180"/></svg>
                </div>
                <aside class="run-flow-inspector"><span>ACTIVE / WORKFLOW</span><h2>三路能力执行</h2><p>标题、属性和图片分别执行，单个节点失败时只恢复当前分支。</p><div><b>Session</b><strong class="mono">{{ sessionId || '—' }}</strong></div><div><b>Run</b><strong class="mono">{{ runId || '—' }}</strong></div><div><b>当前状态</b><strong>{{ STATE_META[task.state]?.label || task.state }}</strong></div></aside>
              </section>
              <el-alert v-if="task.last_error" type="error" :closable="false"
                        :title="task.last_error" style="margin-bottom:16px" />
              <el-alert v-if="task.state === 'PUBLISH_UNKNOWN'" type="warning" :closable="false"
                        title="发布结果未知：禁止再次发布。请先在 1688 卖家后台按任务和时间核查是否已生成商品，再人工处置。"
                        style="margin-bottom:16px" />
              <el-alert v-if="task.state === 'PUBLISH_REJECTED'" type="error" :closable="false"
                        title="1688 已明确拒绝本次发布；请根据错误修正草稿或平台配置后再处理。"
                        style="margin-bottom:16px" />
              <el-alert v-if="task.state === 'ASSET_PREPARING'" type="info" :closable="false"
                        title="图片或视频正在处理，系统会自动继续，无需手动重试。"
                        style="margin-bottom:16px" />
              <el-alert v-if="task.state === 'PUBLISHED' && task.published_item_id" type="success" :closable="false"
                        style="margin-bottom:16px">
                <template #title>
                  发布成功，商品 ID：{{ task.published_item_id }} ·
                  <a :href="task.product_url" target="_blank" rel="noopener noreferrer">查看商品</a>
                </template>
              </el-alert>
              <el-card v-if="hasAgentContext" shadow="never" class="agent-runtime-card">
                <template #header>
                  <div class="agent-runtime-head">
                    <strong>Agent 运行上下文</strong>
                    <el-icon v-if="agentContextLoading" class="is-loading"><Loading /></el-icon>
                  </div>
                </template>
                <el-alert v-if="agentContextError" type="warning" :closable="false" style="margin-bottom:12px"
                          :title="'部分运行信息暂不可用：' + agentContextError" />
                <div class="agent-runtime-grid">
                  <div class="agent-runtime-facts">
                    <div><span>Session</span><b class="mono">{{ sessionId || '—' }}</b></div>
                    <div><span>Session 状态</span><el-tag size="small" :type="agentStatusType(agentSession?.status)" effect="plain">{{ agentSession?.status || '读取中' }}</el-tag></div>
                    <div><span>Run</span><b class="mono">{{ runId || '—' }}</b></div>
                    <div><span>Run 状态</span><el-tag size="small" :type="agentStatusType(agentRun?.status)" effect="plain">{{ agentRun?.status || '读取中' }}</el-tag></div>
                    <div v-if="agentRun?.error" class="agent-runtime-error"><span>运行错误</span><b>{{ agentRun.error }}</b></div>
                  </div>
                  <div class="agent-runtime-events">
                    <div class="agent-runtime-label">最近事件</div>
                    <div v-if="!recentAgentEvents.length" class="task-muted">暂无事件</div>
                    <div v-for="event in recentAgentEvents" :key="event.event_id" class="agent-event-row">
                      <i></i>
                      <span><b>{{ event.event_type }}</b><small>{{ formatDateTime(event.created_at) }}</small></span>
                    </div>
                  </div>
                </div>
                <div v-if="pendingInteractions.length" class="agent-interactions">
                  <div class="agent-runtime-label">等待处理</div>
                  <div v-for="interaction in pendingInteractions" :key="interaction.interaction_id" class="agent-interaction-row">
                    <div><b>{{ interaction.message }}</b><small class="mono">{{ interaction.reason_code }}</small></div>
                    <el-button size="small" type="primary" @click="resolveInteraction(interaction)">
                      {{ interaction.type === 'CONFIRMATION' ? '确认并继续' : '已完成，继续执行' }}
                    </el-button>
                  </div>
                </div>
              </el-card>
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
                      <el-descriptions-item label="发布方式">
                        {{ task.auto_publish ? '后端自动发布' : '人工确认发布' }}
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
                         style="padding:10px 0;border-bottom:1px solid var(--border)">
                      <div style="display:flex;align-items:center;gap:10px">
                        <span style="flex:1;font-size:14px;font-weight:500">{{ wf.label }}</span>
                        <span class="mono" style="font-size:12px;color:var(--fg-muted)">{{ wf.attemptsUsed }}/{{ wf.maxAttempts }} 次</span>
                        <el-tag :type="workflowStatusType(wf.status)" size="small" effect="plain">{{ wf.status }}</el-tag>
                        <el-button v-if="wf.canRetry" size="small" @click="retryWorkflow(wf)"
                                   :loading="workflowAction === wf.key">
                          {{ wf.status === 'NOT_STARTED' ? '启动' : '重试' }}
                        </el-button>
                      </div>
                      <div v-if="wf.remoteId" class="mono" style="font-size:12px;color:var(--fg-muted);margin-top:5px">
                        远程 ID：{{ wf.remoteId }}，剩余 {{ wf.remainingAttempts }} 次
                      </div>
                      <el-alert v-if="wf.lastError" type="error" :closable="false" :title="wf.lastError" style="margin-top:8px" />
                    </div>
                  </el-card>
                </el-col>
              </el-row>

              <!-- 草稿内容 -->
              <el-card shadow="never" v-if="task.draft" style="margin-bottom:16px">
                <template #header><strong>草稿内容</strong></template>

                <div class="subhead">商品标题</div>
                <el-input v-if="partialEditing" v-model="partialTitle" placeholder="请输入商品标题" />
                <div v-else>{{ task.draft.selected_title || '尚未选择标题' }}</div>

                <el-alert v-if="task.draft_issues?.length" type="warning" :closable="false" style="margin-top:12px">
                  <template #title>请补全以下字段后再组装草稿</template>
                  <div v-for="issue in task.draft_issues" :key="issue.field + issue.message" style="margin-top:4px">
                    {{ issue.message }}
                  </div>
                </el-alert>

                <!-- 属性 -->
                <div class="subhead">属性</div>
                <el-table :data="attributes" size="small">
                  <el-table-column label="属性名" prop="name" width="200" />
                  <el-table-column label="值">
                    <template #default="{row}">
                      <el-input v-if="partialEditing" v-model="partialAttributes[row.name]" size="small" placeholder="请输入属性值" />
                      <span v-else>{{ row.displayValue || '尚未填写' }}</span>
                    </template>
                  </el-table-column>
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
                  <el-table-column label="规格" prop="combination_key" />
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
                <div class="subhead">视频</div>
                <div v-if="videos.length === 0" style="color:var(--fg-muted)">未配置视频</div>
                <div v-for="video in videos" :key="video.key" style="margin-bottom:8px">
                  <strong>{{ video.label }}:</strong>
                  <span class="mono" style="color:var(--fg-muted);margin-left:8px;word-break:break-all">{{ video.source }}</span>
                  <el-tag size="small" effect="plain" style="margin-left:8px"
                          :type="['READY_FOR_PUBLISH','PUBLISHED'].includes(task.state) ? 'success' : 'info'">
                    {{ ['READY_FOR_PUBLISH','PUBLISHED'].includes(task.state) ? '已准备' : '待准备时上传' }}
                  </el-tag>
                </div>

                <!-- 智能详情页 -->
                <div class="subhead">智能详情页</div>
                <div style="display:flex;align-items:center;gap:16px;flex-wrap:wrap">
                  <div v-if="task.draft.intelligent_detail?.status === 'completed' && task.draft.intelligent_detail?.page_content">
                    <el-tag type="success" effect="plain">已配置</el-tag>
                    <span style="margin-left:8px;color:var(--fg-muted)">
                      更新时间: {{ formatDateTime(task.draft.intelligent_detail.last_updated) }}
                    </span>
                  </div>
                  <div v-else-if="task.draft.intelligent_detail?.status === 'downgraded'">
                    <el-tag type="warning" effect="plain">已降级</el-tag>
                    <span style="margin-left:8px;color:var(--fg-muted)">
                      使用传统图文详情 · {{ task.draft.intelligent_detail.downgrade_reason }} ·
                      {{ formatDateTime(task.draft.intelligent_detail.downgraded_at) }}
                    </span>
                  </div>
                  <div v-else>
                    <el-tag type="info" effect="plain">未配置</el-tag>
                    <span style="margin-left:8px;color:var(--fg-muted)">可配置智能详情，也可使用传统图文详情</span>
                  </div>
                  <el-button
                    size="small"
                    type="primary"
                    @click="openIntelligentDetail"
                    :loading="intelligentDetailLoading"
                    :disabled="!canEditIntelligentDetail || intelligentDetailDowngrading"
                  >
                    {{ task.draft.intelligent_detail?.page_content ? '重新编辑' : '配置智能详情页' }}
                  </el-button>
                  <el-button
                    v-if="task.draft.intelligent_detail?.status !== 'downgraded'"
                    size="small"
                    @click="confirmDowngrade"
                    :loading="intelligentDetailDowngrading"
                    :disabled="!canEditIntelligentDetail || intelligentDetailLoading"
                  >
                    跳过，使用传统图文详情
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

              <!-- 发布参数校验 -->
              <el-card shadow="never" v-if="validationIssues.length > 0" style="margin-bottom:16px">
                <template #header><strong>发布参数校验问题</strong></template>
                <el-alert v-for="(issue, index) in validationIssues"
                          :key="index"
                          :type="issue.severity === 'error' ? 'error' : 'warning'"
                          :closable="false"
                          style="margin-bottom:8px">
                  <template #title>{{ issue.message }}</template>
                  <div class="mono" style="font-size:12px">{{ issue.code }}<span v-if="issue.field"> · {{ issue.field }}</span></div>
                </el-alert>
              </el-card>

              <el-card shadow="never" v-if="task.state === 'READY_FOR_PUBLISH' && !task.auto_publish" style="margin-bottom:16px">
                <template #header><strong>发布前确认</strong></template>
                <div style="color:var(--fg-muted);font-size:14px">
                  发布参数已绑定当前草稿、运营配置和 Schema 版本。正式发布是外部写操作，提交后不能自动撤销。
                </div>
                <div class="mono" style="margin-top:10px">Payload SHA-256：{{ task.active_payload_sha256 }}</div>
              </el-card>

              <el-dialog v-model="publishDialog" title="确认正式发布" width="520px" :close-on-click-modal="false">
                <el-alert type="warning" :closable="false" style="margin-bottom:16px"
                          title="该操作将向 1688 提交商品。若结果未知，系统会停止并禁止自动重发。" />
                <div style="margin-bottom:8px">请输入确认词：</div>
                <div class="mono" style="margin-bottom:8px">{{ expectedConfirmation }}</div>
                <el-input v-model="confirmation" autocomplete="off" placeholder="输入完整确认词" />
                <template #footer>
                  <el-button @click="publishDialog = false" :disabled="publishing">取消</el-button>
                  <el-button type="danger" @click="publishTask" :loading="publishing" :disabled="!confirmationMatches">
                    确认并发布
                  </el-button>
                </template>
              </el-dialog>
            </template>
          </div>
        </main>
      </div>
    `,
  };
}

// 导出供 HTML 使用
window.createTaskDetailApp = createTaskDetailApp;
