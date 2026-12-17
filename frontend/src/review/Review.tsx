import { useState } from 'react'
import { Button, Card, Chip, Disclosure, Label, TextArea, TextField, ToggleButton } from '@heroui/react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useNavigate } from 'react-router'
import { json, reviewUnit, taskPath, type Measurement, type Review, type Task } from '../api'
import { useShopScope } from '../shops'
import { categoryAuthorizationError, cleanError, policyText } from '../labels'
import { Page, usePageRoute, type TaskProps } from '../ui'
import { useUnsavedChanges } from '../useUnsavedChanges'
import type { Generation } from '../images/model'
import AttributeEditor from './AttributeEditor'
import Customization from './Customization'

type Feedback = { text: string; kind?: 'ok' | 'error' }
type Action = { kind: 'adopt' | 'keep' } | { kind: 'save' | 'confirm'; title: string }

const candidate = 'mt-2.5 flex items-center justify-between gap-3 rounded-[14px] border border-solid border-line px-3.5 py-3 break-normal wrap-anywhere [&>div]:min-w-0 [&>.tag]:shrink-0'

export default function ReviewPage({ taskId, taskError }: TaskProps) {
  const client = useQueryClient()
  const { api, shopQueryKey, scopedApiUrl } = useShopScope()
  const navigate = useNavigate()
  const { href } = usePageRoute()
  const path = `${taskPath(taskId)}/review`
  const reviewKey = shopQueryKey('review', taskId)
  const query = useQuery({
    queryKey: reviewKey, queryFn: () => api<Review>(path), enabled: !!taskId,
    refetchInterval: query => query.state.data?.image_generation?.status === 'pending' ? 5000 : false,
  })
  const generations = useQuery({
    queryKey: shopQueryKey('image-generations', taskId), enabled: !!taskId,
    queryFn: () => api<Generation[]>(`${taskPath(taskId)}/image-generations`),
    refetchInterval: query => query.state.data?.some(item => item.selected &&
      !['adopted', 'manual_required'].includes(item.import_status ?? '') &&
      !['failed', 'blocked', 'stopped'].includes(item.remote?.status ?? '')) ? 5000 : false,
  })
  const images = generations.data?.find(item => item.selected)
  const adoptImages = useMutation({
    mutationFn: () => api(`${taskPath(taskId)}/image-generations/${images!.generation_revision}/adopt`,
      json('POST', { expected_revision: query.data!.revision })),
    onSuccess: async () => {
      await Promise.all([
        client.invalidateQueries({ queryKey: reviewKey }),
        client.invalidateQueries({ queryKey: shopQueryKey('image-generations', taskId) }),
      ])
    },
  })
  const task = useQuery({ queryKey: shopQueryKey('task', taskId), queryFn: () => api<Task>(taskPath(taskId)), enabled: !!taskId })
  const review = query.data
  const pendingReplacement = review?.pending_candidates.includes('attributes') && review.candidates.attributes?.replacement_category
  const unit = review && !review.pending_candidates.includes('attributes') ? reviewUnit(review) : undefined
  const pricing = review?.product.pricing
  const error = taskError ?? query.error ?? task.error
  const [draft, setDraft] = useState<string>()
  const [attributesDirty, setAttributesDirty] = useState(false)
  const [customizationPending, setCustomizationPending] = useState(false)
  const [titleStatus, setTitleStatus] = useState<Feedback>({ text: '' })
  const [attributeStatus, setAttributeStatus] = useState<Feedback>({ text: '' })
  const savedTitle = review?.product.selected_title ?? ''
  const title = draft ?? savedTitle
  const dirty = draft !== undefined && draft.trim() !== savedTitle
  const skus = review?.product.skus ?? []
  const [photos, setPhotos] = useState<Measurement[]>()
  const [groupIndex, setGroupIndex] = useState(0)
  const saved = review?.product.measurement
  const choices = review?.measurement_choices
  const multiple = !!choices?.weight?.length || Array.isArray(saved)
  const unbound = !saved && review?.pending_measurement
  const suggestions = review?.measurement_suggestions ?? []
  const rows = photos ?? (saved ? (Array.isArray(saved) ? saved : [saved])
    : suggestions.length ? suggestions : [unbound ? { sku_key: '', ...unbound } : {
      sku_key: multiple && skus.length !== 1 ? '' : skus[0]?.combination_key ?? '',
      weight: '', dimensions: '',
    }])
  const active = Math.min(groupIndex, rows.length - 1)
  const evidence = rows[active]
  const sku = skus.find(item => item.combination_key === evidence.sku_key)
  const complete = rows.every(row => row.weight && row.dimensions && skus.some(item => item.combination_key === row.sku_key))
  const updatePair = (next: Measurement) => setPhotos(rows.map((row, index) => index === active ? next : row))
  const logistics = review?.product.trade?.officialLogistics as { measuredImageVerify?: boolean } | undefined
  const needsPhotos = !!logistics?.measuredImageVerify || !!saved || multiple || !!unbound || review?.issues.some(issue => issue.field === 'measurement')
  const upload = useMutation({
    mutationFn: async ({ file }: { file: File; field: 'weight' | 'dimensions' }) => {
      const body = new FormData()
      body.append('file', file)
      return api<{ preview_url: string }>(path + '/media', { method: 'POST', body })
    },
    onSuccess: (data, { field }) => updatePair({ ...evidence, [field]: data.preview_url.split('/').pop()! }),
  })
  const savePhotos = useMutation({
    mutationFn: () => api<Review>(path, json('PATCH', {
      expected_revision: review!.revision, changes: { measurement: rows.length === 1 ? evidence : rows },
    })),
    onSuccess: updated => {
      client.setQueryData(reviewKey, updated)
      setPhotos(undefined)
    },
  })
  useUnsavedChanges(dirty || attributesDirty || !!photos)

  const change = useMutation({
    mutationFn: async (action: Action) => {
      if (!review) return
      if (!('title' in action)) {
        setAttributeStatus({ text: action.kind === 'adopt' ? '正在采用属性候选…' : '正在保留原资料…' })
        const updated = await api<Review>(`${path}/candidates/attributes/${action.kind}`, json('POST', {
          expected_revision: review.revision,
        }))
        client.setQueryData(reviewKey, updated)
        setAttributeStatus({ text: action.kind === 'adopt' ? '属性候选已采用' : '已保留原资料，可继续手动填写', kind: 'ok' })
        return
      }

      const selected = action.title.trim()
      if (!selected) throw new Error('请先选择候选或填写商品标题')
      let current = review
      if (selected !== savedTitle) {
        setTitleStatus({ text: '正在保存标题…' })
        current = await api<Review>(path, json('PATCH', {
          expected_revision: review.revision, changes: { selected_title: selected },
        }))
        client.setQueryData(reviewKey, current)
      }
      setDraft(undefined)
      setTitleStatus({ text: '标题已保存', kind: 'ok' })
      if (action.kind === 'confirm') {
        await api(`${path}/confirm`, json('POST', { expected_revision: current.revision, confirmed: true }))
      }
    },
    onError: (err, action) => {
      if (action.kind === 'adopt' || action.kind === 'keep') {
        setAttributeStatus({ text: `${action.kind === 'adopt' ? '属性采用' : '保留原资料'}失败：${err.message}`, kind: 'error' })
      } else {
        const text = `${action.kind === 'save' ? '标题保存失败' : '确认没有成功'}：${err.message}`
        setTitleStatus({ text, kind: 'error' })
      }
    },
  })

  const disabled = customizationPending || change.isPending || upload.isPending || savePhotos.isPending || !!error || !review || !task.data ||
    ['WORKFLOW_STOPPED', 'PUBLISHED', 'PUBLISH_UNKNOWN', 'PUBLISHING'].includes(task.data.state)
  const manual = review?.publish_policy === 'DRAFT_ONLY'
  const result = review?.candidates.title ?? review?.candidates['标题']
  const existing = review?.product.title_candidates ?? []
  const candidates = result?.review_candidates?.length ? result.review_candidates.map(item => item.title)
    : (result?.all_candidates ?? []).map(item => typeof item === 'string' ? item : item.title || item.text)
      .filter((item): item is string => !!item)
  // 重试不覆盖运营的选择，新候选与原有候选同时保留。
  const titles = review?.pending_candidates.includes('title')
    ? [...new Set([result?.selected_title, ...candidates, ...existing].filter((item): item is string => !!item))]
    : existing.length ? existing : candidates

  return <Page error={error} pending={query.isPending || task.isPending}>
    {review && <p className="kicker">{review.product.title || taskId}</p>}
    <div className="hero">
      <div>
        <h1>商品资料确认</h1>
        <p className="lead" data-confirm-description="">{error ? `没有读到商品资料：${error.message}`
          : review ? <span data-confirm-policy="">{manual ? policyText(review.publish_policy) : '确认并校验通过后将自动发布到 1688'}</span>
            : '正在读取商品资料与发布设置…'}</p>
      </div>
      <Button className="btn" data-confirm="" isDisabled={disabled || !!pendingReplacement || !!photos || (needsPhotos && (!saved || !complete)) || attributesDirty || !!(unit?.required && !unit.value.trim())}
        onPress={() => change.mutate({ kind: 'confirm', title }, {
          // 仅当前审阅页仍在显示时处理跳转和弹窗，切店后不打断新页面。
          onSuccess: () => void navigate(href('assembly')),
          onError: error => window.alert(`确认没有成功：${error.message}`),
        })}>
        {!review ? '确认并继续' : manual ? '确认并准备发布' : '确认并继续发布'}
      </Button>
    </div>
    <div className="mt-[18px] grid grid-cols-[minmax(0,1.1fr)_minmax(0,0.9fr)] gap-4 max-[761px]:grid-cols-1">
      <Card className="panel min-w-0 p-[22px]">
        <h2>标题候选</h2>
        <div data-titles="">
          {titles.length ? titles.map((text, index) => {
            const selected = text === savedTitle
            return <ToggleButton key={index} data-title-index={index} isSelected={selected} isDisabled={disabled}
              className={`${candidate} w-full bg-white text-left [font:inherit] text-inherit aria-pressed:border-ink aria-pressed:inset-ring-1 aria-pressed:inset-ring-ink enabled:hover:border-hovered`}
              onPress={() => {
                if (dirty && title.trim() !== text && !window.confirm('选用候选会覆盖未保存的标题，确定继续吗？')) return
                change.mutate({ kind: 'save', title: text })
              }}>
              <b className="min-w-0">{text}</b>{selected && <Chip className="tag ok">已选</Chip>}
            </ToggleButton>
          }) : <div className={candidate}><div>
            <b>{review ? '暂无候选标题' : '正在读取标题候选…'}</b>
            {review && <div className="sub">{cleanError(review.failures.title || review.failures['标题'] || result?.failure_reason || '')}</div>}
          </div></div>}
        </div>
        <TextField className="mt-4 flex flex-col gap-[7px] text-[13px] font-semibold" isDisabled={disabled} value={title}
          onChange={value => {
            setDraft(value)
            setTitleStatus({ text: value.trim() === savedTitle ? '' : '尚未保存' })
          }}>
          <Label>修改标题</Label>
          <TextArea data-title-input="" rows={3} placeholder="选择候选或填写商品标题"
            className="w-full min-w-0 resize-y rounded-xl border border-solid border-line bg-white px-3 py-[11px] [font-family:inherit] text-[13px] font-[450] break-normal wrap-anywhere text-ink" />
        </TextField>
        <div className="title-save-row">
          <Button className="btn ghost" data-save-title=""
            isDisabled={disabled || !title.trim() || !dirty}
            onPress={() => change.mutate({ kind: 'save', title })}>保存标题</Button>
          <p className="action-feedback" data-title-save-status="" role="status" data-kind={titleStatus.kind}>{titleStatus.text}</p>
        </div>
      </Card>
      <Card className="panel min-w-0 p-[22px]">
        <h2>属性</h2>
        <div data-attrs="">
          {review ? <>
            {review.product.category && <p className="hint">当前类目 · {review.product.category.name}（{review.product.category.category_id}）</p>}
            <Attributes review={review} disabled={disabled} onChoose={kind => change.mutate({ kind })} />
            {!review.pending_candidates.includes('attributes') && (unit || Object.keys(review.product.attributes).length > 0 || Object.keys(review.product.sale_properties ?? {}).length > 0) && <AttributeEditor review={review} disabled={disabled}
              path={path} api={api} onSaved={updated => client.setQueryData(reviewKey, updated)} onDirty={setAttributesDirty} />}
            <p className="action-feedback" data-attribute-save-status="" role="status" data-kind={attributeStatus.kind}>{attributeStatus.text}</p>
          </> : <div className={candidate}><b>正在读取属性…</b></div>}
        </div>
        {pricing?.mode === 'quantity' && pricing.quantity_ranges.length > 0 &&
          <section className="mt-[22px]" aria-label="当前数量报价">
            <h2>{review?.sources?.pricing === 'manual' ? '人工改价' :
              pricing.matched_rule_id.startsWith('AUTO-COST-') ? '自动三档价' : '数量报价'}</h2>
            <div className="flex flex-wrap gap-2 tabular-nums">
              {pricing.quantity_ranges.map(row => <div key={row.begin_amount} className="rounded-lg bg-soft px-3 py-2 text-[13px]">
                {row.begin_amount} 件起 <b>¥{row.unit_price}</b>
              </div>)}
            </div>
          </section>}
      </Card>
    </div>
    {review?.product.category && ((review.product.trade?.lightCustom as { value?: number } | undefined)?.value === 2490754 ||
      (Array.isArray(review.product.trade?.supplyType) && review.product.trade.supplyType.includes(2)) ||
      review.product.customization?.enabled) && <Customization review={review} disabled={disabled} path={path} api={api}
      onSaved={updated => client.setQueryData(reviewKey, updated)} onPending={setCustomizationPending} />}
    {review?.product.skus?.some(sku => sku.barcode) && <Card className="panel mt-[18px] p-[22px]">
      <h2>69码 / UPC</h2>
      <p className="hint">采用聚水潭返回的首个条码，没有条码的规格留空。</p>
      {review.product.skus.map(sku => <div key={sku.combination_key} className="flex gap-4 text-[13px]">
        <span>{sku.sku_code}</span><span className="tabular-nums">{sku.barcode || '未填写'}</span>
      </div>)}
    </Card>}
    {(needsPhotos || (logistics?.measuredImageVerify === false && skus.length > 0)) &&
      <Card className="panel mt-[18px] p-[22px]" role="region" aria-label="实测图验真">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="m-0">实测图验真</h2>
          <div className="flex items-center gap-2">
            {photos && <Button className="btn ghost" isDisabled={disabled} onPress={() => {
              setPhotos(undefined)
              setGroupIndex(0)
              upload.reset()
              savePhotos.reset()
            }}>取消修改</Button>}
            <Button className="btn" isDisabled={disabled || !complete || (!photos && (saved != null || !suggestions.length))}
              onPress={() => savePhotos.mutate()}>保存实测图</Button>
          </div>
        </div>
        <p className="hint">每个规格选一张称重照和一张尺量照，均需包含销售包装。长宽高任选一边实测即可。</p>
        {multiple && <>
          {!saved && <p className="hint my-2" role="status">有照片未能唯一匹配。请核对每组规格和照片，只提交保存的组合。</p>}
          <div className="my-3 flex flex-wrap gap-2" role="group" aria-label="实测图分组">
            {rows.map((row, index) => {
              const code = skus.find(item => item.combination_key === row.sku_key)?.sku_code
              return <button key={index} type="button" className="chip" aria-pressed={active === index}
                disabled={disabled} onClick={() => setGroupIndex(index)}>
                第 {index + 1} 组 · {code || row.sku_key || '待选规格'}{(!row.weight || !row.dimensions) && ' · 待选图'}
              </button>
            })}
            {rows.length < skus.length && <Button className="chip" isDisabled={disabled || !complete}
              onPress={() => {
                setGroupIndex(rows.length)
                setPhotos([...rows, { sku_key: '', weight: '', dimensions: '' }])
              }}>添加实测规格</Button>}
          </div>
        </>}
        <div className="flex flex-wrap items-center gap-3">
          <label>实测规格 <select className="shop-select" value={sku ? evidence.sku_key : ''} disabled={disabled}
            onChange={event => updatePair(unbound && evidence.weight === unbound.weight && evidence.dimensions === unbound.dimensions
              ? { ...unbound, sku_key: event.target.value }
              : { sku_key: event.target.value, weight: '', dimensions: '' })}>
            {!sku && <option value="" disabled>请选择规格</option>}
            {skus.map(item => <option key={item.combination_key} value={item.combination_key}
              disabled={rows.some((row, i) => i !== active && row.sku_key === item.combination_key)}>
              {item.sku_code || item.combination_key}</option>)}
          </select></label>
          {rows.length > 1 && <Button className="chip" isDisabled={disabled} onPress={() => {
            setPhotos(rows.filter((_, i) => active !== i))
            setGroupIndex(0)
          }}>移除本组</Button>}
          {sku?.weight_g && <span className="sub">{sku.weight_g} g · {sku.length_cm} × {sku.width_cm} × {sku.height_cm} cm</span>}
        </div>
        <div className="mt-3 grid grid-cols-2 gap-3 max-[761px]:grid-cols-1">
          {(['weight', 'dimensions'] as const).map(field => {
            const label = field === 'weight' ? '重量实测图' : '长宽高实测图'
            return <div key={field} className="min-w-0 rounded-xl bg-soft p-3">
              <label className="flex min-w-0 items-center gap-3">
              {evidence[field] && <img className="size-20 rounded-lg object-contain" alt={label}
                src={scopedApiUrl(path + '/media/' + evidence[field])} />}
              <span className="min-w-0 text-[14px]"><strong>{label}</strong>
                <input className="mt-2 block w-full text-[13px]" type="file" accept="image/jpeg,image/png"
                  aria-label={label} disabled={disabled || !sku} onChange={event => {
                    const file = event.target.files?.[0]
                    event.target.value = ''
                    if (file) upload.mutate({ file, field })
                  }} /></span>
              </label>
              {!!choices?.[field]?.length && <div role="group" aria-label={label + '候选'}
                className="mt-3 flex gap-2 overflow-x-auto pb-1">
                {choices[field]!.map(({ file, name }, index) =>
                  <button type="button" key={index} title={name} aria-label={name}
                    className="w-24 shrink-0 rounded-lg border-2 border-transparent bg-white p-1 text-left aria-pressed:border-black disabled:opacity-50"
                    disabled={disabled || !sku} aria-pressed={file === evidence[field]}
                    onClick={() => updatePair({ ...evidence, [field]: file })}>
                    <img className="h-16 w-full rounded object-contain" alt="" src={scopedApiUrl(path + '/media/' + file)} />
                    <span className="block truncate text-xs">{name}</span>
                  </button>)}
              </div>}
            </div>
          })}
        </div>
        <p className="hint" role="status">{upload.isPending ? '正在上传…' : photos ? '修改后请保存实测图' :
          multiple ? (saved && complete ? `已保存 ${rows.length} 组实测图，可切换规格查看。` : '请按规格核对并保存实测图') :
          unbound ? '已读取飞书两张实测图，未能匹配唯一规格。请核对照片，选择实测规格并保存。' :
          saved && sku ? (review.sources?.measurement === 'input' ? '已从飞书匹配两张实测图，请核对规格和照片。' : '两张实测图已保存，发布时提交验真') :
          '请补齐同一规格的两张实测图后再确认'}</p>
        {(upload.error || savePhotos.error) && <p role="alert" className="text-fail">{upload.error?.message ?? savePhotos.error?.message}</p>}
      </Card>}
    <Card className="panel mt-[18px] p-[22px]" data-product-images="">
      {task.data && <>
        <h2>商品图片</h2>
        {review?.image_generation?.status === 'pending' && <p className="hint" role="status">
          {images?.remote?.status === 'done'
            ? `图片生成与审核已完成，正在同步到商品资料${images.files && images.remote.progress
              ? `（已下载 ${Object.keys(images.files).length}/${images.remote.progress.finalized_images} 张）` : ''}。同步完成后本页自动更新。`
            : '图片尚在生成、审核或同步中，完成后会自动更新商品资料。'}
        </p>}
        {images?.last_error && <p className="hint">{images.last_error}</p>}
        {review?.image_generation?.status === 'awaiting_adoption' && <>
          <p className="hint">图片生成与审核已完成。商品规格曾人工修改，请采用图片成品后更新到商品资料；已上传的运营替换图会一并保留。</p>
          <Button className="btn ghost" isDisabled={disabled || adoptImages.isPending}
            onPress={() => adoptImages.mutate()}>采用图片成品</Button>
        </>}
        {adoptImages.error && <p className="hint" role="alert">{adoptImages.error.message}</p>}
        {review?.issues.filter(issue => issue.field.startsWith('images.')).map((issue, index) => {
          if (['pending', 'awaiting_adoption'].includes(review.image_generation?.status ?? '') &&
            issue.field === 'images.main_images') return null
          return <div className={candidate} key={index}><b>{issue.message}</b>
            <Chip className="tag warn">图片待处理</Chip></div>
        })}
        <Link className="btn ghost" to={href('images')}>打开图片替换</Link>
        {task.data.state === 'WORKFLOW_STOPPED' && <p className="hint">此任务已停止，图片仅供查看。</p>}
      </>}
    </Card>
  </Page>
}

function Attributes({ review, disabled, onChoose }: { review: Review; disabled: boolean; onChoose: (kind: 'adopt' | 'keep') => void }) {
  const { href } = usePageRoute()
  const { failures } = review
  const issues = review.issues.filter(issue => issue.field !== 'measurement' && !issue.field.startsWith('images.'))
  const pending = review.pending_candidates.includes('attributes')
  const replacement = review.candidates.attributes?.replacement_category
  const attributes = pending ? review.candidates.attributes?.output?.cat_prop : {}
  const entries = Object.entries(attributes ?? {}).map(([id, attr]) => {
    const value = attr.text || attr.value
    if (value == null || value === '') return null
    return <div className={candidate} key={id}><div>
      <b>{attr.label}</b><div className="sub">{Array.isArray(value) ? value.join('、') : value}</div>
    </div></div>
  })
  const unit = reviewUnit(review)
  const failure = failures.attributes || failures.attribute || failures['属性']
  const onlyUnit = !pending && unit && review.candidates.attributes?.unresolved_fields?.join() === 'cbuUnit'
    && failure?.includes('动态 Schema')
  const preparation = failures.preparation || issues.find(issue => issue.field === 'preparation')?.message
  const authorization = preparation && categoryAuthorizationError(preparation)
  if (!pending && !failure && !issues.length && !failures.operations && !preparation) {
    return unit || Object.keys(review.product.attributes).length || Object.keys(review.product.sale_properties ?? {}).length ? null : <p className="hint">暂无属性</p>
  }

  return <>
    {pending && <div className={`${candidate} flex-wrap`}>
      <div><b>待采用{replacement && ` · ${replacement.category_name}（${replacement.category_id}）`}</b>
        {replacement && <p className="hint">请先选择是否切换发布类目。采用后将替换属性、计量单位和定制选项，请复核 SKU 规格和报价。</p>}</div>
      <div className="actions">
        <Button className="btn" data-adopt-attributes="" isDisabled={disabled} onPress={() => onChoose('adopt')}>采用属性候选</Button>
        <Button className="btn ghost" isDisabled={disabled} onPress={() => onChoose('keep')}>保留原资料</Button>
      </div>
    </div>}
    {entries}
    {onlyUnit ? <p className="hint">{unit.value.trim() ? '已补填计量单位，确认资料时将重新校验。' : '请补填计量单位并保存属性。'}</p>
      : failure && <div className={candidate}><div><b>{cleanError(failure)}</b></div><Chip className="tag warn">属性待处理</Chip></div>}
    {(issues.length > 0 || failures.operations) && <h3 className="mt-5">商品资料待处理</h3>}
    {failures.operations && <div className={candidate}>
      <div><b>{failures.operations}</b><Link to={href('ops')}>查看运营配置</Link></div>
      <Chip className="tag warn">报价配置</Chip>
    </div>}
    {issues.map((issue, index) => {
      if (issue.field === 'preparation') return null
      const warning = issue.severity === 'warning'
      return <div className={candidate} key={index}>
        <div><b>{issue.message}</b></div>
        <Chip className={`tag ${warning ? 'mute' : 'warn'}`}>{warning ? '建议' : '待补全'}</Chip>
      </div>
    })}
    {preparation && <div className={candidate}>
      <div>
        <b>{authorization ? '上次组装未通过 1688 授权校验' : '上次组装失败'}</b>
        <div className="sub">{authorization ? '读取官方商品类目表单时，1688 返回 401，需要商家授权。' : cleanError(preparation)}</div>
        <Disclosure>
          <Disclosure.Trigger className="group flex items-center gap-1 border-0 bg-transparent p-0 [font:inherit] text-inherit">
            <span aria-hidden="true" className="text-[13px] group-aria-expanded:rotate-90">▶</span>查看错误详情
          </Disclosure.Trigger>
          <Disclosure.Content><p className="sub">{preparation}</p></Disclosure.Content>
        </Disclosure>
      </div>
      <Chip className="tag warn">组装</Chip>
    </div>}
  </>
}
