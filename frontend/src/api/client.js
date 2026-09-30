// 生产 API 配置和请求工具：浏览器只访问同源地址，凭证由反向代理处理。

const API_CONFIG = {
  baseURL: '',
  timeout: 30000,
};

class ApiError extends Error {
  constructor(message, { status = 0, detail = null, issues = [], retryable = false } = {}) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
    this.issues = issues;
    this.retryable = retryable;
  }
}

function apiUrl(path) {
  return `${API_CONFIG.baseURL}${path}`;
}

async function readError(response) {
  const payload = await response.json().catch(() => ({}));
  const detail = payload.detail ?? null;
  const issues = Array.isArray(detail) ? detail : [];
  const message = typeof detail === 'string'
    ? detail
    : (issues.length ? '请求数据校验失败' : `HTTP ${response.status}: ${response.statusText}`);
  return new ApiError(message, {
    status: response.status,
    detail,
    issues,
    retryable: response.status === 429 || response.status >= 500,
  });
}

// 所有请求共享超时、取消、同源凭证和结构化错误语义。
async function apiRequest(method, path, options = {}) {
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), options.timeout || API_CONFIG.timeout);
  if (options.signal) {
    if (options.signal.aborted) controller.abort();
    else options.signal.addEventListener('abort', () => controller.abort(), { once: true });
  }
  const isFormData = typeof FormData !== 'undefined' && options.body instanceof FormData;
  const headers = {
    Accept: 'application/json',
    ...(isFormData || options.body == null ? {} : { 'Content-Type': 'application/json' }),
    ...options.headers,
  };
  const config = {
    method,
    headers,
    credentials: 'same-origin',
    signal: controller.signal,
  };
  if (options.body != null) {
    config.body = isFormData ? options.body : JSON.stringify(options.body);
  }

  try {
    const response = await fetch(apiUrl(path), config);
    if (!response.ok) throw await readError(response);
    if (response.status === 204) return null;
    if (options.responseType === 'blob') return response.blob();
    return response.json();
  } catch (error) {
    if (error instanceof ApiError) throw error;
    if (error?.name === 'AbortError') {
      throw new ApiError('请求超时或已取消', { retryable: true });
    }
    throw new ApiError('无法连接到服务，请检查网络后重试', {
      detail: error instanceof Error ? error.message : String(error),
      retryable: true,
    });
  } finally {
    clearTimeout(timeoutId);
  }
}

function queryString(values) {
  const query = new URLSearchParams();
  Object.entries(values).forEach(([key, value]) => {
    if (value !== null && value !== undefined && value !== '') query.set(key, String(value));
  });
  const text = query.toString();
  return text ? `?${text}` : '';
}

function uploadForm(path, formData, options = {}) {
  return apiRequest('POST', path, { ...options, body: formData });
}

function appendFiles(formData, field, files) {
  for (const file of (files || [])) {
    const raw = file.raw || file;
    formData.append(field, raw, file.name || raw.name);
  }
}

// API 方法集合
const API = {
  // ========== Agent Session ==========

  createAgentSession(body, { signal } = {}) {
    return apiRequest('POST', '/api/v2/agent/sessions', { body, signal });
  },

  getAgentSession(sessionId, { signal } = {}) {
    return apiRequest('GET', `/api/v2/agent/sessions/${encodeURIComponent(sessionId)}`, { signal });
  },

  cancelAgentSession(sessionId) {
    return apiRequest('DELETE', `/api/v2/agent/sessions/${encodeURIComponent(sessionId)}`);
  },

  uploadSessionAsset(sessionId, slot, file, { signal } = {}) {
    const formData = new FormData();
    const raw = file.raw || file;
    formData.append('slot', slot);
    formData.append('file', raw, file.name || raw.name);
    return apiRequest(
      'POST',
      `/api/v2/agent/sessions/${encodeURIComponent(sessionId)}/assets`,
      { body: formData, signal, timeout: 120000 },
    );
  },

  listSessionAssets(sessionId, { signal } = {}) {
    return apiRequest(
      'GET',
      `/api/v2/agent/sessions/${encodeURIComponent(sessionId)}/assets`,
      { signal },
    );
  },

  deleteSessionAsset(sessionId, assetId) {
    return apiRequest(
      'DELETE',
      `/api/v2/agent/sessions/${encodeURIComponent(sessionId)}/assets/${encodeURIComponent(assetId)}`,
    );
  },

  commitAgentSession(sessionId, body = {}) {
    return apiRequest(
      'POST',
      `/api/v2/agent/sessions/${encodeURIComponent(sessionId)}/commit`,
      { body, timeout: 120000 },
    );
  },

  startAgentRun(sessionId, body = { user_instruction: '' }) {
    return apiRequest(
      'POST',
      `/api/v2/agent/sessions/${encodeURIComponent(sessionId)}/runs`,
      { body },
    );
  },

  getAgentRun(runId, { signal } = {}) {
    return apiRequest('GET', `/api/v2/agent/runs/${encodeURIComponent(runId)}`, { signal });
  },

  getAgentEvents(sessionId, { limit = 200, signal } = {}) {
    const query = queryString({ limit });
    return apiRequest(
      'GET',
      `/api/v2/agent/sessions/${encodeURIComponent(sessionId)}/events${query}`,
      { signal },
    );
  },

  getPendingInteractions(sessionId, { signal } = {}) {
    return apiRequest(
      'GET',
      `/api/v2/agent/sessions/${encodeURIComponent(sessionId)}/interactions`,
      { signal },
    );
  },

  getAgentCapabilities(sessionId, { runId = '', signal } = {}) {
    const query = queryString({ run_id: runId });
    return apiRequest(
      'GET',
      `/api/v2/agent/sessions/${encodeURIComponent(sessionId)}/capabilities${query}`,
      { signal },
    );
  },

  refreshAgentCapability(sessionId, capability) {
    return apiRequest(
      'POST',
      `/api/v2/agent/sessions/${encodeURIComponent(sessionId)}/capabilities/${encodeURIComponent(capability)}/refresh`,
    );
  },

  resumeAgentCapability(sessionId, capability, body = {}) {
    return apiRequest(
      'POST',
      `/api/v2/agent/sessions/${encodeURIComponent(sessionId)}/capabilities/${encodeURIComponent(capability)}/resume`,
      { body },
    );
  },

  retryAgentCapability(sessionId, capability) {
    return apiRequest(
      'POST',
      `/api/v2/agent/sessions/${encodeURIComponent(sessionId)}/capabilities/${encodeURIComponent(capability)}/retry`,
    );
  },

  resolveAgentInteraction(sessionId, interactionId, body) {
    return apiRequest(
      'POST',
      `/api/v2/agent/sessions/${encodeURIComponent(sessionId)}/interactions/${encodeURIComponent(interactionId)}/resolve`,
      { body },
    );
  },

  // ========== 任务管理 ==========

  // 创建任务
  createTask(input) {
    const body = typeof input === 'string' ? { task_id: input } : input;
    return apiRequest('POST', '/api/v2/tasks', { body });
  },

  // 服务端分页任务列表，浏览器不再维护任务 ID 清单。
  listTasks({ taskId = '', state = '', page = 1, pageSize = 20, signal } = {}) {
    const query = queryString({ task_id: taskId, state, page, page_size: pageSize });
    return apiRequest('GET', `/api/v2/tasks${query}`, { signal });
  },

  // 按服务端状态规则和 revision 安全删除单个本地任务。
  deleteTask(taskId, { confirmation, expectedRevision }) {
    return apiRequest('DELETE', `/api/v2/tasks/${encodeURIComponent(taskId)}`, {
      body: {
        confirmation,
        expected_revision: expectedRevision,
      },
    });
  },

  // 持久停止三路工作流，并用 revision 防止覆盖新状态。
  stopTask(taskId, expectedRevision) {
    return apiRequest('POST', `/api/v2/tasks/${encodeURIComponent(taskId)}/stop`, {
      body: { expected_revision: expectedRevision },
    });
  },

  // 获取任务详情
  getTask(taskId) {
    return apiRequest('GET', `/api/v2/tasks/${taskId}`);
  },

  // 获取任务事件日志
  getTaskEvents(taskId) {
    return apiRequest('GET', `/api/v2/tasks/${taskId}/events`);
  },

  // ========== 工作流执行 ==========

  // 运行属性工作流（三路工作流 + 组装草稿）
  runAttributeWorkflow(taskId, workflowInput) {
    return apiRequest('POST', `/api/v2/tasks/${taskId}/attribute-workflow/run`, {
      body: workflowInput,
    });
  },

  // 组装草稿（单独调用，用于重新组装）
  assembleDraft(taskId, operationsProfileId = null) {
    return apiRequest('POST', `/api/v2/tasks/${taskId}/assemble-draft`, {
      body: { operations_profile_id: operationsProfileId },
    });
  },

  // 保存结果汇合阶段的部分草稿人工修改
  updatePartialDraft(taskId, expectedRevision, selectedTitle, attributes) {
    return apiRequest('PATCH', `/api/v2/tasks/${encodeURIComponent(taskId)}/draft`, {
      body: {
        expected_revision: expectedRevision,
        selected_title: selectedTitle,
        attributes,
      },
    });
  },

  // ========== 视频管理 ==========

  // 设置任务视频
  setTaskVideos(taskId, videos) {
    return apiRequest('POST', `/api/v2/tasks/${taskId}/videos`, {
      body: videos,
    });
  },

  // ========== 智能详情页 ==========

  // 初始化智能详情页
  initIntelligentDetail(taskId) {
    return apiRequest('POST', `/api/v2/tasks/${taskId}/intelligent-detail/init`);
  },

  // 提交智能详情页内容
  submitIntelligentDetail(taskId, content) {
    return apiRequest('POST', `/api/v2/tasks/${taskId}/intelligent-detail/submit`, {
      body: content,
    });
  },

  downgradeIntelligentDetail(taskId, reason) {
    return apiRequest('POST', `/api/v2/tasks/${taskId}/intelligent-detail/downgrade`, {
      body: { reason },
    });
  },

  // ========== 图片优化 ==========

  // 提交图片优化请求
  submitImageOptimization(taskId, targets) {
    return apiRequest('POST', `/api/v2/tasks/${taskId}/images/optimize`, {
      body: { targets },
    });
  },

  // 批准图片
  approveImages(taskId) {
    return apiRequest('POST', `/api/v2/tasks/${taskId}/images/approve`);
  },

  // 上传参考图片
  async uploadReferenceImage(taskId, file) {
    const formData = new FormData();
    formData.append('file', file);

    return uploadForm(`/api/v2/tasks/${taskId}/images/upload-reference`, formData);
  },

  // ========== 发布流程 ==========

  // 生成发布参数
  preparePayload(taskId) {
    return apiRequest('POST', `/api/v2/tasks/${taskId}/prepare-payload`);
  },

  // 获取发布参数
  getPayload(taskId) {
    return apiRequest('GET', `/api/v2/tasks/${taskId}/payload`);
  },

  // 获取校验结果
  getValidation(taskId) {
    return apiRequest('GET', `/api/v2/tasks/${taskId}/validation`);
  },

  // 正式发布
  publishTask(taskId, confirmation) {
    return apiRequest('POST', `/api/v2/tasks/${taskId}/publish`, {
      body: { confirmation },
    });
  },

  // ========== 维护操作 ==========

  // 清理过期任务
  cleanupTasks(dryRun = true, limit = 100, confirmation = null) {
    return apiRequest('POST', '/api/v2/maintenance/cleanup', {
      body: { dry_run: dryRun, limit, confirmation },
    });
  },

  // ========== 运营配置 ==========

  // 获取运营配置
  getOperationsConfig() {
    return apiRequest('GET', '/api/v2/operations-config');
  },

  // 更新运营配置
  updateOperationsConfig(config) {
    return apiRequest('PUT', '/api/v2/operations-config', {
      body: config,
    });
  },

  // 上传运营配置 Excel
  async uploadOperationsConfig(file) {
    const formData = new FormData();
    formData.append('file', file);

    return uploadForm('/api/v2/operations-config/upload', formData);
  },

  // 下载运营配置 Excel
  async downloadOperationsConfig() {
    return apiRequest('GET', '/api/v2/operations-config/download', {
      responseType: 'blob',
    });
  },

  // ========== 全流程接口 ==========

  // 原子创建或恢复任务输入快照，包含四类图片和双视频。
  putTaskInputSnapshot({
    taskId,
    albumName,
    autoPublish,
    workflowJson,
    skuImages,
    mobanImage,
    detailImages,
    mainImages,
    mainVideo,
    introVideo,
    signal,
  }) {
    const formData = new FormData();
    if (albumName) formData.append('album_name', albumName);
    formData.append('auto_publish', String(autoPublish ?? true));
    formData.append('workflow_json', JSON.stringify(workflowJson));
    appendFiles(formData, 'sku_images', skuImages);
    appendFiles(formData, 'moban_image', mobanImage);
    appendFiles(formData, 'detail_images', detailImages);
    appendFiles(formData, 'main_images', mainImages);
    appendFiles(formData, 'main_video', mainVideo);
    appendFiles(formData, 'intro_video', introVideo);

    return apiRequest('PUT', `/api/v2/tasks/${encodeURIComponent(taskId)}/input-snapshot`, {
      body: formData,
      signal,
    });
  },

  // 上传图片至输入目录，返回 input_ref
  async uploadInputs({ inputRef, skuImages, mobanImage, detailImages, mainImages, workflowJson }) {
    const formData = new FormData();
    formData.append('input_ref', inputRef);
    formData.append('workflow_json', JSON.stringify(workflowJson));
    for (const f of (skuImages || [])) formData.append('sku_images', f.raw, f.name);
    for (const f of (mobanImage || [])) formData.append('moban_image', f.raw, f.name);
    for (const f of (detailImages || [])) formData.append('detail_images', f.raw, f.name);
    for (const f of (mainImages || [])) formData.append('main_images', f.raw, f.name);

    return uploadForm('/api/v2/inputs/upload', formData);
  },

  // 从目录提交三路工作流
  submitTitleFromDirectory(taskId, inputRef) {
    return apiRequest('POST', `/api/v2/tasks/${taskId}/workflows/title/submit-from-directory`, {
      body: { input_ref: inputRef },
    });
  },
  submitImagesFromDirectory(taskId, inputRef) {
    return apiRequest('POST', `/api/v2/tasks/${taskId}/workflows/images/submit-from-directory`, {
      body: { input_ref: inputRef },
    });
  },
  submitAttributesFromDirectory(taskId, inputRef, productCode) {
    return apiRequest('POST', `/api/v2/tasks/${taskId}/workflows/attributes/submit-from-directory`, {
      body: { input_ref: inputRef, product_code: productCode },
    });
  },

  // 旧任务详情页兼容接口；新的 Agent 工作台使用能力级 API。
  refreshWorkflow(taskId, branch) {
    const paths = {
      title: `/api/jobs/${encodeURIComponent(taskId)}/workflows/title/refresh`,
      images: `/api/jobs/${encodeURIComponent(taskId)}/workflows/images/refresh`,
      attributes: `/api/v2/tasks/${encodeURIComponent(taskId)}/workflows/attributes/refresh`,
    };
    const path = paths[branch];
    if (!path) throw new Error(`不支持刷新工作流：${branch}`);
    return apiRequest('POST', path);
  },

  // 一键提交三路工作流（旧接口保留）
  submitFullPipeline(input) {
    return apiRequest('POST', '/api/v2/full-pipeline/submit', {
      body: input,
    });
  },

  // 查询三路工作流状态
  getFullPipelineStatus(taskId) {
    return apiRequest('GET', `/api/v2/full-pipeline/${taskId}/status`);
  },
};

// 导出供其他模块使用
window.API = API;
window.API_CONFIG = API_CONFIG;
window.ApiError = ApiError;
