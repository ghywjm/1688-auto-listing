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

export type Attributes = Record<string, {
  label: string
  required?: boolean
  ui_type?: string
  customizable?: boolean
  options?: { value: string | number; text: string }[]
  rules?: { maxItems?: number; maxLength?: number; [key: string]: unknown }
  text?: string | string[] | null
  value?: string | number | (string | number)[] | null
}>

export type UnitFields = {
  required?: boolean
  unitOptions?: string[]
  visible?: boolean
  hidden?: boolean
  readonly?: boolean
  readOnly?: boolean
  disabled?: boolean
}
type AttributeSchema = { data?: { cbuUnit?: { fields?: UnitFields } } }

export type Candidate = {
  peer_task_id?: string | null
  replacement_category?: { category_id: number; category_name: string; previous_id: number | null }
  unresolved_fields?: string[]
  partial_artifacts?: { current_schema?: AttributeSchema; schema_bundle?: { raw_schema?: AttributeSchema } }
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

export type Measurement = { sku_key: string; weight: string; dimensions: string }

export type Review = {
  input_context?: { category_id?: number; category_intent?: string }
  category_resolution?: { status?: string; message?: string; unit_fields?: UnitFields | null }
  measurement_choices?: Partial<Record<'weight' | 'dimensions', { file: string; name: string }[]>>
  measurement_suggestions?: Measurement[]
  pending_measurement?: Omit<Measurement, 'sku_key'> | null
  task_id: string
  revision: number
  publish_policy: Policy
  confirmed_revision: number | null
  prepared_revision: number | null
  assembled_revision: number | null
  pending_candidates: string[]
  candidates: Partial<Record<Branch | '标题', Candidate>>
  failures: Record<string, string>
  sources?: Record<string, string>
  issues: { field: string; message: string; severity: string }[]
  image_replacements?: Record<string, { preview_url: string }>
  image_generation?: { generation_revision: number; status: string }
  product: {
    category?: { category_id: number; scene: string; name?: string } | null
    customization?: { enabled: boolean; snapshot_id: string; selections: { prop_id: number; value_ids: number[] }[] } | null
    custom_attributes?: { propName: string; text: string }[]
    title?: string
    skus?: { combination_key: string; sku_code: string; sale_values?: Record<string, string | number>; barcode?: string; weight_g?: string; length_cm?: string; width_cm?: string; height_cm?: string }[]
    sale_properties?: Record<string, {
      label: string; required?: boolean; customizable?: boolean
      options?: { value: string | number; text: string }[]
    }>
    measurement?: Measurement | Measurement[] | null
    selected_title: string
    title_candidates: string[]
    attributes: Attributes
    trade?: Record<string, unknown> & { cbuUnit?: { unit?: string } | string }
    pricing?: {
      mode: 'quantity' | 'specification'
      matched_rule_id: string
      quantity_ranges: { begin_amount: number; unit_price: string }[]
    }
  }
}

export function reviewUnit(review: Review) {
  const candidate = review.candidates.attributes
  const different = candidate?.replacement_category && candidate.replacement_category.category_id !== review.product.category?.category_id
  const partial = different ? undefined : candidate?.partial_artifacts
  const schema = partial?.current_schema ?? partial?.schema_bundle?.raw_schema
  const fields = review.category_resolution?.unit_fields === undefined ? schema?.data?.cbuUnit?.fields : review.category_resolution.unit_fields
  if (fields?.visible === false || fields?.hidden || fields?.readonly || fields?.readOnly || fields?.disabled) return
  const saved = review.product.trade?.cbuUnit
  const missing = review.category_resolution?.unit_fields === undefined && !different && candidate?.unresolved_fields?.includes('cbuUnit')
  if (!fields && !missing && !saved) return
  return {
    required: !!(fields?.required || missing),
    options: fields?.unitOptions ?? [],
    value: typeof saved === 'string' ? saved : saved?.unit ?? '',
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
