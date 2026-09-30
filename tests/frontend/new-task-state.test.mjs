import test from 'node:test';
import assert from 'node:assert/strict';

import {
  assetKey,
  buildCreateSessionPayload,
  buildTaskRoute,
  buildUploadQueue,
  createEmptyDraft,
  nextPendingPhase,
  validateNewTask,
} from '../../frontend/src/features/new-task-state.js';

function file(name, size) {
  return { name, size };
}

test('创建任务必填项与后端 Commit 图片约束一致', () => {
  const draft = createEmptyDraft();
  assert.deepEqual(validateNewTask(draft), {
    productName: '请输入商品名称',
    categoryIntent: '请输入目标类目',
    skuColors: '请输入 SKU 颜色',
    main: '请上传至少一张商品主图',
    sku: '请上传至少一张 SKU 图片',
  });

  draft.productName = ' 贝雷帽 ';
  draft.categoryIntent = ' 成人帽 ';
  draft.skuColors = ' 黑色，卡其色; 黑色\n米白色 ';
  draft.assets.main = [file('main.jpg', 1024)];
  draft.assets.sku = [file('black.jpg', 2048)];
  assert.deepEqual(validateNewTask(draft), {});
});

test('Session 请求只包含创建阶段真实输入', () => {
  const draft = createEmptyDraft();
  Object.assign(draft, {
    productName: ' 贝雷帽 ',
    productCode: ' BLM-001 ',
    categoryIntent: ' 成人帽 ',
    skuColors: ' 黑色，卡其色; 黑色\n米白色 ',
    publishPolicy: 'CONFIRM_BEFORE_PUBLISH',
  });

  const payload = buildCreateSessionPayload(draft);
  assert.deepEqual(payload, {
    action: 'CREATE_LISTING',
    publish_policy: 'CONFIRM_BEFORE_PUBLISH',
    product_name: '贝雷帽',
    product_code: 'BLM-001',
    category_intent: '成人帽',
    sku_colors: ['黑色', '卡其色', '米白色'],
  });
  assert.equal('pricing_intent' in payload, false);
  assert.equal('instruction' in payload, false);
  assert.equal('task_id' in payload, false);
});

test('服务器已有素材不会进入补传队列', () => {
  const localAssets = {
    main: [file('main.jpg', 1024)],
    sku: [file('black.jpg', 2048), file('white.jpg', 4096)],
  };
  const remoteAssets = [
    { slot: 'main', original_name: 'main.jpg', size_bytes: 1024 },
    { slot: 'sku', original_name: 'black.jpg', size_bytes: 2048 },
  ];

  assert.equal(assetKey('main', localAssets.main[0]), 'main:main.jpg:1024');
  assert.deepEqual(
    buildUploadQueue(localAssets, remoteAssets).map(item => [item.slot, item.file.name]),
    [['sku', 'white.jpg']],
  );
});

test('任务详情路由携带 Session 和 Run 上下文', () => {
  assert.deepEqual(buildTaskRoute('TASK-001', 'sess_001', 'run_001'), {
    name: 'task',
    params: { taskId: 'TASK-001' },
    query: { session: 'sess_001', run: 'run_001' },
  });
});

test('Commit 已完成但 Run 缺失时只重试启动 Run', () => {
  assert.equal(nextPendingPhase({ sessionId: '', taskId: '', runId: '', uploadCount: 2 }), 'creating_session');
  assert.equal(nextPendingPhase({ sessionId: 'sess_1', taskId: '', runId: '', uploadCount: 2 }), 'uploading_assets');
  assert.equal(nextPendingPhase({ sessionId: 'sess_1', taskId: '', runId: '', uploadCount: 0 }), 'committing');
  assert.equal(nextPendingPhase({ sessionId: 'sess_1', taskId: 'task_1', runId: '', uploadCount: 0 }), 'starting_run');
  assert.equal(nextPendingPhase({ sessionId: 'sess_1', taskId: 'task_1', runId: 'run_1', uploadCount: 0 }), 'redirecting');
});
