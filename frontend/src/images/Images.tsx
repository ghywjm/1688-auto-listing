import { useEffect, useRef, useState } from 'react'
import { Button, Card, Chip, Label, ListBox, Select, TextArea, TextField, ToggleButton } from '@heroui/react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router'
import { ApiError, json, taskPath, type Review, type Task } from '../api'
import { labelStatus, tagClass } from '../labels'
import { useShopScope } from '../shops'
import ResumeImages from './ResumeImages'
import { Page, usePageRoute, type TaskProps } from '../ui'
import {
  decisionLabels, hasUnresolvedRequest, imageId, prepareSubmission, readDraft, reviewState, slotName, targetLabels,
  type Decision, type Decisions, type Generation, type Round, type Slot,
} from './model'

const stage = 'mt-[18px] grid grid-cols-[minmax(0,1fr)_340px] gap-x-4 gap-y-5 max-[761px]:grid-cols-1'
const previewColumn = 'm-0 grid min-w-0 content-start justify-items-center gap-2.5'
const previewFrame = 'grid aspect-[3/4] w-full max-w-[360px] scroll-mt-3 grid-cols-1 grid-rows-1 place-items-center overflow-hidden rounded-panel border border-solid border-line bg-white p-2 text-[14px] text-muted max-[761px]:max-w-[300px]'
const rail = 'panel flex min-w-0 flex-col gap-3 self-start p-[18px] [&_h2]:m-0 [&_p]:m-0 [&_.lane-top]:m-0'
const gallery = 'col-span-full grid grid-cols-[repeat(auto-fill,minmax(96px,1fr))] gap-2.5'
const hint = 'text-[13px] leading-[1.55] text-muted'
type ImageContext = Pick<Review, 'revision' | 'image_replacements'> & Pick<Task, 'state'>
const field = 'mt-1.5 w-full rounded-[10px] border border-solid border-line bg-white px-2.5 py-2 font-sans text-[13px] font-semibold text-ink enabled:hover:border-hovered focus-visible:outline-2 focus-visible:outline-solid focus-visible:outline-offset-2 focus-visible:outline-[#2563eb]'

export default function Images({ taskId, taskError }: TaskProps) {
  const { shopId, legacy, api, shopQueryKey } = useShopScope()
  const path = taskPath(taskId)
  const generations = useQuery({
    queryKey: shopQueryKey('image-generations', taskId), enabled: !!taskId, refetchOnWindowFocus: true,
    queryFn: () => api<Generation[]>(`${path}/image-generations`),
    refetchInterval: query => query.state.data?.some(item => item.selected &&
      item.commands?.some(cmd => cmd.operation === 'resume' && cmd.status === 'pending')) ? 5000 : false,
  })
  const generation = generations.data?.find(item => item.selected) ?? generations.data?.at(-1)
  const revision = generation?.generation_revision
  const base = `${path}/image-generations/${revision}`
  const round = useQuery({
    queryKey: shopQueryKey('image-review', taskId, revision), enabled: !!generation, refetchOnWindowFocus: true,
    queryFn: () => api<Round>(`${base}/review`),
  })
  const context = useQuery({
    queryKey: shopQueryKey('image-context', taskId, revision), enabled: !!generation, refetchOnWindowFocus: true,
    queryFn: async () => {
      try {
        return await api<ImageContext>(`${base}/context`)
      } catch (error) {
        if (!(error instanceof ApiError && error.status === 404)) throw error
        const [task, product] = await Promise.all([api<Task>(path), api<Review>(`${path}/review`)])
        return { state: task.state, revision: product.revision, image_replacements: product.image_replacements }
      }
    },
  })
  const error = taskError ?? generations.error ?? round.error ?? context.error
  if (!generation || !round.data) {
    const pending = generations.isPending || !!generation
    return <Page error={error} pending={pending}>
      <Heading progress={error ? `没有读到生图审核：${error.message}`
        : pending ? '正在读取生图审核…' : '这条任务还没有生图轮次。'} />
      {generation && <ResumeImages taskId={taskId} generation={generation} state={context.data?.state} />}
      <div className={stage}>
        <figure className={previewColumn}>
          <div className={previewFrame}><span>{error ? '图片读取失败' : pending ? '正在读取图片…' : '没有生图候选'}</span></div>
        </figure>
        <Card render={props => <aside {...props} />} className={rail}><h2>本张决定</h2></Card>
        <div className={gallery} role="group" aria-label="本轮所有图片" />
      </div>
    </Page>
  }

  const draftKey = `1688:image-review:${legacy ? '' : `${shopId}:`}${taskId}:${revision}:${round.data.run_no}:${round.data.review_token}`
  return <Editor key={draftKey} draftKey={draftKey} taskId={taskId} base={base} generation={generation}
    round={round.data} product={context.data} refreshError={error}
    readOnly={!!context.data && ['WORKFLOW_STOPPED', 'PUBLISHING', 'PUBLISHED', 'PUBLISH_UNKNOWN'].includes(context.data.state)} />
}

function Heading({ progress, status, onSubmit }: {
  progress: string; status?: string; onSubmit?: () => void
}) {
  const { href } = usePageRoute()
  return <div className="hero">
    <div>
      <h1>生图审核</h1>
      <p className="lead"><span data-review-progress="">{progress}</span>{' '}<small data-draft-status="" role="status">{status}</small></p>
    </div>
    <div className="actions">
      <Link className="btn ghost" to={href('tasks')}>返回任务</Link>
      <Button className="btn" data-submit-review="" isDisabled={!onSubmit} onPress={onSubmit}>提交本轮审核</Button>
    </div>
  </div>
}

function ReviewSelect<T extends string | number>({ label, options, disabled, value, onChange }: {
  label: string; options: { id: T; text: string }[]; disabled: boolean; value?: T; onChange: (value: T) => void
}) {
  return <Select isDisabled={disabled} value={value ?? null} onChange={key => onChange(key as T)}>
    <Label className={`${hint} font-semibold`}>{label}</Label>
    <Select.Trigger className={`${field} flex items-center justify-between gap-2 text-left`}>
      <Select.Value />
      <Select.Indicator className="size-4 shrink-0" />
    </Select.Trigger>
    <Select.Popover className="w-(--trigger-width) overflow-auto rounded-[10px] border border-solid border-line bg-white p-1 shadow-panel">
      <ListBox className="outline-none">
        {options.map(({ id, text }) => <ListBox.Item key={id} id={id} textValue={text}
          className="cursor-pointer rounded-md px-2.5 py-2 text-[13px] text-ink outline-none data-hovered:bg-soft data-focused:bg-canvas data-selected:font-semibold data-focus-visible:outline-2 data-focus-visible:outline-solid data-focus-visible:-outline-offset-2 data-focus-visible:outline-[#2563eb]">
          {text}
        </ListBox.Item>)}
      </ListBox>
    </Select.Popover>
  </Select>
}

type EditorProps = {
  taskId: string; base: string; draftKey: string; generation: Generation; round: Round; product?: ImageContext; readOnly: boolean
  refreshError: Error | null
}

function Editor({ taskId, base, draftKey, generation, round, product, readOnly, refreshError }: EditorProps) {
  const client = useQueryClient()
  const { api, shopQueryKey, scopedApiUrl } = useShopScope()
  const frame = useRef<HTMLDivElement>(null)
  const reason = useRef<HTMLTextAreaElement>(null)
  const fileInput = useRef<HTMLInputElement>(null)
  const { generation_revision: revision, remote } = generation
  const { images: slots, run_no, review_token } = round
  const pending = slots.filter(slot => slot.available_decisions?.length)
  const replacement = (slot: Slot) => product?.image_replacements?.[`${revision}:${slot.image_key}`]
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
  const [submittedId, setSubmittedId] = useState(() => {
    const last = generation.commands?.findLast(command => command.operation === 'review')
    return last?.status === 'pending' ? last.command_id : undefined
  })
  const { command, queued, rejected, terminal, syncing, refreshing, locked: reviewLocked } =
    reviewState(generation, round, readOnly, submittedId)

  useEffect(() => {
    if (!refreshing) return
    const timer = window.setInterval(() => {
      if (document.hidden) return
      for (const queryKey of [
        shopQueryKey('image-generations', taskId), shopQueryKey('image-context', taskId, revision),
        shopQueryKey('image-review', taskId, revision),
      ]) {
        void client.refetchQueries({ queryKey, type: 'active' }, { cancelRefetch: false })
      }
    }, 5000)
    return () => window.clearInterval(timer)
  }, [client, refreshing, taskId, revision, shopQueryKey])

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
      body.append('expected_revision', String(product!.revision))
      return api<Review>(`${base}/replacements/${encodeURIComponent(slot.image_key)}`, { method: 'POST', body })
    },
    onSuccess: updated => {
      client.setQueryData(shopQueryKey('review', taskId), updated)
      client.setQueryData<ImageContext>(shopQueryKey('image-context', taskId, revision), current => current && ({
        state: current.state, revision: updated.revision, image_replacements: updated.image_replacements,
      }))
      if (allowed.includes('drop')) save(index, { ...decisions, [slot.image_key]: { decision: 'drop' } })
      setFeedback('替换图已保存')
    },
    onError: err => {
      const retry = err instanceof ApiError && err.status === 409 ? ' 请刷新页面后重试。' : ''
      setFeedback(`替换未保存。${err.message}${retry}`)
    },
  })

  const submit = useMutation({
    mutationFn: ({ command_id, items }: { command_id: string; items: (Decision & { image_key: string })[] }) =>
      api<Generation>(`${base}/review`, json('POST', { command_id, expected_run_no: run_no, review_token, items })),
    onSuccess: (updated, { command_id }) => {
      setSubmittedId(command_id)
      client.setQueryData<Generation[]>(shopQueryKey('image-generations', taskId), list =>
        list?.map(item => item.generation_revision === revision ? updated : item))
    },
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
        client.setQueryData(shopQueryKey('image-review', taskId, revision), fresh)
        await Promise.all(['image-generations', 'image-context'].map(key =>
          client.invalidateQueries({ queryKey: shopQueryKey(key, taskId) })))
        window.alert('审核候选已更新，请核对当前轮次的图片。')
      } catch (reloadError) {
        window.alert(`审核冲突，重新读取候选也失败：${(reloadError as Error).message}`)
      }
    },
  })
  const locked = !product || reviewLocked || submit.isPending
  const disabled = locked || upload.isPending || !!(slot && replacement(slot))
  const uploadDisabled = !product || readOnly || queued || upload.isPending || submit.isPending

  function select(nextIndex: number) {
    setFeedback('')
    if (locked) setDraft({ ...draft, index: nextIndex })
    else save(nextIndex, decisions)
  }

  function submitRound() {
    const result = prepareSubmission(pending, decisions)
    if (result.items) return submit.mutate({
      command_id: crypto.randomUUID?.() ?? `ui-review-${Date.now()}`, items: result.items,
    })
    if (result.focus) select(slots.indexOf(result.focus))
    window.alert(result.message)
    if (result.focus && decisions[result.focus.image_key]?.decision === 'reject') {
      requestAnimationFrame(() => reason.current?.focus())
    }
  }

  function preview(item: Slot, thumbnail = false) {
    const custom = replacement(item)
    if (custom) return scopedApiUrl(custom.preview_url)
    const id = imageId(item, decisions[item.image_key])
    return id && scopedApiUrl(`${base}/images/${encodeURIComponent(id)}${thumbnail ? '?thumbnail=true' : ''}`)
  }
  const src = slot && preview(slot)
  const status = labelStatus(slot?.status)
  const count = pending.filter(item => decisions[item.image_key]?.decision).length
  const prefix = `第 ${revision} 版 · 第 ${run_no} 轮 · 共 ${slots.length} 张`
  let progress = `${prefix} · 已决定 ${count}/${pending.length}`
  if (queued) progress = '审核已在上架后台排队，等待生图服务接收。'
  else if (syncing && remote?.status === 'waiting_review') progress = '本轮审核已受理，正在同步最新候选。'
  else if (hasUnresolvedRequest(remote)) progress = `${prefix} · 生图结果待核实，暂时无法提交审核。`
  else if (!review_token || refreshing || terminal) {
    const phase = command?.status === 'accepted' && remote?.status === 'running' ? '返工中' : labelStatus(remote?.status || generation.phase)
    progress = `${prefix} · ${phase}`
    if (remote?.progress) progress += ` · 已定稿 ${remote.progress.finalized_images} 张 · 已放弃 ${remote.progress.dropped_images} 张`
  }
  const draftStatus = [draft.status, rejected && `上次提交未受理。${command?.error || ''}`].filter(Boolean).join(' · ')

  const flag = refreshError ? '刷新失败，显示上次结果' : queued ? '审核已排队' : rejected ? '上次审核被拒绝' : undefined
  return <Page pending={false} error={refreshError} flag={flag}>
    <Heading progress={progress} status={draftStatus}
      onSubmit={locked || upload.isPending || !pending.length ? undefined : submitRound} />
    <ResumeImages taskId={taskId} generation={generation} state={product?.state} />
    <div className={stage}>
      <figure className={previewColumn}>
        <div ref={frame} className={previewFrame}>
          {!slot ? <span>没有生图候选</span> : src
            ? <img className="block size-full object-contain" fetchPriority="high" src={src} alt={slotName(slot) + (replacement(slot) ? ' · 运营替换图' : '')} />
            : `${slotName(slot)} 暂无图片`}
        </div>
        {slot && <figcaption className="flex w-full max-w-[360px] items-center justify-between gap-2 text-[13px] tabular-nums">
          <Button className="chip" data-previous="" isDisabled={upload.isPending || index === 0}
            onPress={() => select(index - 1)}>上一张</Button>
          <span data-current-image="" role="status">{slotName(slot)} · {index + 1} / {slots.length}</span>
          <Button className="chip" data-next="" isDisabled={upload.isPending || index === slots.length - 1}
            onPress={() => select(index + 1)}>下一张</Button>
        </figcaption>}
      </figure>
      <Card render={props => <aside {...props} />} className={rail}>
        {!slot ? <div className="lane-top"><h2>本张决定</h2><Chip className="tag mute">无图位</Chip></div> : <>
          <div className="lane-top"><h2>{slotName(slot)}</h2><Chip className={`tag ${tagClass(status)}`}>{status}</Chip></div>
          {slot.client_variant_id && <p className={`${hint} break-normal wrap-anywhere`}>规格编号 {slot.client_variant_id}</p>}
          <div className="flex flex-wrap gap-2">
            {allowed.length ? allowed.map(choice => <ToggleButton key={choice} isDisabled={disabled}
              className="chip" isSelected={picked?.decision === choice}
              data-decision={choice} onPress={() => update({ decision: choice, attempt_id: choice === 'use_attempt'
                ? picked?.attempt_id ?? slot.current_attempt_id ?? slot.history?.[0]?.attempt_id
                : slot.current_attempt_id ?? undefined })}>{decisionLabels[choice]}</ToggleButton>)
              : <span className={hint}>这个图位没有可选决定</span>}
          </div>
          {picked?.decision === 'use_attempt' && <ReviewSelect label="历史版本" disabled={disabled} value={picked.attempt_id}
            onChange={attempt_id => update({ attempt_id })} options={(slot.history ?? []).map(({ attempt_id }) => ({
              id: attempt_id, text: `尝试 ${attempt_id}${attempt_id === slot.current_attempt_id ? ' · 当前' : ''}`,
            }))} />}
          {picked?.decision === 'reject' && <>
            <TextField isRequired isDisabled={disabled} value={picked.reason || ''} onChange={reason => update({ reason })}>
              <Label className={`${hint} font-semibold`}>返工说明（必填）</Label>
              <TextArea ref={reason} data-reason="" rows={3} className={`${field} block resize-y break-normal wrap-anywhere`} />
            </TextField>
            <ReviewSelect label="返工目标" disabled={disabled} value={picked.target ?? 'writer'}
              onChange={target => update({ target })} options={targets.map(id => ({ id, text: targetLabels[id] }))} />
          </>}
          <section className="grid gap-2.5 border-0 border-t border-solid border-line pt-3.5">
            <h3 className="m-0 text-[14px]">运营替换图片</h3>
            <p className={hint}>{replacement(slot) ? '已保存替换图' : 'JPG、PNG、WebP，最大 20 MB'}</p>
            <Button className="btn ghost justify-self-start" isDisabled={uploadDisabled} onPress={() => fileInput.current?.click()}>
              {replacement(slot) ? '重新上传替换图' : '上传替换图'}
            </Button>
            <input ref={fileInput} type="file" data-replacement-file="" accept="image/jpeg,image/png,image/webp" hidden
              disabled={uploadDisabled} onChange={event => {
                const file = event.target.files?.[0]
                event.target.value = ''
                if (!file) return
                if (file.size > 20 * 1024 * 1024) setFeedback('图片不能超过 20 MB')
                else upload.mutate(file)
              }} />
            <p className="text-[13px] leading-[1.55] break-normal wrap-anywhere" data-replacement-feedback="" role="status">{!product ? (refreshError ? '未能读取任务状态，暂时只能浏览图片。' : '正在读取任务状态，可先浏览图片。') : readOnly ? '此任务当前为只读状态。'
              : upload.isPending ? '正在上传并保存…' : feedback}</p>
          </section>
        </>}
      </Card>
      <div className={gallery} role="group" aria-label="本轮所有图片">
        {slots.map((item, i) => {
          const thumb = preview(item, true)
          const choice = decisions[item.image_key]?.decision
          return <ToggleButton key={item.image_key} data-slot={i} isSelected={index === i}
            className="flex min-w-0 flex-col items-stretch gap-[3px] rounded-[10px] border border-solid border-line bg-white p-1 pb-2 text-start text-[13px] text-ink hover:border-hovered aria-pressed:border-ink aria-pressed:shadow-[inset_0_0_0_1px_var(--color-ink)]"
            isDisabled={upload.isPending} onPress={() => {
              select(i)
              const element = frame.current!
              const top = element.getBoundingClientRect().top
              if (top < 0 || top >= window.innerHeight) element.scrollIntoView({ block: 'start' })
            }}>
            <span className="grid aspect-square w-full grid-cols-1 grid-rows-1 place-items-center overflow-hidden rounded-md bg-soft">
              {thumb ? <img className="block size-full object-contain" alt="" loading="lazy" src={thumb} /> : '暂无图片'}
            </span>
            <strong className="mx-1 mt-[3px]">{slotName(item)}</strong>
            <span className="mx-1 text-[12px] text-muted">{replacement(item) ? '运营替换图' : decisionLabels[choice] || labelStatus(item.status)}</span>
          </ToggleButton>
        })}
      </div>
    </div>
  </Page>
}
