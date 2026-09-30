import {
  ASSET_SLOTS,
  NEW_TASK_CACHE_KEY,
  NEW_TASK_PHASES,
  PHASE_COPY,
  assetKey,
  buildCreateSessionPayload,
  buildTaskRoute,
  buildUploadQueue,
  createEmptyDraft,
  nextPendingPhase,
  rawFile,
  serializeDraft,
  validateNewTask,
} from '../features/new-task-state.js';

const { ref, reactive, computed, watch, onMounted, onUnmounted } = Vue;
const CACHE_TTL_MS = 24 * 60 * 60 * 1000;
const VIDEO_MAX_BYTES = 50 * 1024 * 1024;
const MAX_UPLOAD_CONCURRENCY = 3;

function readCache() {
  try {
    const cached = JSON.parse(localStorage.getItem(NEW_TASK_CACHE_KEY) || 'null');
    if (!cached || cached.version !== 2 || Date.now() - cached.timestamp > CACHE_TTL_MS) return null;
    return cached;
  } catch (error) {
    console.warn('创建任务草稿读取失败', error);
    return null;
  }
}

function createNewTaskApp() {
  return {
    components: { AppSidebar: window.AppSidebar },
    setup() {
      const form = reactive(createEmptyDraft());
      const phase = ref(NEW_TASK_PHASES.EDITING);
      const failedPhase = ref('');
      const errorMessage = ref('');
      const fieldErrors = ref({});
      const sessionId = ref('');
      const taskId = ref('');
      const runId = ref('');
      const session = ref(null);
      const remoteAssets = ref([]);
      const uploadProgress = reactive({ completed: 0, total: 0 });
      const uploadStates = reactive({});
      const mainPreviewUrl = ref('');
      const restoring = ref(true);
      const selectedFlowNode = ref('input');
      const flowNodeDetails = {
        input: { kicker: 'Selected / input', title: '商品输入', copy: '只确认商品事实和素材，提交后自动启动三路能力。' },
        title: { kicker: 'Capability / title', title: '标题生成', copy: '使用商品名称、类目和同行证据生成候选标题。' },
        attribute: { kicker: 'Capability / attribute', title: '属性填写', copy: '读取类目 Schema，合并同行属性、聚水潭和固定配置。' },
        images: { kicker: 'Capability / image', title: '图片处理', copy: '图片分支独立执行，外部等待不会阻断标题和属性。' },
        join: { kicker: 'Prepare / draft', title: '草稿组装', copy: '三路结果汇合后检查缺口，生成 ProductDraft。' },
        release: { kicker: 'Release / gate', title: '核验与发布', copy: '发布前确认策略保持节点锁定，审核后再继续。' },
      };
      const selectedFlowDetail = computed(() => flowNodeDetails[selectedFlowNode.value]);

      const slots = ASSET_SLOTS;
      const secondarySlots = ASSET_SLOTS.filter(slot => slot.key !== 'main');
      const isBusy = computed(() => ![
        NEW_TASK_PHASES.EDITING,
        NEW_TASK_PHASES.FAILED,
      ].includes(phase.value));
      const factsLocked = computed(() => Boolean(sessionId.value));
      const activePhase = computed(() => (
        phase.value === NEW_TASK_PHASES.FAILED ? failedPhase.value : phase.value
      ));
      const phaseText = computed(() => PHASE_COPY[phase.value] || PHASE_COPY.editing);
      const assetCount = computed(() => remoteAssets.value.length + buildUploadQueue(form.assets, remoteAssets.value).length);
      const populatedSlotCount = computed(() => slots.filter(slot => slotCount(slot.key) > 0).length);
      const requiredReadyCount = computed(() => (
        Number(Boolean(form.productName.trim()))
        + Number(Boolean(form.categoryIntent.trim()))
        + Number(Boolean(form.skuColors.trim()))
        + Number(slotCount('main') > 0)
        + Number(slotCount('sku') > 0)
      ));
      const effectiveDraft = computed(() => ({
        ...form,
        assets: Object.fromEntries(slots.map(slot => [
          slot.key,
          [
            ...(form.assets[slot.key] || []),
            ...remoteAssets.value.filter(asset => asset.slot === slot.key),
          ],
        ])),
      }));
      const canSubmit = computed(() => (
        !restoring.value && !isBusy.value && Object.keys(validateNewTask(effectiveDraft.value)).length === 0
      ));
      const pendingPhase = computed(() => nextPendingPhase({
        sessionId: sessionId.value,
        taskId: taskId.value,
        runId: runId.value,
        uploadCount: buildUploadQueue(form.assets, remoteAssets.value).length,
      }));
      const taskSummary = computed(() => [
        form.productName.trim() || '未命名商品',
        form.categoryIntent.trim() || '未选择类目',
        form.productCode.trim() || '自动生成任务编号',
      ].join(' · '));
      const launchLabel = computed(() => {
        if (runId.value) return '进入执行工作台';
        if (taskId.value && pendingPhase.value === NEW_TASK_PHASES.STARTING_RUN) return '继续启动商品工作流';
        if (phase.value === NEW_TASK_PHASES.UPLOADING_ASSETS) {
          return `正在上传 ${uploadProgress.completed}/${uploadProgress.total}`;
        }
        if (phase.value === NEW_TASK_PHASES.FAILED) return PHASE_COPY.failed;
        if (phase.value === NEW_TASK_PHASES.EDITING) {
          return canSubmit.value ? '启动商品 Agent' : '检查必要输入后启动';
        }
        return PHASE_COPY[phase.value] || '启动商品 Agent';
      });
      const mainLocalFile = computed(() => form.assets.main[0] || null);
      const mainRemoteFile = computed(() => remoteAssets.value.find(asset => asset.slot === 'main') || null);
      const mainFile = computed(() => mainLocalFile.value || mainRemoteFile.value);
      const mainFileMeta = computed(() => {
        if (!mainFile.value) return 'JPG、PNG 或 WebP';
        return `${fileName(mainFile.value)} · ${formatBytes(fileSize(mainFile.value))}`;
      });

      function persist() {
        try {
          localStorage.setItem(NEW_TASK_CACHE_KEY, JSON.stringify(serializeDraft(form, {
            sessionId: sessionId.value,
            taskId: taskId.value,
            runId: runId.value,
            phase: phase.value,
          })));
        } catch (error) {
          console.warn('创建任务草稿保存失败', error);
        }
      }

      function fileName(file) {
        return file?.original_name || file?.name || rawFile(file)?.name || '未命名文件';
      }

      function fileSize(file) {
        return file?.size_bytes ?? file?.size ?? rawFile(file)?.size ?? 0;
      }

      function formatBytes(value) {
        if (!value) return '0 B';
        if (value < 1024) return `${value} B`;
        if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
        return `${(value / 1024 / 1024).toFixed(1)} MB`;
      }

      function remoteForSlot(slot) {
        return remoteAssets.value.filter(asset => asset.slot === slot);
      }

      function pendingForSlot(slot) {
        return buildUploadQueue({ [slot]: form.assets[slot] || [] }, remoteForSlot(slot));
      }

      function slotCount(slot) {
        return remoteForSlot(slot).length + pendingForSlot(slot).length;
      }

      function slotState(slot) {
        const failed = pendingForSlot(slot).some(item => uploadStates[assetKey(slot, item.file)] === 'error');
        if (failed) return '上传失败';
        const count = slotCount(slot);
        if (!count) return slots.find(item => item.key === slot)?.required ? '必填' : '可选';
        return `${count} 个素材`;
      }

      function slotStateClass(slot) {
        if (pendingForSlot(slot).some(item => uploadStates[assetKey(slot, item.file)] === 'error')) return 'error';
        return slotCount(slot) ? 'ready' : '';
      }

      function uploadStateLabel(slot, file) {
        const state = uploadStates[assetKey(slot, file)];
        return state === 'uploading' ? '上传中' : state === 'error' ? '失败' : '待上传';
      }

      function replaceMainPreview(file) {
        if (mainPreviewUrl.value) URL.revokeObjectURL(mainPreviewUrl.value);
        mainPreviewUrl.value = file ? URL.createObjectURL(rawFile(file)) : '';
      }

      function validateSelectedFile(slot, file) {
        const raw = rawFile(file);
        const isVideo = slot === 'main_video' || slot === 'intro_video';
        if (isVideo && raw.size > VIDEO_MAX_BYTES) return '视频不能超过 50 MB';
        if (!isVideo && !['image/jpeg', 'image/png', 'image/webp'].includes(raw.type)) {
          return '图片仅支持 JPG、PNG 或 WebP';
        }
        return '';
      }

      function selectFiles(slot, event) {
        const config = slots.find(item => item.key === slot);
        const selected = Array.from(event.target.files || []);
        event.target.value = '';
        const valid = [];
        for (const file of selected) {
          const validationError = validateSelectedFile(slot, file);
          if (validationError) ElementPlus.ElMessage.error(`${file.name}：${validationError}`);
          else valid.push(file);
        }
        const existing = config.limit === 1 ? [] : form.assets[slot];
        const merged = [...existing, ...valid];
        const deduplicated = Array.from(new Map(merged.map(file => [assetKey(slot, file), file])).values());
        form.assets[slot] = deduplicated.slice(-config.limit);
        if (slot === 'main') replaceMainPreview(form.assets.main[0]);
        fieldErrors.value = validateNewTask(effectiveDraft.value);
        persist();
      }

      function removeLocalAsset(slot, file) {
        form.assets[slot] = form.assets[slot].filter(item => assetKey(slot, item) !== assetKey(slot, file));
        delete uploadStates[assetKey(slot, file)];
        if (slot === 'main') replaceMainPreview(form.assets.main[0]);
        persist();
      }

      async function removeRemoteAsset(asset) {
        if (!sessionId.value || taskId.value) return;
        try {
          await API.deleteSessionAsset(sessionId.value, asset.asset_id);
          remoteAssets.value = remoteAssets.value.filter(item => item.asset_id !== asset.asset_id);
          form.assets[asset.slot] = (form.assets[asset.slot] || []).filter(
            item => assetKey(asset.slot, item) !== assetKey(asset.slot, asset),
          );
          if (asset.slot === 'main') replaceMainPreview(form.assets.main[0]);
          ElementPlus.ElMessage.success('已删除服务端素材');
          persist();
        } catch (error) {
          ElementPlus.ElMessage.error(error.message);
        }
      }

      async function restoreSession() {
        const cached = readCache();
        if (!cached) {
          restoring.value = false;
          return;
        }
        Object.assign(form, {
          productName: cached.productName || '',
          productCode: cached.productCode || '',
          categoryIntent: cached.categoryIntent || '',
          skuColors: cached.skuColors || '',
          publishPolicy: cached.publishPolicy || 'CONFIRM_BEFORE_PUBLISH',
          albumName: cached.albumName || '1688自动上架',
        });
        sessionId.value = cached.sessionId || '';
        taskId.value = cached.taskId || '';
        runId.value = cached.runId || '';
        if (!sessionId.value) {
          restoring.value = false;
          ElementPlus.ElMessage.success('已恢复未提交的文字草稿');
          return;
        }
        try {
          const [restoredSession, assets] = await Promise.all([
            API.getAgentSession(sessionId.value),
            API.listSessionAssets(sessionId.value),
          ]);
          session.value = restoredSession;
          remoteAssets.value = assets;
          form.skuColors = (
            restoredSession.product_context?.sku_colors || []
          ).join(',') || form.skuColors;
          taskId.value = restoredSession.active_task_id || taskId.value;
          phase.value = NEW_TASK_PHASES.EDITING;
          ElementPlus.ElMessage.success(`已恢复 Session 和 ${assets.length} 个服务端素材`);
        } catch (error) {
          phase.value = NEW_TASK_PHASES.FAILED;
          failedPhase.value = cached.phase || NEW_TASK_PHASES.CREATING_SESSION;
          errorMessage.value = `恢复 Session 失败：${error.message}`;
        } finally {
          restoring.value = false;
          persist();
        }
      }

      async function runUploadPool(queue) {
        uploadProgress.total = queue.length;
        uploadProgress.completed = 0;
        const failures = [];
        let cursor = 0;
        async function worker() {
          while (cursor < queue.length) {
            const current = queue[cursor++];
            const key = assetKey(current.slot, current.file);
            uploadStates[key] = 'uploading';
            try {
              const uploaded = await API.uploadSessionAsset(sessionId.value, current.slot, current.file);
              remoteAssets.value.push(uploaded);
              uploadStates[key] = 'done';
              uploadProgress.completed += 1;
            } catch (error) {
              uploadStates[key] = 'error';
              failures.push({ ...current, error });
            }
          }
        }
        await Promise.all(Array.from(
          { length: Math.min(MAX_UPLOAD_CONCURRENCY, queue.length) },
          () => worker(),
        ));
        if (failures.length) throw new Error(`${failures.length} 个素材上传失败，请检查后继续上传`);
      }

      async function submit() {
        if (pendingPhase.value === NEW_TASK_PHASES.REDIRECTING) {
          goToTask();
          return;
        }
        fieldErrors.value = validateNewTask(effectiveDraft.value);
        if (Object.keys(fieldErrors.value).length) {
          ElementPlus.ElMessage.warning('请先补齐商品名称、类目、SKU 颜色、商品主图和 SKU 图片');
          return;
        }
        errorMessage.value = '';
        try {
          if (!sessionId.value) {
            phase.value = NEW_TASK_PHASES.CREATING_SESSION;
            persist();
            const created = await API.createAgentSession(buildCreateSessionPayload(form));
            sessionId.value = created.session_id;
            session.value = created;
            persist();
          }

          const queue = buildUploadQueue(form.assets, remoteAssets.value);
          if (queue.length) {
            phase.value = NEW_TASK_PHASES.UPLOADING_ASSETS;
            persist();
            await runUploadPool(queue);
            persist();
          }

          if (!taskId.value) {
            phase.value = NEW_TASK_PHASES.COMMITTING;
            persist();
            const committed = await API.commitAgentSession(sessionId.value, {
              album_name: form.albumName.trim() || null,
            });
            taskId.value = committed.task_id;
            persist();
          }

          if (!runId.value) {
            phase.value = NEW_TASK_PHASES.STARTING_RUN;
            persist();
            try {
              const started = await API.startAgentRun(sessionId.value, { user_instruction: '' });
              runId.value = started.run_id;
              persist();
            } catch (error) {
              if (error.status !== 409) throw error;
              ElementPlus.ElMessage.info('该 Session 已有运行中的工作流，正在进入工作台');
            }
          }

          phase.value = NEW_TASK_PHASES.REDIRECTING;
          persist();
          goToTask();
        } catch (error) {
          failedPhase.value = phase.value;
          phase.value = NEW_TASK_PHASES.FAILED;
          errorMessage.value = error.message;
          persist();
        }
      }

      function goToTask() {
        if (!taskId.value) return;
        window.__APP_ROUTER__.push(buildTaskRoute(taskId.value, sessionId.value, runId.value));
      }

      function goToTasks() {
        window.__APP_ROUTER__.push({ name: 'tasks' });
      }

      async function startOver() {
        try {
          if (sessionId.value && !taskId.value) await API.cancelAgentSession(sessionId.value);
        } catch (error) {
          if (error.status !== 404 && error.status !== 409) {
            ElementPlus.ElMessage.error(error.message);
            return;
          }
        }
        localStorage.removeItem(NEW_TASK_CACHE_KEY);
        if (mainPreviewUrl.value) URL.revokeObjectURL(mainPreviewUrl.value);
        Object.assign(form, createEmptyDraft());
        sessionId.value = '';
        taskId.value = '';
        runId.value = '';
        session.value = null;
        remoteAssets.value = [];
        phase.value = NEW_TASK_PHASES.EDITING;
        failedPhase.value = '';
        errorMessage.value = '';
        fieldErrors.value = {};
      }

      watch(
        () => [form.productName, form.productCode, form.categoryIntent, form.skuColors, form.publishPolicy, form.albumName],
        () => {
          if (Object.keys(fieldErrors.value).length) {
            fieldErrors.value = validateNewTask(effectiveDraft.value);
          }
          persist();
        },
      );
      onMounted(restoreSession);
      onUnmounted(() => {
        if (mainPreviewUrl.value) URL.revokeObjectURL(mainPreviewUrl.value);
      });

      return {
        form, phase, activePhase, phaseText, errorMessage, fieldErrors,
        sessionId, taskId, runId, remoteAssets, uploadProgress, restoring,
        isBusy, factsLocked, slots, secondarySlots, assetCount,
        populatedSlotCount, requiredReadyCount, canSubmit, taskSummary,
        launchLabel, mainPreviewUrl, mainFile, mainFileMeta, assetKey,
        fileName, fileSize, formatBytes, remoteForSlot, pendingForSlot,
        slotCount, slotState, slotStateClass, uploadStateLabel, selectFiles,
        removeLocalAsset, removeRemoteAsset, submit, goToTask, goToTasks, startOver,
        selectedFlowNode, selectedFlowDetail,
      };
    },
    template: `
      <div class="app-shell">
        <app-sidebar active="create"></app-sidebar>
        <main class="main-area new-task-page">
          <header class="new-task-topbar">
            <div class="new-task-crumbs">
              <button type="button" @click="goToTasks">商品任务</button><span>/</span><strong>创建任务</strong>
            </div>
            <div class="new-task-top-actions">
              <span v-if="sessionId" class="new-task-session-ref mono">{{ sessionId }}</span>
              <el-button @click="goToTasks">返回任务</el-button>
            </div>
          </header>

          <div class="new-task-stage">
            <section class="listing-flow-shell" aria-label="商品发布工作流">
              <div class="listing-flow-canvas">
                <svg class="listing-flow-lines" viewBox="0 0 1000 520" preserveAspectRatio="none" aria-hidden="true">
                  <path d="M180 260 C230 260, 236 125, 320 125" /><path class="branch" d="M180 260 C235 260, 248 260, 320 260" /><path class="branch" d="M180 260 C230 260, 236 395, 320 395" /><path d="M495 125 C555 125, 560 260, 640 260" /><path d="M495 260 C555 260, 570 260, 640 260" /><path d="M495 395 C555 395, 560 260, 640 260" /><path class="future" d="M814 260 C850 260, 855 260, 870 260" />
                </svg>
                <button v-for="node in [{key:'input',label:'商品输入',copy:'主图 · 名称 · 类目 · SKU',kind:'Input',status:'Ready'},{key:'title',label:'标题生成',copy:'同行标题与商品上下文',kind:'Capability',status:'Ready'},{key:'attribute',label:'属性填写',copy:'类目 Schema 与同行属性',kind:'Capability',status:'Ready'},{key:'images',label:'图片处理',copy:'主图与素材生成',kind:'Capability',status:'Ready'},{key:'join',label:'草稿组装',copy:'汇合三路结果，检查缺口',kind:'Prepare',status:'Queued'},{key:'release',label:'核验与发布',copy:'发布前确认策略',kind:'Release',status:'Locked'}]" :key="node.key" type="button" class="listing-flow-node" :class="[node.key, {selected:selectedFlowNode===node.key}]" @click="selectedFlowNode=node.key"><span class="listing-flow-node-icon">{{ node.key === 'input' ? '01' : node.key === 'title' ? '02' : node.key === 'attribute' ? '03' : node.key === 'images' ? '04' : node.key === 'join' ? '05' : '06' }}</span><span class="listing-flow-node-kicker">{{ node.kind }} <b>{{ node.status }}</b></span><strong>{{ node.label }}</strong><small>{{ node.copy }}</small></button>
              </div>
              <aside class="listing-flow-inspector"><div class="listing-flow-inspector-head"><span>{{ selectedFlowDetail.kicker }}</span><h2>{{ selectedFlowDetail.title }}</h2></div><div class="listing-flow-inspector-body"><p>{{ selectedFlowDetail.copy }}</p><div class="listing-flow-facts"><div><span>商品名称</span><strong>{{ form.productName || '待填写' }}</strong></div><div><span>目标类目</span><strong>{{ form.categoryIntent || '待填写' }}</strong></div><div><span>主图 / SKU</span><strong>{{ slotCount('main') }} / {{ slotCount('sku') }} 张</strong></div><div><span>当前阶段</span><strong>{{ phaseText }}</strong></div></div></div><div class="listing-flow-inspector-footer"><span>三路能力会在提交后并行执行</span><button type="button" class="listing-flow-cta" @click="submit">{{ taskId ? '进入执行工作台 →' : '确认输入并创建任务 →' }}</button></div></aside>
            </section>
            <section class="new-task-launchpad" aria-label="商品任务启动台">
              <div class="new-task-product-board">
                <div class="new-task-board-head">
                  <div class="new-task-status-line">
                    <span>{{ sessionId ? 'Session 已建立' : 'New listing session' }}</span>
                    <span class="new-task-autosave">{{ restoring ? '正在恢复' : '草稿已保存' }}</span>
                  </div>
                  <label class="sr-only" for="new-product-name">商品名称</label>
                  <input id="new-product-name" v-model="form.productName" class="new-task-product-name" :class="{ invalid: fieldErrors.productName }" :disabled="factsLocked || isBusy" maxlength="120" placeholder="输入商品名称">
                  <div v-if="fieldErrors.productName" class="new-task-field-error">{{ fieldErrors.productName }}</div>
                  <div class="new-task-identity-line">
                    <div class="new-task-identity-field">
                      <label for="new-category">目标类目</label>
                      <input id="new-category" v-model="form.categoryIntent" :disabled="factsLocked || isBusy" placeholder="例如：成人帽">
                      <span v-if="fieldErrors.categoryIntent" class="new-task-field-error">{{ fieldErrors.categoryIntent }}</span>
                    </div>
                    <div class="new-task-identity-field">
                      <label for="new-product-code">商品编码</label>
                      <input id="new-product-code" v-model="form.productCode" :disabled="factsLocked || isBusy" placeholder="选填，默认自动生成">
                    </div>
                    <div class="new-task-identity-field">
                      <label for="new-sku-colors">SKU 颜色</label>
                      <input id="new-sku-colors" v-model="form.skuColors" :disabled="factsLocked || isBusy" placeholder="黑色, 卡其色, 米白色">
                      <span v-if="fieldErrors.skuColors" class="new-task-field-error">{{ fieldErrors.skuColors }}</span>
                    </div>
                  </div>
                  <div v-if="factsLocked && !taskId" class="new-task-locked-note">
                    商品事实已绑定当前 Session。需要修改名称、类目、颜色或编码时，请重新开始。
                    <button type="button" @click="startOver">重新开始</button>
                  </div>
                </div>

                <label class="new-task-main-visual" for="asset-input-main" :class="{ empty: !mainFile }">
                  <img v-if="mainPreviewUrl" :src="mainPreviewUrl" alt="待上传商品主图预览">
                  <div v-else class="new-task-main-placeholder">
                    <el-icon><Picture /></el-icon>
                    <strong>{{ mainFile ? fileName(mainFile) : '选择商品主图' }}</strong>
                    <span>{{ mainFile ? '服务端素材已恢复' : '标题、属性与同行图搜共用此图' }}</span>
                  </div>
                  <input id="asset-input-main" class="sr-only" type="file" accept="image/jpeg,image/png,image/webp" :disabled="isBusy || Boolean(taskId)" @change="selectFiles('main', $event)">
                </label>
                <div class="new-task-image-meta">
                  <b>MAIN / 01</b>{{ mainFileMeta }}
                  <span v-if="fieldErrors.main" class="new-task-field-error">{{ fieldErrors.main }}</span>
                </div>

                <div v-if="errorMessage" class="new-task-error-banner" role="alert">
                  <el-icon><Warning /></el-icon>
                  <div><strong>{{ phaseText }}</strong><span>{{ errorMessage }}</span></div>
                </div>

                <section class="new-task-composer" aria-label="任务启动设置">
                  <div class="new-task-summary">
                    <span class="new-task-brief-label">{{ taskId ? 'Task committed' : 'Task ready' }}</span>
                    <div class="new-task-brief-title">{{ taskSummary }}</div>
                    <div class="new-task-branches" aria-label="并行能力">
                      <span class="title"><i></i>标题</span><span class="attribute"><i></i>属性</span><span class="image"><i></i>图片</span>
                    </div>
                  </div>
                  <div class="new-task-launch-action">
                    <div class="new-task-policy-row">
                      <label for="new-publish-policy">发布策略</label>
                      <select id="new-publish-policy" v-model="form.publishPolicy" :disabled="factsLocked || isBusy">
                        <option value="CONFIRM_BEFORE_PUBLISH">发布前确认</option>
                        <option value="AUTO">自动发布</option>
                        <option value="DRAFT_ONLY">仅生成草稿</option>
                      </select>
                    </div>
                    <button class="new-task-launch-button" type="button" :disabled="!canSubmit && !taskId" @click="submit">
                      <el-icon v-if="isBusy" class="is-loading"><Loading /></el-icon>
                      <span>{{ launchLabel }}</span><el-icon v-if="!isBusy"><Right /></el-icon>
                    </button>
                  </div>
                </section>
              </div>

              <aside class="new-task-assets" aria-label="任务素材">
                <header class="new-task-assets-head">
                  <div><h2>任务素材</h2><span>{{ populatedSlotCount }} / 6 槽位</span></div>
                  <p>Session Asset · 已上传素材可在刷新后恢复</p>
                </header>
                <div class="new-task-main-asset-wrap">
                  <label class="new-task-main-asset" for="asset-input-main">
                    <img v-if="mainPreviewUrl" :src="mainPreviewUrl" alt="商品主图缩略图">
                    <div v-else class="new-task-asset-placeholder"><el-icon><Picture /></el-icon></div>
                    <span class="new-task-asset-badge">MAIN 01</span>
                    <span class="new-task-asset-ready" :class="{ missing: !mainFile }">{{ mainFile ? '已就绪' : '待选择' }}</span>
                  </label>
                  <button v-if="mainFile && !taskId && !isBusy" type="button" class="new-task-main-remove" aria-label="移除商品主图"
                          @click="mainFile.asset_id ? removeRemoteAsset(mainFile) : removeLocalAsset('main', mainFile)">
                    <el-icon><Delete /></el-icon>
                  </button>
                </div>

                <div class="new-task-asset-list">
                  <div v-for="slot in secondarySlots" :key="slot.key" class="new-task-asset-group">
                    <label class="new-task-asset-row" :for="'asset-input-' + slot.key">
                      <span class="new-task-asset-icon"><el-icon><Upload /></el-icon></span>
                      <span class="new-task-asset-copy"><b>{{ slot.label }}</b><small>{{ slot.required ? '建立快照必填' : '可选素材' }}</small></span>
                      <span class="new-task-row-state" :class="slotStateClass(slot.key)">{{ slotState(slot.key) }}</span>
                      <input :id="'asset-input-' + slot.key" class="sr-only" type="file" :accept="slot.accept" :multiple="slot.limit > 1" :disabled="isBusy || Boolean(taskId)" @change="selectFiles(slot.key, $event)">
                    </label>
                    <div v-if="remoteForSlot(slot.key).length || pendingForSlot(slot.key).length" class="new-task-file-list">
                      <div v-for="asset in remoteForSlot(slot.key)" :key="asset.asset_id" class="new-task-file-row">
                        <span><b>{{ fileName(asset) }}</b><small>已上传 · {{ formatBytes(fileSize(asset)) }}</small></span>
                        <button v-if="!taskId" type="button" aria-label="删除服务端素材" @click="removeRemoteAsset(asset)"><el-icon><Delete /></el-icon></button>
                      </div>
                      <div v-for="item in pendingForSlot(slot.key)" :key="assetKey(slot.key, item.file)" class="new-task-file-row">
                        <span><b>{{ fileName(item.file) }}</b><small>{{ uploadStateLabel(slot.key, item.file) }} · {{ formatBytes(fileSize(item.file)) }}</small></span>
                        <button v-if="!isBusy" type="button" aria-label="移除待上传素材" @click="removeLocalAsset(slot.key, item.file)"><el-icon><Delete /></el-icon></button>
                      </div>
                    </div>
                    <span v-if="fieldErrors[slot.key]" class="new-task-slot-error">{{ fieldErrors[slot.key] }}</span>
                  </div>
                </div>

                <footer class="new-task-assets-foot">
                  <label class="new-task-album-field">
                    <span>相册名称</span>
                    <input v-model="form.albumName" :disabled="factsLocked || isBusy" maxlength="80">
                  </label>
                  <div><span>素材总数</span><b>{{ assetCount }}</b></div>
                  <div><span>必要输入</span><b>{{ requiredReadyCount }} / 5</b></div>
                  <div><span>当前阶段</span><b>{{ activePhase || 'editing' }}</b></div>
                  <div class="new-task-snapshot-state" :class="{ ready: canSubmit || Boolean(taskId) }">
                    <el-icon><Check /></el-icon>{{ canSubmit || taskId ? '可以建立执行快照' : '等待必要输入' }}
                  </div>
                </footer>
              </aside>
            </section>
          </div>
        </main>
      </div>
    `,
  };
}

window.createNewTaskApp = createNewTaskApp;
