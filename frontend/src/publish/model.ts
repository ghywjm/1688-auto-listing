import type { Review, Task } from '../api'
import { cleanError, labelState, policyText } from '../labels'

export type Run = {
  status: string
  error?: string | null
  input_data?: { publish_confirmed?: boolean; confirm_revision?: number; resume_external?: boolean }
  result?: { error?: string } | null
}

type PublishReview = Pick<Review, 'revision' | 'prepared_revision' | 'assembled_revision' | 'confirmed_revision'
  | 'publish_policy' | 'issues' | 'failures'>

const terminalMessages: Record<string, string> = {
  PUBLISHED: '商品已成功发布到 1688，可打开商品链接查看。',
  PUBLISH_REJECTED: '1688 未接受本次发布，请根据处理提示修改商品资料。',
  PUBLISH_UNKNOWN: '发布结果暂时无法确认，请先到 1688 商家后台核对商品。',
  WORKFLOW_STOPPED: '任务已停止。',
}

export function finished(state: string) {
  return state in terminalMessages
}

export function publication(task: Pick<Task, 'state' | 'last_error'>, review: PublishReview | null,
  run: Run | null, submitted: boolean, submission?: { isPending: boolean; error: Error | null }) {
  const confirmed = !!review && review.confirmed_revision === review.revision
  const assembled = !!review && review.assembled_revision === review.revision
  const issue = review?.issues.find(item => item.severity === 'error')
  const blocked = review?.failures.preparation || issue?.message
  const prepared = !!review && review.prepared_revision === review.revision && !blocked
  const ready = task.state === 'READY_FOR_PUBLISH' && confirmed && assembled && prepared
  const status = {
    confirmed, assembled, prepared, canPublish: false, label: labelState(task.state),
    lead: '请先核对并确认商品资料，之后将组装草稿并进行发布校验。',
    note: review ? `当前设置为${policyText(review.publish_policy)}。` : '', feedback: '', kind: '',
  }
  if (finished(task.state)) {
    status.lead = terminalMessages[task.state]
    status.note = task.state === 'PUBLISHED' ? '' : cleanError(task.last_error)
    return status
  }
  if (task.state === 'PUBLISHING') {
    status.lead = '正在发布到 1688，结果返回后会自动更新。'
    return status
  }

  // 确认资料也会带 confirm_revision。等待外部服务后，调度器用 resume_external 替换它。
  const input = run?.input_data
  const requested = submitted || input?.publish_confirmed
  const active = run ? ['PENDING', 'RUNNING', 'WAITING_EXTERNAL'].includes(run.status) : submitted
  if (active) {
    const waiting = run?.status === 'WAITING_EXTERNAL'
    if (requested) {
      status.label = '发布处理中'
      status.lead = '发布进度会自动更新，请勿重复提交。'
      status.feedback = waiting ? '正在等待素材或外部服务，流程恢复后会继续发布。'
        : !run || run.status === 'PENDING' ? '发布请求已提交，正在排队处理。' : '发布请求已提交，正在处理中。'
      status.kind = 'ok'
      status.note = ''
    } else if (input?.confirm_revision != null || input?.resume_external) {
      const manual = review?.publish_policy === 'DRAFT_ONLY'
      status.label = manual ? '草稿准备中' : '发布准备中'
      if (waiting) status.lead = '草稿正在等待素材或外部服务。'
      else if (prepared) status.lead = '草稿已通过校验，正在更新任务进度。'
      else if (assembled) status.lead = '草稿已组装，正在准备素材并校验发布资料。'
      else if (confirmed) status.lead = '商品资料已确认，正在组装草稿。'
      else status.lead = '正在同步商品资料和草稿进度。'
      if (review && !manual) status.lead += prepared ? '系统将继续发布。' : '校验通过后将继续发布。'
    } else {
      status.label = '任务运行中'
      status.lead = '任务正在运行，处理进度会自动更新。'
    }
    if (waiting) status.label = '等待外部服务'
    return status
  }

  status.canPublish = ready
  if (ready) {
    status.lead = '组装和校验已完成，等待发布。'
    status.note = '当前任务已准备完成，点击“发布到 1688”继续上架。'
  } else if (blocked) {
    status.label = '校验未通过'
    status.lead = '商品资料或发布校验有待处理问题，请返回商品资料补全。'
  } else if (assembled) status.lead = '商品资料已组装，正在准备素材并校验发布资料。'
  else if (confirmed) status.lead = '商品资料已确认，正在等待组装草稿。'
  if (!ready && !blocked && task.state === 'READY_FOR_PUBLISH') status.label = confirmed ? '待校验' : '待确认资料'

  const problem = run?.error || blocked || run?.result?.error || task.last_error
  if (submission?.isPending) {
    status.feedback = '正在提交发布请求…'
    status.note = ''
  } else if (submission?.error) {
    status.feedback = `发布提交失败，${submission.error.message}`
  } else if (run && (problem || ['FAILED', 'CANCELLED', 'WAITING_USER'].includes(run.status) || requested)) {
    const detail = problem ? cleanError(problem) : run.status === 'CANCELLED' ? '本次处理已取消'
      : run.status === 'WAITING_USER' ? '需要人工处理' : '本次流程已结束，商品尚未发布'
    status.feedback = ready ? `${detail}。可点击“发布到 1688”重试。` : `${detail}。请返回商品资料处理。`
  }
  if (status.feedback && !submission?.isPending) {
    status.kind = 'error'
    status.note = ''
    status.lead = '本次处理尚未完成，请查看下方提示。'
  }
  return status
}
