// 静态预览专用：所有数据均为示例，不发起任何网络请求。

const STATE_BADGE = {
  CREATED:            { cls: 'badge-gray',   label: '已创建' },
  CONTEXT_READY:      { cls: 'badge-gray',   label: '上下文就绪' },
  WORKFLOWS_RUNNING:  { cls: 'badge-blue',   label: '工作流执行中' },
  RESULTS_READY:      { cls: 'badge-cyan',   label: '结果就绪' },
  DRAFT_READY:        { cls: 'badge-cyan',   label: '草稿就绪' },
  ASSET_PREPARING:    { cls: 'badge-cyan',   label: '资产准备中' },
  READY_FOR_PUBLISH:  { cls: 'badge-cyan',   label: '待发布' },
  PUBLISHING:         { cls: 'badge-amber',  label: '发布中' },
  PUBLISHED:          { cls: 'badge-green',  label: '已发布' },
  PUBLISH_REJECTED:   { cls: 'badge-red',    label: '发布被拒绝' },
  PUBLISH_UNKNOWN:    { cls: 'badge-orange', label: '结果未知 · 需人工介入' },
};

// 线性主流程；REJECTED/UNKNOWN 是异常分支，不参与线性进度条
const MAIN_FLOW = [
  'CREATED', 'CONTEXT_READY', 'WORKFLOWS_RUNNING', 'RESULTS_READY',
  'DRAFT_READY', 'ASSET_PREPARING', 'READY_FOR_PUBLISH', 'PUBLISHING', 'PUBLISHED',
];
const STEP_LABEL = {
  CREATED: '创建任务', CONTEXT_READY: '上下文就绪', WORKFLOWS_RUNNING: '三路工作流',
  RESULTS_READY: '结果就绪', DRAFT_READY: '草稿汇合', ASSET_PREPARING: '图片上传相册',
  READY_FOR_PUBLISH: '发布参数就绪', PUBLISHING: '发布中', PUBLISHED: '已发布',
};

const ICONS = {
  warn: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 9v4M12 17h.01"/><path d="M10.3 3.9 2 18a2 2 0 0 0 1.7 3h16.6a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/></svg>',
  title: '<svg class="wf-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M4 6h16M4 12h10M4 18h7"/></svg>',
  image: '<svg class="wf-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="9" cy="9" r="2"/><path d="m21 15-5-5L5 21"/></svg>',
  attr: '<svg class="wf-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M4 5h16M4 12h16M4 19h16"/><circle cx="8" cy="5" r="1.6" fill="currentColor"/><circle cx="14" cy="12" r="1.6" fill="currentColor"/><circle cx="10" cy="19" r="1.6" fill="currentColor"/></svg>',
  error: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><circle cx="12" cy="12" r="10"/><path d="M15 9l-6 6M9 9l6 6"/></svg>',
  check: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><circle cx="12" cy="12" r="10"/><path d="M9 12l2 2 4-4"/></svg>',
};

function badgeHtml(state) {
  const s = STATE_BADGE[state];
  const warn = state === 'PUBLISH_UNKNOWN' ? ICONS.warn : '';
  return `<span class="badge ${s.cls}">${warn}<span class="dot"></span>${s.label}</span>`;
}

// 示例任务（对应 PUBLISH_UNKNOWN，最能体现「不可自动重试、需人工介入」这一关键约束）
const TASK = {
  id: 'JOB-2026-0801-004',
  state: 'PUBLISH_UNKNOWN',
  revision: 3,
  created: '2026-07-31 16:55:02',
  updated: '2026-07-31 17:02:18',
  lastError: '1688 发布接口调用超时，未获得确定的成功或失败响应',
  workflows: {
    title:  { label: '百炼标题', icon: ICONS.title, status: 'COMPLETED', runId: 'run_8a41f2', refreshed: '17:00:41' },
    image:  { label: 'Coze 图片', icon: ICONS.image, status: 'COMPLETED', runId: 'run_c391e0', refreshed: '17:00:55' },
    attr:   { label: '百炼属性', icon: ICONS.attr, status: 'COMPLETED', runId: 'run_2fd9b1', refreshed: '17:01:03' },
  },
  draft: {
    attributes: [
      { name: '品牌', value: '无品牌', required: true },
      { name: '材质', value: '棉/涤纶混纺', required: true },
      { name: '适用季节', value: '四季', required: false },
    ],
    skus: [
      { key: '颜色:黑胶贝壳帽', price: '18.50', stock: 500 },
      { key: '颜色:米白渔夫帽', price: '19.90', stock: 320 },
    ],
    images: { main: 5, detail: 8, sku: 2 },
  },
  payload: {
    sha256: 'e3b0c4...c9c9a2',
    operationsSha: '6f2a91...ab0e17',
    issues: [
      { severity: 'error', field: 'payload.publish.result', message: '远程发布响应未确定，禁止自动重试，需人工核对 1688 后台商品状态' },
    ],
  },
  events: [
    { from: 'PUBLISHING', to: 'PUBLISH_UNKNOWN', time: '2026-07-31 17:02:18' },
    { from: 'READY_FOR_PUBLISH', to: 'PUBLISHING', time: '2026-07-31 17:01:50' },
    { from: 'DRAFT_READY', to: 'READY_FOR_PUBLISH', time: '2026-07-31 17:01:20' },
    { from: 'RESULTS_READY', to: 'DRAFT_READY', time: '2026-07-31 17:01:05' },
    { from: 'WORKFLOWS_RUNNING', to: 'RESULTS_READY', time: '2026-07-31 17:01:04' },
    { from: 'CONTEXT_READY', to: 'WORKFLOWS_RUNNING', time: '2026-07-31 16:55:10' },
    { from: null, to: 'CREATED', time: '2026-07-31 16:55:02' },
  ],
};

// ---- 渲染：头部 ----
function renderHead() {
  document.getElementById('bc-id').textContent = TASK.id;
  document.getElementById('head-id').textContent = TASK.id;
  document.getElementById('head-badge').innerHTML = badgeHtml(TASK.state);
  document.getElementById('m-rev').textContent = TASK.revision;
  document.getElementById('m-created').textContent = TASK.created;
  document.getElementById('m-updated').textContent = TASK.updated;
  document.title = `${TASK.id} — 任务详情`;

  if (TASK.lastError) {
    document.getElementById('error-slot').innerHTML = `
      <div class="error-banner">
        ${ICONS.warn}
        <div>
          <b>${TASK.lastError}</b>
          <div class="hint">远程结果不确定的发布任务不会自动重试，请先在 1688 后台核对商品实际状态，再手动推进为已发布或标记为拒绝。</div>
        </div>
      </div>`;
  }
}

// ---- 渲染：流水线 stepper ----
function renderStepper() {
  const isBranch = TASK.state === 'PUBLISH_REJECTED' || TASK.state === 'PUBLISH_UNKNOWN';
  const currentIndex = isBranch
    ? MAIN_FLOW.indexOf('PUBLISHING')
    : MAIN_FLOW.indexOf(TASK.state);

  const stepsHtml = MAIN_FLOW.map((state, i) => {
    let cls = 'pending';
    if (i < currentIndex) cls = 'done';
    else if (i === currentIndex) cls = isBranch ? 'done' : 'current';
    const circle = cls === 'done' ? ICONS.check.replace('width="15" height="15"', 'width="13" height="13"') : (i + 1);
    return `
      <div class="step ${cls}">
        <div class="step-line"></div>
        <div class="step-circle">${circle}</div>
        <div class="step-label">${STEP_LABEL[state]}</div>
      </div>`;
  }).join('');

  document.getElementById('stepper').innerHTML = stepsHtml;

  if (isBranch) {
    document.getElementById('stepper').insertAdjacentHTML('beforeend', `
      <div class="step current">
        <div class="step-line" style="background:${TASK.state === 'PUBLISH_UNKNOWN' ? 'var(--s-orange)' : 'var(--s-red)'}"></div>
        <div class="step-circle" style="background:${TASK.state === 'PUBLISH_UNKNOWN' ? 'var(--s-orange)' : 'var(--s-red)'};border-color:${TASK.state === 'PUBLISH_UNKNOWN' ? 'var(--s-orange)' : 'var(--s-red)'};color:#fff">!</div>
        <div class="step-label">${STATE_BADGE[TASK.state].label}</div>
      </div>`);
  }
}

// ---- 渲染：三路工作流卡片 ----
function renderWorkflows() {
  const html = Object.values(TASK.workflows).map(wf => `
    <div class="wf-card">
      <div class="wf-head">
        <div class="wf-name">${wf.icon}${wf.label}</div>
        <span class="badge badge-green"><span class="dot"></span>已完成</span>
      </div>
      <div class="wf-row"><span>远程 Run ID</span><b>${wf.runId}</b></div>
      <div class="wf-row"><span>最近刷新</span><b>${wf.refreshed}</b></div>
      <div class="wf-foot"><button class="btn" disabled>刷新结果</button></div>
    </div>`).join('');
  document.getElementById('wf-grid').innerHTML = html;
}

// ---- 渲染：Tabs ----
const TABS = [
  { key: 'draft', label: '草稿预览' },
  { key: 'payload', label: '发布参数与校验' },
  { key: 'events', label: '事件日志' },
];
let activeTab = 'draft';

function renderTabs() {
  document.getElementById('tabs').innerHTML = TABS.map(t =>
    `<div class="tab ${t.key === activeTab ? 'active' : ''}" tabindex="0" role="button" onclick="setTab('${t.key}')" onkeydown="if(event.key==='Enter')setTab('${t.key}')">${t.label}</div>`
  ).join('');
  renderTabPanel();
}

function setTab(key) {
  activeTab = key;
  renderTabs();
}

function renderTabPanel() {
  const panel = document.getElementById('tab-panel');
  if (activeTab === 'draft') {
    panel.innerHTML = `
      <div class="subhead">属性</div>
      <table class="mini-table">
        <thead><tr><th>属性名</th><th>取值</th><th>是否必填</th></tr></thead>
        <tbody>${TASK.draft.attributes.map(a => `<tr><td>${a.name}</td><td class="mono">${a.value}</td><td>${a.required ? '必填' : '选填'}</td></tr>`).join('')}</tbody>
      </table>
      <div class="subhead">SKU</div>
      <table class="mini-table">
        <thead><tr><th>销售属性组合</th><th>价格</th><th>库存</th></tr></thead>
        <tbody>${TASK.draft.skus.map(s => `<tr><td class="mono">${s.key}</td><td class="mono">¥${s.price}</td><td class="mono">${s.stock}</td></tr>`).join('')}</tbody>
      </table>
      <div class="subhead">图片</div>
      <div class="img-grid">
        ${Array(TASK.draft.images.main).fill('主').map(t => `<div class="img-ph">${t}</div>`).join('')}
        ${Array(TASK.draft.images.detail).fill('详').map(t => `<div class="img-ph">${t}</div>`).join('')}
        ${Array(TASK.draft.images.sku).fill('SKU').map(t => `<div class="img-ph">${t}</div>`).join('')}
      </div>`;
  } else if (activeTab === 'payload') {
    panel.innerHTML = `
      <div class="subhead">哈希校验</div>
      <div class="hash-row"><span>Payload SHA-256</span><b>${TASK.payload.sha256}</b></div>
      <div class="hash-row"><span>运营工作簿 SHA-256</span><b>${TASK.payload.operationsSha}</b></div>
      <div class="subhead">校验问题</div>
      ${TASK.payload.issues.map(i => `
        <div class="issue ${i.severity}">
          ${i.severity === 'error' ? ICONS.error : ICONS.warn}
          <div><div>${i.message}</div><div class="issue-field">${i.field}</div></div>
        </div>`).join('') || '<div style="color:var(--fg-subtle);font-size:13px">无校验问题</div>'}`;
  } else {
    panel.innerHTML = `
      <div class="timeline">
        ${TASK.events.map(e => `
          <div class="tl-item">
            <div class="tl-title">${e.from ? `<b>${e.from}</b> → <b>${e.to}</b>` : `创建任务，进入 <b>${e.to}</b>`}</div>
            <div class="tl-time">${e.time}</div>
          </div>`).join('')}
      </div>`;
  }
}

// ---- 渲染：底部操作条（按钮可用性严格对应状态机允许的迁移） ----
function renderActionBar() {
  const rules = {
    assemble: { enabled: TASK.state === 'RESULTS_READY', hint: '需状态为「结果就绪」' },
    prepare:  { enabled: TASK.state === 'DRAFT_READY', hint: '需状态为「草稿就绪」' },
    publish:  { enabled: TASK.state === 'READY_FOR_PUBLISH', hint: '需状态为「待发布」' },
  };
  document.getElementById('btn-assemble').disabled = !rules.assemble.enabled;
  document.getElementById('btn-prepare').disabled = !rules.prepare.enabled;
  document.getElementById('btn-publish').disabled = !rules.publish.enabled;

  const hint = document.getElementById('action-hint');
  if (TASK.state === 'PUBLISH_UNKNOWN') {
    hint.innerHTML = `${ICONS.warn} 发布结果未知，已禁止自动重试。请人工核对 1688 后台后，再决定标记为已发布或拒绝重新组装。`;
    hint.style.color = 'var(--s-orange)';
    hint.style.display = 'flex';
    hint.style.alignItems = 'center';
    hint.style.gap = '6px';
  } else {
    hint.textContent = `当前状态「${STATE_BADGE[TASK.state].label}」，操作按钮已按状态机规则启用/禁用`;
  }
}

renderHead();
renderStepper();
renderWorkflows();
renderTabs();
renderActionBar();
