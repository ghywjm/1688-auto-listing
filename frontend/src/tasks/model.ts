import type { api as request, Task, TaskPage } from '../api'
import type { Generation } from '../images/model'
import { cleanError, labelState, labelStatus } from '../labels'

const running = new Set(['CONTEXT_READY', 'WORKFLOWS_RUNNING', 'RESULTS_READY', 'ASSET_PREPARING', 'PUBLISHING'])
const manual = new Set(['REVIEW_REQUIRED', 'WORKFLOW_FAILED', 'DRAFT_READY', 'READY_FOR_PUBLISH'])

const workflowNames = { title: /title|标题/i, attributes: /attr|属性/i, images: /image|生图/i }
const branchLabels = { title: '标题', attributes: '属性', images: '生图' }

export function workflowFor(task: Pick<Task, 'workflows'>, branch: keyof typeof workflowNames) {
  return Object.entries(task.workflows).find(([name]) => workflowNames[branch].test(name))?.[1]
}

export function taskStatus(task: Pick<Task, 'state' | 'automation_halted' | 'workflows'>, draftDone: boolean) {
  const state = labelState(task.state)
  if (task.state === 'PUBLISHED' || draftDone) return { group: 'done', state: draftDone ? '草稿已完成' : state }
  if (task.state === 'WORKFLOW_STOPPED') return { group: 'all', state }
  if (task.state === 'PUBLISH_UNKNOWN' || task.state === 'PUBLISH_REJECTED') return { group: 'manual', state }

  // 资料待确认期间，生图和单项重试仍可独立运行。
  const active: string[] = []
  for (const branch of ['title', 'attributes', 'images'] as const) {
    const status = workflowFor(task, branch)?.status
    if (status && ['QUEUED', 'CREATING', 'RUNNING', 'STOPPING'].includes(status)) {
      active.push(branchLabels[branch] + labelStatus(status))
    }
  }
  if (active.length) return { group: 'running', state: active.length === 1 ? active[0] : '多项运行中' }
  if (task.automation_halted) return { group: 'manual', state: '自动流程已暂停' }
  if (manual.has(task.state)) return { group: 'manual', state }
  return { group: running.has(task.state) ? 'running' : 'all', state }
}

export function imageStatusLabel(task: Task, generation?: Generation) {
  const status = generation?.remote?.status ?? generation?.phase ?? workflowFor(task, 'images')?.status
  return status ? labelStatus(status) : '尚未创建'
}

export function workflowText(workflow?: Task['workflows'][string]) {
  if (workflow?.last_error && ['FAILED', 'COMPLETED', 'PARTIAL_SUCCESS'].includes(workflow.status)) {
    return cleanError(workflow.last_error)
  }
  return labelStatus(workflow?.status)
}

export async function loadTasks(api: typeof request) {
  const first = await api<TaskPage>('/api/v2/tasks?page=1&page_size=100')
  const tasks = first.items
  for (let page = 2; page <= first.total_pages; page++) {
    const next = await api<TaskPage>(`/api/v2/tasks?page=${page}&page_size=100`)
    tasks.push(...next.items)
  }
  // 仅草稿任务完成后仍是 READY_FOR_PUBLISH，需要用关联会话区分。
  return Promise.all(tasks.map(async task => {
    let draftDone = false
    if (task.state === 'READY_FOR_PUBLISH' && task.session_id) {
      const session = await api<{ status: string; goal: { publish_policy: string } | null }>(
        `/api/v2/agent/sessions/${encodeURIComponent(task.session_id)}`,
      ).catch(() => null)
      draftDone = session?.status === 'COMPLETED' && session.goal?.publish_policy === 'DRAFT_ONLY'
    }
    return { task, ...taskStatus(task, draftDone) }
  }))
}
