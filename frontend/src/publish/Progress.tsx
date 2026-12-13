import { Fragment } from 'react'
import { Button, Card, Chip } from '@heroui/react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router'
import { api, json, taskPath, type Review, type Task } from '../api'
import { cleanError, policyText, productName, tagClass } from '../labels'
import { Page, usePageRoute, type TaskProps } from '../ui'
import { finished, publication, type Run } from './model'

type Snapshot = { task: Task; review: Review | null; reviewError: Error | null; run: Run | null; submittedRunId?: string }

export default function Progress({ taskId, taskError, page }: TaskProps & { page: 'assembly' | 'publish' }) {
  const { href } = usePageRoute()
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
      return { task, ...details, run, submittedRunId: task.run_id === submittedRunId ? undefined : submittedRunId }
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
  const status = task && publication(task, review ?? null, run ?? null, !!submittedRunId, publish)
  const name = assembly ? '组装' : '发布结果'

  return <Page error={error} pending={query.isPending}>
    <p className="kicker">{assembly ? '商品资料确认之后' : '发布结果'}{task && ` · ${productName(task)}`}</p>
    <div className="hero">
      <div>
        <h1>{name}</h1>
        <p className="lead">{error ? `没有读到${assembly ? '组装进度' : name}：${error.message}`
          : status?.lead ?? (assembly ? '正在读取组装和发布进度…' : '正在读取发布进度…')}</p>
      </div>
      <div className="title-save-row">
        {!assembly && <Link className="btn ghost" to={href('assembly')}>返回组装</Link>}
        <Link className="btn ghost" to={href('review')}>{assembly ? '返回' : '处理'}商品资料</Link>
        {status?.canPublish && !error && review && <Button className="btn" data-publish=""
          isDisabled={publish.isPending} onPress={() => publish.mutate(review.revision)}>
          {publish.isPending ? '正在提交发布…' : '发布到 1688'}
        </Button>}
      </div>
    </div>
    <p className="action-feedback" data-publish-feedback="" data-kind={status?.kind} role="status">{!error && status?.feedback}</p>
    <div role="group" aria-label="发布流程" className="mt-[18px] mb-1 flex flex-wrap items-center gap-2 text-[13px]">
      {['商品资料确认', '组装', '准备发布', '发布结果'].map((step, index) => <Fragment key={step}>
        {index > 0 && <span aria-hidden="true" className="text-hovered">→</span>}
        <Chip aria-current={step === name ? 'step' : undefined}
          className={`rounded-full border border-solid px-3 py-1.5 ${step === name ? 'border-ink bg-ink text-white'
            : index === 0 ? 'border-line bg-white text-ink' : 'border-line bg-white text-muted'}`}>{step}</Chip>
      </Fragment>)}
    </div>
    {assembly ? <Assembly status={status} review={review} />
      : <Result task={task} review={review} status={status} />}
    <p className="note">{!error && (status ? status.note : '正在读取发布设置…')}</p>
  </Page>
}

type Details = { review?: Review | null; status?: ReturnType<typeof publication> }

const failureLabels: Record<string, string> = {
  title: '标题', attributes: '属性', attribute: '属性', images: '图片', operations: '运营配置',
  preparation: '发布准备', workflow: '流程', assembly: '商品组装',
}

function Assembly({ status, review }: Details) {
  const { confirmed, assembled, prepared, label = '读取中' } = status ?? {}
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
            : confirmed ? '商品资料已确认，草稿尚未组装完成。' : '当前版本的商品资料尚未确认。'}</span>
        </li></ul>
      </Card>
      <Card className="panel lane">
        <Card.Header className="lane-top"><Card.Title>准备发布</Card.Title><Chip className={`tag ${prepared ? 'ok' : 'wait'}`}>
          {!review ? '读取中' : prepared ? '校验完成' : '待校验'}
        </Chip></Card.Header>
        <ul className="steps"><li><span className={`dot ${prepared ? 'ok' : 'wait'}`} />
          <span>{!review ? '正在读取素材准备与校验结果…' : prepared ? '素材和发布资料已准备完成。'
            : '当前版本的素材和发布资料尚未通过校验。'}</span>
        </li></ul>
      </Card>
      <Card className="panel lane">
        <Card.Header className="lane-top"><Card.Title>处理提示</Card.Title>
          <Chip className={`tag ${tagClass(label)}`}>{label}</Chip>
        </Card.Header>
        <ul className="steps">{problems.size ? [...problems].map(message =>
          <li key={message}><span className="dot warn" /><span>{message}</span></li>)
          : <li><span className="dot" /><span>{review ? '当前没有商品资料校验问题。' : '正在读取处理提示…'}</span></li>}</ul>
      </Card>
    </div>
  </>
}

function Result({ task, review, status }: Details & { task?: Task }) {
  const label = status?.label ?? '读取中'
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
  </>
}
