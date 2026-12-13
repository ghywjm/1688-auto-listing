import { useState } from 'react'
import { Button, Card, Chip, Disclosure, Label, TextArea, TextField, ToggleButton } from '@heroui/react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useNavigate } from 'react-router'
import { api, json, taskPath, type Review, type Task } from '../api'
import { categoryAuthorizationError, cleanError, policyText } from '../labels'
import { Page, usePageRoute, type TaskProps } from '../ui'
import { useUnsavedChanges } from '../useUnsavedChanges'

type Feedback = { text: string; kind?: 'ok' | 'error' }
type Action = { kind: 'adopt' } | { kind: 'save' | 'confirm'; title: string }

const candidate = 'mt-2.5 flex items-center justify-between gap-3 rounded-[14px] border border-solid border-line px-3.5 py-3 break-normal wrap-anywhere [&>div]:min-w-0 [&>.tag]:shrink-0'

export default function ReviewPage({ taskId, taskError }: TaskProps) {
  const client = useQueryClient()
  const navigate = useNavigate()
  const { href } = usePageRoute()
  const path = `${taskPath(taskId)}/review`
  const reviewKey = ['review', taskId]
  const query = useQuery({ queryKey: reviewKey, queryFn: () => api<Review>(path), enabled: !!taskId })
  const task = useQuery({ queryKey: ['task', taskId], queryFn: () => api<Task>(taskPath(taskId)), enabled: !!taskId })
  const review = query.data
  const error = taskError ?? query.error ?? task.error
  const [draft, setDraft] = useState<string>()
  const [titleStatus, setTitleStatus] = useState<Feedback>({ text: '' })
  const [attributeStatus, setAttributeStatus] = useState<Feedback>({ text: '' })
  const savedTitle = review?.product.selected_title ?? ''
  const title = draft ?? savedTitle
  const dirty = draft !== undefined && draft.trim() !== savedTitle
  useUnsavedChanges(dirty)

  const change = useMutation({
    mutationFn: async (action: Action) => {
      if (!review) return
      if (action.kind === 'adopt') {
        setAttributeStatus({ text: '正在采用属性候选…' })
        const updated = await api<Review>(`${path}/candidates/attributes/adopt`, json('POST', {
          expected_revision: review.revision,
        }))
        client.setQueryData(reviewKey, updated)
        setAttributeStatus({ text: '属性候选已采用', kind: 'ok' })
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
        await navigate(href('assembly'))
      }
    },
    onError: (err, action) => {
      if (action.kind === 'adopt') {
        setAttributeStatus({ text: `属性采用失败：${err.message}`, kind: 'error' })
      } else {
        const text = `${action.kind === 'save' ? '标题保存失败' : '确认没有成功'}：${err.message}`
        setTitleStatus({ text, kind: 'error' })
        if (action.kind === 'confirm') window.alert(text)
      }
    },
  })

  const disabled = change.isPending || !!error || !review || !task.data ||
    ['WORKFLOW_STOPPED', 'PUBLISHED', 'PUBLISH_UNKNOWN', 'PUBLISHING'].includes(task.data.state)
  const manual = review?.publish_policy === 'DRAFT_ONLY'
  const confirmation = manual
    ? '确认后将组装商品资料并完成发布校验。准备完成后，需点击“发布到 1688”正式上架。'
    : '确认后将组装商品资料、完成发布校验，并继续发布到 1688。'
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
    <p className="kicker">组装前确认{review && ` · ${review.product.title || taskId}`}</p>
    <div className="hero">
      <div>
        <h1>商品资料确认</h1>
        <p className="lead" data-confirm-description="">{error ? `没有读到商品资料：${error.message}`
          : review ? confirmation : '正在读取商品资料与发布设置…'}</p>
      </div>
      <Button className="btn" data-confirm="" isDisabled={disabled}
        onPress={() => change.mutate({ kind: 'confirm', title })}>
        {!review ? '确认并继续' : manual ? '确认并准备发布' : '确认并继续发布'}
      </Button>
    </div>
    <div className="mt-[18px] grid grid-cols-[minmax(0,1.1fr)_minmax(0,0.9fr)] gap-4 max-[761px]:grid-cols-1">
      <Card className="panel min-w-0 p-[22px]">
        <h2>标题候选</h2>
        <p className="hint">有候选时，运营可以选用或修改。重试得到的结果只进入候选，不覆盖已经选过的标题。</p>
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
        <p className="hint">属性阻塞以接口返回为准。</p>
        <div data-attrs="">
          {review ? <>
            <Attributes review={review} disabled={disabled} onAdopt={() => change.mutate({ kind: 'adopt' })} />
            <p className="action-feedback" data-attribute-save-status="" role="status" data-kind={attributeStatus.kind}>{attributeStatus.text}</p>
          </> : <div className={candidate}><b>正在读取属性…</b></div>}
        </div>
        <h2 className="mt-[22px]">确认</h2>
        <p className="hint m-0" data-confirm-policy="">{review
          ? `当前设置为${policyText(review.publish_policy)}。${confirmation}` : '正在读取发布设置…'}</p>
      </Card>
    </div>
    <Card className="panel mt-[18px] p-[22px]" data-product-images="">
      {task.data && <>
        <h2>商品图片</h2>
        <p className="hint">上传自制图片替换指定图位，在生图审核中保存后会进入最终商品图片。</p>
        <Link className="btn ghost" to={href('images')}>打开图片替换</Link>
        {task.data.state === 'WORKFLOW_STOPPED' && <p className="hint">此任务已停止，图片仅供查看。</p>}
      </>}
    </Card>
  </Page>
}

function Attributes({ review, disabled, onAdopt }: { review: Review; disabled: boolean; onAdopt: () => void }) {
  const { href } = usePageRoute()
  const { failures, issues } = review
  const pending = review.pending_candidates.includes('attributes')
  const attributes = pending ? review.candidates.attributes?.output?.cat_prop : review.product.attributes
  const entries = Object.entries(attributes ?? {}).map(([id, attr]) => {
    const value = attr.text || attr.value
    if (value == null || value === '') return null
    return <div className={candidate} key={id}><div>
      <b>{attr.label}</b><div className="sub">{Array.isArray(value) ? value.join('、') : value}</div>
    </div></div>
  })
  const failure = failures.attributes || failures.attribute || failures['属性']
  const preparation = failures.preparation || issues.find(issue => issue.field === 'preparation')?.message
  const authorization = preparation && categoryAuthorizationError(preparation)
  if (!pending && !entries.some(Boolean) && !failure && !issues.length && !failures.operations && !preparation) {
    return <p className="hint">当前没有待处理的属性问题。</p>
  }

  return <>
    {pending && <div className={candidate}>
      <div><b>属性候选已返回，待采用</b><div className="sub">采用后写入当前商品资料。</div></div>
      <Button className="btn ghost" data-adopt-attributes="" isDisabled={disabled} onPress={onAdopt}>采用属性候选</Button>
    </div>}
    {entries}
    {failure && <div className={candidate}><div><b>{cleanError(failure)}</b></div><Chip className="tag warn">属性待处理</Chip></div>}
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
