import type { Review, Task } from '../api'
import { cleanError } from '../labels'

export type Run = {
  status: string
  error?: string | null
  input_data?: { publish_confirmed?: boolean; confirm_revision?: number }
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
  run: Run | null, submitted: boolean) {
  if (finished(task.state)) return { lead: terminalMessages[task.state], canPublish: false, feedback: '', kind: '' }

  const issue = review?.issues.find(item => item.severity === 'error')
  const ready = task.state === 'READY_FOR_PUBLISH' && review?.prepared_revision != null
    && review.prepared_revision === review.revision && !issue
  const publishing = task.state === 'PUBLISHING'
  const requested = submitted || run?.input_data?.publish_confirmed
  const queued = run ? ['PENDING', 'RUNNING', 'WAITING_EXTERNAL'].includes(run.status)
    && (requested || run.input_data?.confirm_revision != null) : submitted

  let feedback = ''
  if (queued) {
    feedback = !run ? '发布请求已提交，正在排队处理。'
      : run.status === 'WAITING_EXTERNAL' ? '正在等待素材或外部服务，流程恢复后会继续发布。'
      : '发布请求已提交，正在处理中。'
  } else if (run && ['COMPLETED', 'FAILED', 'CANCELLED', 'WAITING_USER'].includes(run.status)) {
    const problem = run.error || review?.failures.preparation || issue?.message || run.result?.error || task.last_error
    if (problem) {
      feedback = ready ? `上次发布处理未完成，${cleanError(problem)}。可点击“发布到 1688”重试。`
        : `发布未完成，${cleanError(problem)}。请返回商品资料处理。`
    } else if (run.status === 'CANCELLED') feedback = '本次发布处理已取消，请返回商品资料检查后继续。'
    else if (run.status === 'WAITING_USER') feedback = '发布需要人工处理，请返回商品资料查看待补全项。'
    else if (requested) feedback = '本次流程已结束，商品尚未发布。请检查商品资料和当前任务状态。'
  }

  let lead = '请先核对并确认商品资料，之后将组装草稿并进行发布校验。'
  if (publishing) lead = '正在发布到 1688，结果返回后会自动更新。'
  else if (queued) lead = feedback
  else if (ready) lead = review.publish_policy === 'DRAFT_ONLY'
    ? '组装和校验已完成，点击“发布到 1688”正式上架。' : '组装和校验已完成，等待发布。'
  else if (review?.failures.preparation || issue) lead = '商品资料或发布校验有待处理问题，请查看提示并补全。'
  else if (feedback) lead = '发布流程尚未完成，请查看下方处理提示。'
  else if (review?.assembled_revision != null) lead = '商品资料已组装，正在准备素材并校验发布资料。'
  else if (review?.confirmed_revision != null) lead = '商品资料已确认，正在组装草稿并准备发布校验。'

  return {
    lead, canPublish: ready && !queued,
    feedback: publishing ? '正在发布，结果会自动更新。' : feedback,
    kind: publishing || queued ? 'ok' : feedback ? 'error' : '',
  }
}
