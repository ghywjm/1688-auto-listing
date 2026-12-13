import { useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router'
import { api, ApiError, json, taskPath, type Review, type Task } from '../api'
import { labelStatus, tagClass } from '../labels'
import { href, Page, type TaskProps } from '../ui'
import {
  decisionLabels, imageId, prepareSubmission, readDraft, slotName, targetLabels,
  type Decision, type Decisions, type Generation, type Round, type Slot,
} from './model'

export default function Images({ taskId, taskError }: TaskProps) {
  const path = taskPath(taskId)
  const generations = useQuery({
    queryKey: ['image-generations', taskId], enabled: !!taskId,
    queryFn: () => api<Generation[]>(`${path}/image-generations`),
  })
  const generation = generations.data?.find(item => item.selected) ?? generations.data?.at(-1)
  const revision = generation?.generation_revision
  const base = `${path}/image-generations/${revision}`
  const round = useQuery({
    queryKey: ['image-review', taskId, revision], enabled: !!generation,
    queryFn: () => api<Round>(`${base}/review`),
  })
  const task = useQuery({ queryKey: ['task', taskId], enabled: !!generation, queryFn: () => api<Task>(path) })
  const product = useQuery({
    queryKey: ['review', taskId], enabled: !!generation, queryFn: () => api<Review>(`${path}/review`),
  })
  const error = taskError ?? generations.error ?? round.error ?? task.error ?? product.error
  if (error || !generation || !round.data || !task.data || !product.data) {
    const pending = generations.isPending || !!generation
    return <Page error={error} pending={pending}>
      <Heading taskId={taskId} progress={error ? `没有读到生图审核：${error.message}`
        : pending ? '正在读取生图审核…' : '这条任务还没有生图轮次。'} />
      <div className="stage">
        <figure className="review-main">
          <div className="big-frame"><span>{error ? '图片读取失败' : pending ? '正在读取图片…' : '没有生图候选'}</span></div>
        </figure>
        <aside className="card rail"><h2>本张决定</h2></aside>
        <div className="film" role="group" aria-label="本轮所有图片" />
      </div>
    </Page>
  }

  const draftKey = `1688:image-review:${taskId}:${revision}:${round.data.run_no}:${round.data.review_token}`
  return <Editor key={draftKey} draftKey={draftKey} taskId={taskId} base={base} generation={generation}
    round={round.data} product={product.data}
    readOnly={['WORKFLOW_STOPPED', 'PUBLISHING', 'PUBLISHED', 'PUBLISH_UNKNOWN'].includes(task.data.state)} />
}

function Heading({ taskId, progress, status, onSubmit }: {
  taskId: string; progress: string; status?: string; onSubmit?: () => void
}) {
  return <div className="hero">
    <div>
      <h1>生图审核</h1>
      <p className="lead"><span data-review-progress="">{progress}</span>{' '}<small data-draft-status="" role="status">{status}</small></p>
    </div>
    <div className="actions">
      <Link className="btn ghost" to={href('tasks', taskId)}>返回任务</Link>
      <button type="button" className="btn" data-submit-review="" disabled={!onSubmit} onClick={onSubmit}>提交本轮审核</button>
    </div>
  </div>
}

type EditorProps = {
  taskId: string; base: string; draftKey: string; generation: Generation; round: Round; product: Review; readOnly: boolean
}

function Editor({ taskId, base, draftKey, generation, round, product, readOnly }: EditorProps) {
  const client = useQueryClient()
  const frame = useRef<HTMLDivElement>(null)
  const reason = useRef<HTMLTextAreaElement>(null)
  const { generation_revision: revision, remote } = generation
  const { images: slots, run_no, review_token } = round
  const pending = slots.filter(slot => slot.available_decisions?.length)
  const replacement = (slot: Slot) => product.image_replacements?.[`${revision}:${slot.image_key}`]
  const [draft, setDraft] = useState(() => readDraft(draftKey, slots))
  const [feedback, setFeedback] = useState('')
  const { index } = draft
  const decisions = { ...draft.decisions }
  for (const slot of pending) {
    if (replacement(slot)) decisions[slot.image_key] = { decision: 'drop' }
  }
  const slot = slots[index]
  const picked = slot && decisions[slot.image_key]
  const allowed = slot?.available_decisions ?? []
  const targets = slot?.rework_targets?.length ? slot.rework_targets : ['writer'] as const
  const last = generation.commands?.findLast(command => command.operation === 'review')

  function save(nextIndex: number, nextDecisions: Decisions) {
    let status = '草稿已保存到此浏览器'
    try {
      localStorage.setItem(draftKey, JSON.stringify({ image_key: slots[nextIndex].image_key, decisions: nextDecisions }))
    } catch {
      status = '草稿保存失败，请保留页面至提交'
    }
    setDraft({ index: nextIndex, decisions: nextDecisions, status })
  }

  function update(changes: Partial<Decision>) {
    save(index, { ...decisions, [slot.image_key]: { ...picked, ...changes } })
  }

  const upload = useMutation({
    mutationFn: (file: File) => {
      const body = new FormData()
      body.append('file', file)
      body.append('expected_revision', String(product.revision))
      return api<Review>(`${base}/replacements/${encodeURIComponent(slot.image_key)}`, { method: 'POST', body })
    },
    onSuccess: updated => {
      client.setQueryData(['review', taskId], updated)
      if (allowed.includes('drop')) save(index, { ...decisions, [slot.image_key]: { decision: 'drop' } })
      setFeedback('替换图已保存')
    },
    onError: err => {
      const retry = err instanceof ApiError && err.status === 409 ? ' 请刷新页面后重试。' : ''
      setFeedback(`替换未保存。${err.message}${retry}`)
    },
  })

  const submit = useMutation({
    mutationFn: (items: (Decision & { image_key: string })[]) => api(`${base}/review`, json('POST', {
      command_id: crypto.randomUUID?.() ?? `ui-review-${Date.now()}`, expected_run_no: run_no, review_token, items,
    })),
    onError: async err => {
      if (!(err instanceof ApiError && err.status === 409)) {
        window.alert(`提交本轮审核没有成功：${err.message}`)
        return
      }
      try {
        const fresh = await api<Round>(`${base}/review`)
        if (fresh.run_no === run_no && fresh.review_token === review_token) {
          window.alert(`本轮审核提交失败：${err.message}`)
          return
        }
        client.setQueryData(['image-review', taskId, revision], fresh)
        await Promise.all(['image-generations', 'task', 'review'].map(key =>
          client.invalidateQueries({ queryKey: [key, taskId] })))
        window.alert('审核候选已更新，请核对当前轮次的图片。')
      } catch (reloadError) {
        window.alert(`审核冲突，重新读取候选也失败：${(reloadError as Error).message}`)
      }
    },
  })
  const queued = submit.isSuccess || last?.status === 'pending'
  const rejected = !queued && !!review_token && last?.status === 'rejected'
  const locked = readOnly || !review_token || queued || submit.isPending
  const disabled = locked || upload.isPending || !!(slot && replacement(slot))

  function select(nextIndex: number) {
    setFeedback('')
    if (locked) setDraft({ ...draft, index: nextIndex })
    else save(nextIndex, decisions)
  }

  function submitRound() {
    const result = prepareSubmission(pending, decisions)
    if (result.items) return submit.mutate(result.items)
    if (result.focus) select(slots.indexOf(result.focus))
    window.alert(result.message)
    if (result.focus) requestAnimationFrame(() => reason.current?.focus())
  }

  function preview(item: Slot, choice?: Decision) {
    const id = imageId(item, choice)
    return replacement(item)?.preview_url || (id && `${base}/images/${encodeURIComponent(id)}`)
  }

  const src = slot && preview(slot, picked)
  const status = labelStatus(slot?.status)
  const count = pending.filter(item => decisions[item.image_key]?.decision).length
  const prefix = `第 ${revision} 版 · 第 ${run_no} 轮 · 共 ${slots.length} 张`
  let progress = `${prefix} · 已决定 ${count}/${pending.length}`
  if (queued) progress = '审核已在上架后台排队，等待生图服务接收。'
  else if (!review_token) {
    const phase = last?.status === 'accepted' && remote?.status === 'running' ? '返工中' : labelStatus(remote?.status || generation.phase)
    progress = `${prefix} · ${phase}`
    if (remote?.progress) progress += ` · 已定稿 ${remote.progress.finalized_images} 张 · 已放弃 ${remote.progress.dropped_images} 张`
  }
  const draftStatus = [draft.status, rejected && `上次提交未受理。${last.error || ''}`].filter(Boolean).join(' · ')

  return <Page pending={false} error={null} flag={queued ? '审核已排队' : rejected ? '上次审核被拒绝' : undefined}>
    <Heading taskId={taskId} progress={progress} status={draftStatus}
      onSubmit={locked || upload.isPending || !pending.length ? undefined : submitRound} />
    <div className="stage">
      <figure className="review-main">
        <div ref={frame} className="big-frame">
          {!slot ? <span>没有生图候选</span> : src
            ? <img src={src} alt={slotName(slot) + (replacement(slot) ? ' · 运营替换图' : '')} />
            : `${slotName(slot)} 暂无图片`}
        </div>
        {slot && <figcaption className="image-navigation">
          <button type="button" className="chip" data-previous="" disabled={upload.isPending || index === 0}
            onClick={() => select(index - 1)}>上一张</button>
          <span data-current-image="" role="status">{slotName(slot)} · {index + 1} / {slots.length}</span>
          <button type="button" className="chip" data-next="" disabled={upload.isPending || index === slots.length - 1}
            onClick={() => select(index + 1)}>下一张</button>
        </figcaption>}
      </figure>
      <aside className="card rail">
        {!slot ? <div className="lane-top"><h2>本张决定</h2><span className="tag mute">无图位</span></div> : <>
          <div className="lane-top"><h2>{slotName(slot)}</h2><span className={`tag ${tagClass(status)}`}>{status}</span></div>
          {slot.client_variant_id && <p className="small muted">规格编号 {slot.client_variant_id}</p>}
          <div className="decisions">
            {allowed.length ? allowed.map(choice => <button key={choice} type="button" disabled={disabled}
              className={`chip${picked?.decision === choice ? ' on' : ''}`} aria-pressed={picked?.decision === choice}
              data-decision={choice} onClick={() => update({ decision: choice, attempt_id: choice === 'use_attempt'
                ? picked?.attempt_id ?? slot.current_attempt_id ?? slot.history?.[0]?.attempt_id
                : slot.current_attempt_id ?? undefined })}>{decisionLabels[choice]}</button>)
              : <span className="small muted">这个图位没有可选决定</span>}
          </div>
          {picked?.decision === 'use_attempt' && <label className="f"><span className="lab small muted">历史版本</span>
            <select data-attempt="" disabled={disabled} value={picked.attempt_id}
              onChange={event => update({ attempt_id: Number(event.target.value) })}>
              {slot.history?.map(attempt => <option key={attempt.attempt_id} value={attempt.attempt_id}>
                尝试 {attempt.attempt_id}{attempt.attempt_id === slot.current_attempt_id && ' · 当前'}
              </option>)}
            </select>
          </label>}
          {picked?.decision === 'reject' && <>
            <label className="f"><span className="lab small muted">返工说明（必填）</span>
              <textarea ref={reason} data-reason="" rows={3} disabled={disabled} value={picked.reason || ''}
                onChange={event => update({ reason: event.target.value })} />
            </label>
            <label className="f"><span className="lab small muted">返工目标</span>
              <select data-target="" disabled={disabled} value={picked.target ?? 'writer'}
                onChange={event => update({ target: event.target.value as Decision['target'] })}>
                {targets.map(target => <option key={target} value={target}>{targetLabels[target]}</option>)}
              </select>
            </label>
          </>}
          <section className="image-replacement">
            <h3>运营替换图片</h3>
            <p className="small muted">{replacement(slot) ? '此图位已保存运营上传图片。'
              : '上传自己制作的成品，替换当前图位。支持 JPG、PNG、WebP，最大 20 MB。'}</p>
            <label className="btn ghost">{replacement(slot) ? '重新上传替换图' : '上传替换图'}
              <input type="file" data-replacement-file="" accept="image/jpeg,image/png,image/webp" hidden
                disabled={readOnly || upload.isPending || submit.isPending} onChange={event => {
                  const file = event.target.files?.[0]
                  event.target.value = ''
                  if (!file) return
                  if (file.size > 20 * 1024 * 1024) setFeedback('图片不能超过 20 MB')
                  else upload.mutate(file)
                }} />
            </label>
            <p className="small" data-replacement-feedback="" role="status">{readOnly ? '此任务当前为只读状态。'
              : upload.isPending ? '正在上传并保存…' : feedback}</p>
          </section>
          {!!review_token && !!allowed.length && <p className="small muted">为本轮待审图片逐张选择审核结果后，点击「提交本轮审核」。</p>}
        </>}
      </aside>
      <div className="film" role="group" aria-label="本轮所有图片">
        {slots.map((item, i) => {
          const thumb = preview(item)
          const choice = decisions[item.image_key]?.decision
          return <button key={item.image_key} type="button" className="cell" data-slot={i} aria-pressed={index === i}
            disabled={upload.isPending} onClick={() => {
              select(i)
              const element = frame.current!
              const top = element.getBoundingClientRect().top
              if (top < 0 || top >= window.innerHeight) element.scrollIntoView({ block: 'start' })
            }}>
            <span className="cell-picture">{thumb ? <img alt="" loading="lazy" src={thumb} /> : '暂无图片'}</span>
            <strong>{slotName(item)}</strong>
            <span className="cell-status">{replacement(item) ? '运营替换图' : decisionLabels[choice] || labelStatus(item.status)}</span>
          </button>
        })}
      </div>
    </div>
  </Page>
}
