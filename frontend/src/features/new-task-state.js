export const NEW_TASK_CACHE_KEY = 'agent_new_task_draft_v2';

export const NEW_TASK_PHASES = Object.freeze({
  EDITING: 'editing',
  CREATING_SESSION: 'creating_session',
  UPLOADING_ASSETS: 'uploading_assets',
  COMMITTING: 'committing',
  STARTING_RUN: 'starting_run',
  REDIRECTING: 'redirecting',
  FAILED: 'failed',
});

export const ASSET_SLOTS = Object.freeze([
  { key: 'main', label: '商品主图', required: true, accept: 'image/jpeg,image/png,image/webp', limit: 1 },
  { key: 'sku', label: 'SKU 图片', required: true, accept: 'image/jpeg,image/png,image/webp', limit: 30 },
  { key: 'detail_image', label: '详情图', required: false, accept: 'image/jpeg,image/png,image/webp', limit: 30 },
  { key: 'moban', label: '模板图', required: false, accept: 'image/jpeg,image/png,image/webp', limit: 1 },
  { key: 'main_video', label: '主图视频', required: false, accept: '.mp4,.mov,.avi', limit: 1 },
  { key: 'intro_video', label: '介绍视频', required: false, accept: '.mp4,.mov,.avi', limit: 1 },
]);

export const PHASE_COPY = Object.freeze({
  editing: '检查必要输入后启动',
  creating_session: '正在创建任务会话',
  uploading_assets: '正在上传任务素材',
  committing: '正在建立执行快照',
  starting_run: '正在启动商品工作流',
  redirecting: '正在进入执行工作台',
  failed: '继续上次未完成的阶段',
});

export function emptyAssets() {
  return Object.fromEntries(ASSET_SLOTS.map(slot => [slot.key, []]));
}

export function createEmptyDraft() {
  return {
    productName: '',
    productCode: '',
    categoryIntent: '',
    skuColors: '',
    publishPolicy: 'CONFIRM_BEFORE_PUBLISH',
    albumName: '1688自动上架',
    assets: emptyAssets(),
  };
}

export function validateNewTask(draft) {
  const errors = {};
  if (!draft.productName?.trim()) errors.productName = '请输入商品名称';
  if (!draft.categoryIntent?.trim()) errors.categoryIntent = '请输入目标类目';
  if (!normalizeSkuColors(draft.skuColors).length) errors.skuColors = '请输入 SKU 颜色';
  if (!draft.assets?.main?.length) errors.main = '请上传至少一张商品主图';
  if (!draft.assets?.sku?.length) errors.sku = '请上传至少一张 SKU 图片';
  return errors;
}

export function buildCreateSessionPayload(draft) {
  return {
    action: 'CREATE_LISTING',
    publish_policy: draft.publishPolicy,
    product_name: draft.productName.trim(),
    product_code: draft.productCode.trim() || null,
    category_intent: draft.categoryIntent.trim(),
    sku_colors: normalizeSkuColors(draft.skuColors),
  };
}

export function normalizeSkuColors(value) {
  const seen = new Set();
  return String(value || '')
    .split(/[,，;；\n]+/)
    .map(item => item.trim())
    .filter(item => {
      const key = item.toLocaleLowerCase();
      if (!item || seen.has(key)) return false;
      seen.add(key);
      return true;
    });
}

export function rawFile(file) {
  return file?.raw || file;
}

export function assetKey(slot, file) {
  const raw = rawFile(file);
  const name = file?.original_name || file?.name || raw?.name || '';
  const size = file?.size_bytes ?? file?.size ?? raw?.size ?? 0;
  return `${slot}:${name}:${size}`;
}

export function buildUploadQueue(localAssets, remoteAssets = []) {
  const remoteKeys = new Set(remoteAssets.map(asset => assetKey(asset.slot, asset)));
  return ASSET_SLOTS.flatMap(({ key: slot }) => (
    (localAssets?.[slot] || [])
      .filter(file => !remoteKeys.has(assetKey(slot, file)))
      .map(file => ({ slot, file }))
  ));
}

export function serializeDraft(draft, progress = {}) {
  return {
    version: 2,
    timestamp: Date.now(),
    productName: draft.productName,
    productCode: draft.productCode,
    categoryIntent: draft.categoryIntent,
    skuColors: draft.skuColors,
    publishPolicy: draft.publishPolicy,
    albumName: draft.albumName,
    sessionId: progress.sessionId || '',
    taskId: progress.taskId || '',
    runId: progress.runId || '',
    phase: progress.phase || NEW_TASK_PHASES.EDITING,
  };
}

export function nextPendingPhase({ sessionId, taskId, runId, uploadCount = 0 }) {
  if (!sessionId) return NEW_TASK_PHASES.CREATING_SESSION;
  if (uploadCount > 0) return NEW_TASK_PHASES.UPLOADING_ASSETS;
  if (!taskId) return NEW_TASK_PHASES.COMMITTING;
  if (!runId) return NEW_TASK_PHASES.STARTING_RUN;
  return NEW_TASK_PHASES.REDIRECTING;
}

export function buildTaskRoute(taskId, sessionId = '', runId = '') {
  const query = {};
  if (sessionId) query.session = sessionId;
  if (runId) query.run = runId;
  return { name: 'task', params: { taskId }, query };
}
