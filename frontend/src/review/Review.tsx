import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useNavigate } from 'react-router'
import { api, json, taskPath, type Review, type Task } from '../api'
import { categoryAuthorizationError, cleanError, policyText } from '../labels'
import { href, Page, type TaskProps } from '../ui'

type Feedback = { text: string; kind?: 'ok' | 'error' }
type Action = { kind: 'adopt' } | { kind: 'save' | 'confirm'; title: string }

export default function ReviewPage({ taskId, taskError }: TaskProps) {
  const client = useQueryClient()
  const navigate = useNavigate()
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
        await navigate(href('assembly', taskId))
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
      <button className="btn" data-confirm="" type="button" disabled={disabled}
        onClick={() => change.mutate({ kind: 'confirm', title })}>
        {!review ? '确认并继续' : manual ? '确认并准备发布' : '确认并继续发布'}
      </button>
    </div>
    <div className="split">
      <section className="card pad">
        <h2>标题候选</h2>
        <p className="hint">有候选时，运营可以选用或修改。重试得到的结果只进入候选，不覆盖已经选过的标题。</p>
        <div data-titles="">
          {titles.length ? titles.map((text, index) => {
            const selected = text === savedTitle
            return <button key={index} className={`cand title-candidate${selected ? ' on' : ''}`}
              data-title-index={index} type="button" aria-pressed={selected} disabled={disabled}
              onClick={() => change.mutate({ kind: 'save', title: text })}>
              <div><b>{text}</b></div>{selected && <span className="tag ok">已选</span>}
            </button>
          }) : <div className="cand"><div>
            <b>{review ? '暂无候选标题' : '正在读取标题候选…'}</b>
            {review && <div className="sub">{cleanError(review.failures.title || review.failures['标题'] || result?.failure_reason || '')}</div>}
          </div></div>}
        </div>
        <label className="f" style={{ marginTop: 16 }}>修改标题
          <textarea className="t" data-title-input="" rows={3} placeholder="选择候选或填写商品标题"
            disabled={disabled} value={title} onChange={event => {
              const value = event.target.value
              setDraft(value)
              setTitleStatus({ text: value.trim() === savedTitle ? '' : '尚未保存' })
            }} />
        </label>
        <div className="title-save-row">
          <button className="btn ghost" data-save-title="" type="button"
            disabled={disabled || !title.trim() || title.trim() === savedTitle}
            onClick={() => change.mutate({ kind: 'save', title })}>保存标题</button>
          <p className="action-feedback" data-title-save-status="" role="status" data-kind={titleStatus.kind}>{titleStatus.text}</p>
        </div>
      </section>
      <section className="card pad">
        <h2>属性</h2>
        <p className="hint">属性阻塞以接口返回为准。</p>
        <div data-attrs="">
          {review ? <>
            <Attributes review={review} disabled={disabled} onAdopt={() => change.mutate({ kind: 'adopt' })} />
            <p className="action-feedback" data-attribute-save-status="" role="status" data-kind={attributeStatus.kind}>{attributeStatus.text}</p>
          </> : <div className="cand"><div><b>正在读取属性…</b></div></div>}
        </div>
        <h2 style={{ marginTop: 22 }}>确认</h2>
        <p className="hint" data-confirm-policy="" style={{ margin: 0 }}>{review
          ? `当前设置为${policyText(review.publish_policy)}。${confirmation}` : '正在读取发布设置…'}</p>
      </section>
    </div>
    <section className="card pad" data-product-images="" style={{ marginTop: 18 }}>
      {task.data && <>
        <h2>商品图片</h2>
        <p className="hint">上传自制图片替换指定图位，在生图审核中保存后会进入最终商品图片。</p>
        <Link className="btn ghost" to={href('images', taskId)}>打开图片替换</Link>
        {task.data.state === 'WORKFLOW_STOPPED' && <p className="hint">此任务已停止，图片仅供查看。</p>}
      </>}
    </section>
  </Page>
}

function Attributes({ review, disabled, onAdopt }: { review: Review; disabled: boolean; onAdopt: () => void }) {
  const { failures, issues } = review
  const pending = review.pending_candidates.includes('attributes')
  const attributes = pending ? review.candidates.attributes?.output?.cat_prop : review.product.attributes
  const entries = Object.entries(attributes ?? {}).map(([id, attr]) => {
    const value = attr.text || attr.value
    if (value == null || value === '') return null
    return <div className="cand" key={id}><div>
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
    {pending && <div className="cand">
      <div><b>属性候选已返回，待采用</b><div className="sub">采用后写入当前商品资料。</div></div>
      <button className="btn ghost" data-adopt-attributes="" type="button" disabled={disabled} onClick={onAdopt}>采用属性候选</button>
    </div>}
    {entries}
    {failure && <div className="cand"><div><b>{cleanError(failure)}</b></div><span className="tag warn">属性待处理</span></div>}
    {(issues.length > 0 || failures.operations) && <h3 style={{ marginTop: 20 }}>商品资料待处理</h3>}
    {failures.operations && <div className="cand">
      <div><b>{failures.operations}</b><Link to={href('ops', review.task_id)}>查看运营配置</Link></div>
      <span className="tag warn">报价配置</span>
    </div>}
    {issues.map((issue, index) => {
      if (issue.field === 'preparation') return null
      const warning = issue.severity === 'warning'
      return <div className="cand" key={index}>
        <div><b>{issue.message}</b></div>
        <span className={`tag ${warning ? 'mute' : 'warn'}`}>{warning ? '建议' : '待补全'}</span>
      </div>
    })}
    {preparation && <div className="cand">
      <div>
        <b>{authorization ? '上次组装未通过 1688 授权校验' : '上次组装失败'}</b>
        <div className="sub">{authorization ? '读取官方商品类目表单时，1688 返回 401，需要商家授权。' : cleanError(preparation)}</div>
        <details><summary>查看错误详情</summary><p className="sub">{preparation}</p></details>
      </div>
      <span className="tag warn">组装</span>
    </div>}
  </>
}
