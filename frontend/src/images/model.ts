export const decisionLabels = { approve: '通过', reject: '返工', use_attempt: '采用历史', drop: '放弃' }
export const targetLabels = { writer: '图片制作', copy: '文字文案', plan: '画面规划' }
const roleLabels = { main: '主图', sku: '规格图', detail: '详情图' }

type Choice = keyof typeof decisionLabels
type Target = keyof typeof targetLabels
export type Decision = { decision: Choice; attempt_id?: number; reason?: string; target?: Target }
export type Decisions = Record<string, Decision>
export type Slot = {
  image_key: string
  role: keyof typeof roleLabels
  position: number
  client_variant_id?: string | null
  status: string
  current_attempt_id?: number | null
  history?: { attempt_id: number; image?: { image_id: string } | null }[]
  available_decisions?: Choice[]
  rework_targets?: Target[]
}

export type Round = { run_no: number; review_token: string | null; images: Slot[] }
export type Generation = {
  generation_revision: number
  selected: boolean
  manual_takeover?: boolean
  stop_requested?: boolean
  phase: string
  last_error?: string | null
  import_status?: string
  files?: Record<string, unknown>
  commands?: { command_id: string; operation: string; status: 'pending' | 'accepted' | 'rejected' | 'cancelled'; error?: string | null }[]
  remote?: {
    run_no: number
    status: string
    available_actions?: string[]
    reason?: { code?: string; message?: string } | null
    progress?: { finalized_images: number; dropped_images: number; generated_images?: number; total_images?: number }
  } | null
}

export function hasUnresolvedRequest(remote: Generation['remote']) {
  return remote?.status === 'blocked' && remote.reason?.code === 'external_request_unresolved'
}

export function reviewState(generation: Generation, round: Round, readOnly: boolean, submittedId?: string) {
  const { remote, phase } = generation
  const command = generation.commands?.findLast(item => item.operation === 'review')
  const terminal = phase === 'stopped' || phase === 'create_failed' ||
    ['done', 'stopped', 'failed', 'blocked'].includes(remote?.status ?? '')
  const stopped = readOnly || terminal
  const running = !stopped && ['queued', 'running', 'stopping'].includes(remote?.status ?? '')
  const current = !remote || remote.run_no === round.run_no
  const queued = !stopped && current && command?.status === 'pending'
  const rejected = !stopped && current && !!round.review_token && command?.status === 'rejected'
  // 远端接收后，上一轮的审核凭据可能还未更新。只锁住这次提交所属的轮次。
  const syncing = !stopped && (remote && remote.run_no > round.run_no ||
    !!round.review_token && command?.status === 'accepted' && command.command_id === submittedId)
  const filling = remote?.status === 'waiting_review' &&
    generation.commands?.some(item => item.operation === 'resume' && item.status === 'pending')
  const refreshing = queued || running || syncing || !!filling
  return { command, queued, rejected, terminal, syncing, refreshing, locked: stopped || refreshing || !round.review_token }
}

export function slotName(slot: Slot) {
  return `${roleLabels[slot.role] ?? '图片'} ${slot.position}`
}

export function imageId(slot: Slot, picked?: Decision) {
  const history = slot.history ?? []
  const current = history.find(attempt => attempt.attempt_id === slot.current_attempt_id) ?? history.at(-1)
  const chosen = picked?.decision === 'use_attempt'
    ? history.find(attempt => attempt.attempt_id === picked.attempt_id)?.image : null
  return (chosen ?? current?.image)?.image_id
}

export function readDraft(key: string, slots: Slot[]) {
  let index = 0
  let status = ''
  let decisions: Decisions = {}
  try {
    const storage = localStorage.getItem(key)
    const draft = storage && JSON.parse(storage)
    if (draft?.decisions) {
      decisions = draft.decisions
      index = Math.max(0, slots.findIndex(slot => slot.image_key === draft.image_key))
      status = '已恢复此浏览器的草稿'
    }
  } catch {
    status = '草稿读取失败'
  }
  return { index, decisions, status }
}

export function prepareSubmission(pending: Slot[], decisions: Decisions) {
  const missing = pending.filter(slot => !decisions[slot.image_key]?.decision)
  if (missing.length) return {
    message: `还有 ${missing.length} 个图位没有决定：${missing.map(slotName).join('、')}。请逐一选择后提交本轮审核。`,
    focus: missing[0],
  }

  const missingNotes = pending.filter(({ image_key }) => {
    const choice = decisions[image_key]
    return choice.decision === 'reject' && !choice.reason?.trim()
  })
  if (missingNotes.length) {
    return { message: `请填写返工说明：${missingNotes.map(slotName).join('、')}。`, focus: missingNotes[0] }
  }

  const items = pending.map(({ image_key }) => {
    const { decision, attempt_id, reason, target } = decisions[image_key]
    const item = { image_key, decision, ...(attempt_id != null && { attempt_id }) }
    return decision === 'reject' ? { ...item, reason, target: target ?? 'writer' } : item
  })
  return { items }
}
