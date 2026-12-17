import type { Task } from './api'

const states: Record<string, string> = {
  CREATED: '已创建', CONTEXT_READY: '上下文就绪', WORKFLOWS_RUNNING: '能力运行中',
  WORKFLOW_FAILED: '能力失败', WORKFLOW_STOPPED: '已停止', RESULTS_READY: '结果就绪',
  REVIEW_REQUIRED: '商品资料待确认', DRAFT_READY: '草稿已组装', ASSET_PREPARING: '素材准备中',
  READY_FOR_PUBLISH: '待发布', PUBLISHING: '发布中', PUBLISHED: '已发布',
  PUBLISH_REJECTED: '发布被拒绝', PUBLISH_UNKNOWN: '发布结果不确定',
}

const statuses: Record<string, string> = {
  NOT_STARTED: '未开始', PENDING: '待执行', QUEUED: '排队中', RUNNING: '运行中',
  WAITING_USER: '待人工处理', WAITING_EXTERNAL: '等待外部服务', WAITING_REVIEW: '待人工审核',
  COMPLETED: '已完成', SUCCESS: '已完成', PARTIAL_SUCCESS: '部分通过', FAILED: '失败',
  NOT_APPLICABLE: '不适用', CANCELLED: '已取消', PREPARED: '待提交', CREATING: '提交中',
  CREATE_FAILED: '创建失败', ACTIVE: '已启动', BLOCKED: '等待处理', STOPPING: '停止中',
  STOPPED: '已停止', DONE: '已完成', PASSED: '质检通过', NEED_HUMAN: '待人工复核',
  APPROVED: '已通过', ACCEPTED: '已采用', DROPPED: '已放弃',
}

export function labelState(state?: string) {
  return state && states[state] || '—'
}

export function labelStatus(status?: string | null) {
  return status ? statuses[status.toUpperCase()] || '状态未知' : '—'
}

export function tagClass(text: string) {
  if (/失败|拒绝|未通过|不存在|FAIL|REJECT/i.test(text)) return 'fail'
  if (/未授权|阻塞|不确定|待核实|部分|UNKNOWN|警告/i.test(text)) return 'warn'
  if (/成功|完成|通过|已发布|PUBLISHED|已确认|已采用/i.test(text)) return 'ok'
  if (/待|审核|运行|准备|组装|中$|排队/.test(text)) return 'wait'
  return 'mute'
}

export function policyText(policy?: string | null) {
  if (policy === 'DRAFT_ONLY') return '准备后手动发布'
  if (policy === 'CONFIRM_BEFORE_PUBLISH') return '确认资料后发布'
  if (policy === 'AUTO') return '自动发布'
  return '待确认'
}

export function sourceLabel(source: Task['source']) {
  return source === 'feishu' ? '飞书' : source || '未标注'
}

export function productName(task: Task) {
  return task.product_name || task.album_name || task.task_id || '未命名任务'
}

export function categoryAuthorizationError(text: string) {
  return /need user authorized|search_category[^;；]*HTTP\s*401/i.test(text)
}

export function cleanError(text?: string | null) {
  if (!text) return ''
  if (categoryAuthorizationError(text)) return '1688 接口需要商家授权'
  if (/Model not exist/i.test(text)) return '标题模型不存在'
  if (text.includes('本地图片不存在')) return '本地图片不存在'
  if (/502 Bad Gateway/i.test(text)) return '属性服务返回 502'
  const message = text.split(/;\s*log_id=|response=/)[0].trim()
  return message.length > 80 ? message.slice(0, 80) + '…' : message
}
