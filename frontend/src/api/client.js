// API 配置和请求工具
// 基于 memory 中记录的后端配置：port 4060, API Key 147258

const API_CONFIG = {
  baseURL: 'http://localhost:4060',
  apiKey: '147258',
  timeout: 30000,
};

// 通用请求函数
async function apiRequest(method, path, options = {}) {
  const url = `${API_CONFIG.baseURL}${path}`;
  const headers = {
    'Content-Type': 'application/json',
    'X-API-Key': API_CONFIG.apiKey,
    ...options.headers,
  };

  const config = {
    method,
    headers,
    ...options,
  };

  if (options.body && typeof options.body === 'object') {
    config.body = JSON.stringify(options.body);
  }

  try {
    const response = await fetch(url, config);

    // 处理非 2xx 响应
    if (!response.ok) {
      const errorData = await response.json().catch(() => ({}));
      throw new Error(errorData.detail || `HTTP ${response.status}: ${response.statusText}`);
    }

    // 204 No Content 返回 null
    if (response.status === 204) {
      return null;
    }

    return await response.json();
  } catch (error) {
    console.error(`API 请求失败 [${method} ${path}]:`, error);
    throw error;
  }
}

// API 方法集合
const API = {
  // ========== 任务管理 ==========

  // 创建任务
  createTask(input) {
    const body = typeof input === 'string' ? { task_id: input } : input;
    return apiRequest('POST', '/api/v2/tasks', { body });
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

    const response = await fetch(
      `${API_CONFIG.baseURL}/api/v2/tasks/${taskId}/images/upload-reference`,
      {
        method: 'POST',
        headers: {
          'X-API-Key': API_CONFIG.apiKey,
        },
        body: formData,
      }
    );

    if (!response.ok) {
      const errorData = await response.json().catch(() => ({}));
      throw new Error(errorData.detail || `上传失败: ${response.statusText}`);
    }

    return await response.json();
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

    const response = await fetch(
      `${API_CONFIG.baseURL}/api/v2/operations-config/upload`,
      {
        method: 'POST',
        headers: {
          'X-API-Key': API_CONFIG.apiKey,
        },
        body: formData,
      }
    );

    if (!response.ok) {
      const errorData = await response.json().catch(() => ({}));
      throw new Error(errorData.detail || `上传失败: ${response.statusText}`);
    }

    return await response.json();
  },

  // 下载运营配置 Excel
  async downloadOperationsConfig() {
    const response = await fetch(
      `${API_CONFIG.baseURL}/api/v2/operations-config/download`,
      {
        method: 'GET',
        headers: {
          'X-API-Key': API_CONFIG.apiKey,
        },
      }
    );

    if (!response.ok) {
      throw new Error(`下载失败: ${response.statusText}`);
    }

    return response.blob();
  },

  // ========== 全流程接口 ==========

  // 上传图片至输入目录，返回 input_ref
  async uploadInputs({ inputRef, skuImages, mobanImage, detailImages, mainImages, workflowJson }) {
    const formData = new FormData();
    formData.append('input_ref', inputRef);
    formData.append('workflow_json', JSON.stringify(workflowJson));
    for (const f of (skuImages || [])) formData.append('sku_images', f.raw, f.name);
    for (const f of (mobanImage || [])) formData.append('moban_image', f.raw, f.name);
    for (const f of (detailImages || [])) formData.append('detail_images', f.raw, f.name);
    for (const f of (mainImages || [])) formData.append('main_images', f.raw, f.name);

    const url = `${API_CONFIG.baseURL}/api/v2/inputs/upload`;
    const response = await fetch(url, {
      method: 'POST',
      headers: { 'X-API-Key': API_CONFIG.apiKey },
      body: formData,
    });
    if (!response.ok) {
      const err = await response.json().catch(() => ({}));
      throw new Error(err.detail || `HTTP ${response.status}`);
    }
    return response.json();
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
