// 任务状态元数据映射
// 定义状态到标签、颜色、图标的映射关系

const STATE_META = {
  CREATED: { label: '已创建', type: 'info', step: 0 },
  CONTEXT_READY: { label: '上下文就绪', type: 'info', step: 1 },
  WORKFLOWS_RUNNING: { label: '工作流执行中', type: 'primary', step: 2 },
  WORKFLOW_FAILED: { label: '工作流失败', type: 'danger', step: null },
  WORKFLOW_STOPPED: { label: '已停止', type: 'info', step: null },
  RESULTS_READY: { label: '结果就绪', type: 'primary', step: 3 },
  DRAFT_READY: { label: '草稿就绪', type: 'warning', step: 4 },
  ASSET_PREPARING: { label: '资产准备中', type: 'primary', step: 5 },
  READY_FOR_PUBLISH: { label: '待发布', type: 'success', step: 6 },
  PUBLISHING: { label: '发布中', type: 'primary', step: 7 },
  PUBLISHED: { label: '已发布', type: 'success', step: 8 },
  PUBLISH_REJECTED: { label: '发布被拒', type: 'danger', step: null },
  PUBLISH_UNKNOWN: { label: '发布状态未知', type: 'warning', step: null },
};

// 导出供全局使用
window.STATE_META = STATE_META;
