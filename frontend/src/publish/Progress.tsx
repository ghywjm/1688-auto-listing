import { Fragment } from 'react'
import { Button, Card, Chip } from '@heroui/react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router'
import { api, json, taskPath, type Review, type Task } from '../api'
import { cleanError, labelState, policyText, productName, tagClass } from '../labels'
import { href, Page, type TaskProps } from '../ui'
import { finished, publication, type Run } from './model'

type Snapshot = { task: Task; review: Review | null; reviewError: Error | null; run: Run | null; submittedRunId?: string }

export default function Progress({ taskId, taskError, page }: TaskProps & { page: 'assembly' | 'publish' }) {
  const assembly = page === 'assembly'
  const path = taskPath(taskId)
  const client = useQueryClient()
  const queryKey = ['progress', taskId]
  const query = useQuery<Snapshot>({
    queryKey,
    enabled: !!taskId,
    queryFn: async () => {
      const [task, result] = await Promise.all([
        api<Task>(path), api<Review>(`${path}/review`).catch((error: Error) => error),
      ])
      // 发布结果可以独立查看，组装页还需要审核资料。
      const details = result instanceof Error ? { review: null, reviewError: result } : { review: result, reviewError: null }
      if (finished(task.state)) return { task, ...details, run: null }
      // 入队后任务详情里的 run_id 可能仍指向上一次运行。
      const submittedRunId = client.getQueryData<Snapshot>(queryKey)?.submittedRunId
      const runId = submittedRunId || task.run_id
      const run = runId ? await api<Run>(`/api/v2/agent/runs/${encodeURIComponent(runId)}`) : null
      return { task, ...details, run, submittedRunId }
    },
    refetchInterval: ({ state }) => state.data && finished(state.data.task.state) ? false : 5000,
    refetchOnWindowFocus: true,
  })
  const publish = useMutation({
    mutationFn: (revision: number) => api<{ run_id: string }>(`${path}/review/publish`, json('POST', {
      expected_revision: revision, confirmed: true,
    })),
    onSuccess: ({ run_id }) => {
      client.setQueryData<Snapshot>(queryKey, data => data && { ...data, submittedRunId: run_id, run: null })
    },
    onSettled: () => { void client.invalidateQueries({ queryKey }) },
  })

  const error = taskError ?? query.error ?? (assembly ? query.data?.reviewError ?? null : null)
  const { task, review, run, submittedRunId } = query.data ?? {}
  const status = task && publication(task, review ?? null, run ?? null, !!submittedRunId)
  const name = assembly ? '组装' : '发布结果'
  const failed = publish.error && task && !finished(task.state)
  const feedback = publish.isPending ? '正在提交发布请求…' : failed ? `发布提交失败，${publish.error.message}` : status?.feedback
  const kind = publish.isPending ? '' : failed ? 'error' : status?.kind

  return <Page error={error} pending={query.isPending}>
    <p className="kicker">{assembly ? '商品资料确认之后' : '发布结果'}{task && ` · ${productName(task)}`}</p>
    <div className="hero">
      <div>
        <h1>{name}</h1>
        <p className="lead">{error ? `没有读到${assembly ? '组装进度' : name}：${error.message}`
          : status?.lead ?? (assembly ? '正在读取组装和发布进度…' : '正在读取发布进度…')}</p>
      </div>
      <div className="title-save-row">
        {!assembly && <Link className="btn ghost" to={href('assembly', taskId)}>返回组装</Link>}
        <Link className="btn ghost" to={href('review', taskId)}>{assembly ? '返回' : '处理'}商品资料</Link>
        {status?.canPublish && !error && review && <Button className="btn" data-publish=""
          isDisabled={publish.isPending} onPress={() => publish.mutate(review.revision)}>
          {publish.isPending ? '正在提交发布…' : '发布到 1688'}
        </Button>}
      </div>
    </div>
    <p className="action-feedback" data-publish-feedback="" data-kind={kind} role="status">{feedback}</p>
    <div role="group" aria-label="发布流程" className="mt-[18px] mb-1 flex flex-wrap items-center gap-2 text-[13px]">
      {['商品资料确认', '组装', '准备发布', '发布结果'].map((step, index) => <Fragment key={step}>
        {index > 0 && <span aria-hidden="true" className="text-hovered">→</span>}
        <Chip aria-current={step === name ? 'step' : undefined}
          className={`rounded-full border border-solid px-3 py-1.5 ${step === name ? 'border-ink bg-ink text-white'
            : index === 0 ? 'border-line bg-white text-ink' : 'border-line bg-white text-muted'}`}>{step}</Chip>
      </Fragment>)}
    </div>
    {assembly ? <Assembly task={task} review={review} />
      : <Result task={task} review={review} canPublish={!!status?.canPublish && !error && !publish.isPending} />}
  </Page>
}

type Details = { task?: Task; review?: Review | null }

const failureLabels: Record<string, string> = {
  title: '标题', attributes: '属性', attribute: '属性', images: '图片', operations: '运营配置',
  preparation: '发布准备', workflow: '流程', assembly: '商品组装',
}

function Assembly({ task, review }: Details) {
  const assembled = review?.assembled_revision != null
  const prepared = review?.prepared_revision != null
  const label = task ? labelState(task.state) : '读取中'
  const problems = new Set(Object.entries(review?.failures ?? {}).map(([key, value]) =>
    `${failureLabels[key] || '处理提示'}，${cleanError(value)}`))
  for (const issue of review?.issues ?? []) {
    if (issue.severity === 'error') problems.add(issue.message)
  }
  return <>
    <div className="lanes">
      <Card className="panel lane">
        <Card.Header className="lane-top"><Card.Title>组装草稿</Card.Title><Chip className={`tag ${assembled ? 'ok' : 'wait'}`}>
          {!review ? '未开始' : assembled ? '已组装' : '待组装'}
        </Chip></Card.Header>
        <ul className="steps"><li><span className={`dot ${assembled ? 'ok' : 'wait'}`} />
          <span>{!review ? '正在读取组装进度…' : assembled ? '商品资料和图片已组装为商品草稿。'
            : review.confirmed_revision == null ? '请先核对并确认商品资料。' : '商品资料已确认，正在等待组装结果。'}</span>
        </li></ul>
      </Card>
      <Card className="panel lane">
        <Card.Header className="lane-top"><Card.Title>准备发布</Card.Title><Chip className={`tag ${prepared ? 'ok' : 'wait'}`}>
          {!review ? '读取中' : prepared ? '校验完成' : '待校验'}
        </Chip></Card.Header>
        <ul className="steps"><li><span className={`dot ${prepared ? 'ok' : 'wait'}`} />
          <span>{!review ? '正在读取素材准备与校验结果…' : prepared ? '素材和发布资料已准备完成。'
            : '组装完成后，将准备素材并校验发布资料。'}</span>
        </li></ul>
      </Card>
      <Card className="panel lane">
        <Card.Header className="lane-top"><Card.Title>处理提示</Card.Title>
          <Chip className={`tag ${task ? tagClass(label) : 'mute'}`}>{label}</Chip>
        </Card.Header>
        <ul className="steps">{problems.size ? [...problems].map(message =>
          <li key={message}><span className="dot warn" /><span>{message}</span></li>)
          : <li><span className="dot" /><span>{review ? '当前没有待处理问题。' : '正在读取处理提示…'}</span></li>}</ul>
      </Card>
    </div>
    <p className="note">{!review ? '正在读取发布设置…' : review.publish_policy === 'DRAFT_ONLY'
      ? '当前设置为准备后手动发布。完成校验后，点击“发布到 1688”即可正式上架。'
      : `当前设置为${policyText(review.publish_policy)}，发布进度会自动更新。`}</p>
  </>
}

function Result({ task, review, canPublish }: Details & { canPublish: boolean }) {
  const label = task ? labelState(task.state) : '读取中'
  const rows = [
    ['发布设置', task ? policyText(review?.publish_policy) : '读取中'],
    ['任务状态', label],
    ['商品编号', task ? task.published_item_id || '还没有' : '读取中'],
    ['商品链接', !task ? '读取中' : task.product_url ? <a href={task.product_url}>{task.product_url}</a> : '还没有'],
  ] as const
  return <>
    <Card className="panel p-[22px]">
      <Card.Header className="lane-top"><h2 id="result-heading">这条任务</h2>
        <Chip className={`tag ${task ? tagClass(label) : 'mute'}`} data-policy="">{label}</Chip>
      </Card.Header>
      <dl data-result="" aria-labelledby="result-heading" className="m-0">
        {rows.map(([key, value]) => <div key={key}
          className="grid grid-cols-[140px_minmax(0,1fr)] items-center border-b [border-bottom-style:solid] border-line last:border-b-0">
          <dt className="px-4 py-3.5 text-[12px] font-semibold text-muted">{key}</dt>
          <dd className="m-0 p-4 text-[14px] break-normal wrap-anywhere">{value}</dd>
        </div>)}
      </dl>
    </Card>
    <p className="note">{!task ? '正在读取发布设置…' : task.last_error ? cleanError(task.last_error)
      : task.state === 'PUBLISH_UNKNOWN' ? '请先核对 1688 商家后台中的商品记录，再处理此任务。'
      : canPublish && review?.publish_policy === 'DRAFT_ONLY'
        ? '当前任务已准备完成，点击“发布到 1688”继续上架。' : '发布状态和商品链接会自动更新。'}</p>
  </>
}
