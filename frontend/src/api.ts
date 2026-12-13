export type Branch = 'title' | 'attributes'
export type Policy = 'DRAFT_ONLY' | 'CONFIRM_BEFORE_PUBLISH' | 'AUTO'

export type Task = {
  task_id: string
  product_name: string | null
  album_name: string | null
  state: string
  session_id: string | null
  source: string | null
  source_record_id: string | null
  created_at: string
  automation_halted: boolean
  run_id: string | null
  published_item_id: string | null
  product_url: string | null
  last_error: string | null
  workflows: Record<string, { status: string; last_error: string | null }>
}

export type TaskPage = {
  items: Task[]
  total_pages: number
}

type Attributes = Record<string, {
  label: string
  text?: string | string[] | null
  value?: string | number | (string | number)[] | null
}>

export type Candidate = {
  selected_title?: string | null
  review_candidates?: { title: string }[]
  all_candidates?: (string | { title?: string; text?: string })[]
  valid_count?: number
  failure_reason?: string
  execution_status?: string
  business_status?: string
  output?: { cat_prop?: Attributes }
}

export type Capability = {
  name: Branch
  technical_status: string
  business_status: string
  last_error: string | null
  available_actions: string[]
  remaining_attempts: number
}

export type Review = {
  task_id: string
  revision: number
  publish_policy: Policy
  confirmed_revision: number | null
  prepared_revision: number | null
  assembled_revision: number | null
  pending_candidates: string[]
  candidates: Partial<Record<Branch | '标题', Candidate>>
  failures: Record<string, string>
  issues: { field: string; message: string; severity: string }[]
  image_replacements?: Record<string, { preview_url: string }>
  product: {
    title?: string
    selected_title: string
    title_candidates: string[]
    attributes: Attributes
  }
}

export function taskPath(id: string) {
  return `/api/v2/tasks/${encodeURIComponent(id)}`
}

export function json(method: string, body: unknown): RequestInit {
  return { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }
}

export class ApiError extends Error {
  constructor(readonly status: number, message: string) {
    super(message)
  }
}

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, { cache: 'no-store', ...init })
  if (!response.ok) {
    const { detail } = response.headers.get('content-type')?.includes('application/json')
      ? await response.json() : { detail: await response.text() }
    const reason = Array.isArray(detail) ? detail.map(issue => issue.msg).join('，')
      : typeof detail === 'string' ? detail : detail?.message
    throw new ApiError(response.status, reason || `请求失败（${response.status}），请检查后端服务`)
  }
  return response.status === 204 ? undefined as T : response.json()
}
