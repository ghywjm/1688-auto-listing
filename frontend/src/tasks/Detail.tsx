import { useState, type ReactNode } from 'react'
import { Button, Card, Chip } from '@heroui/react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router'
import { api, ApiError, json, reviewUnit, taskPath, type Branch, type Capability, type Review, type Task, type TaskPage } from '../api'
import AttributeRecovery from './AttributeRecovery'
import { useShopScope } from '../shops'
import { hasUnresolvedRequest, type Generation } from '../images/model'
import ResumeImages from '../images/ResumeImages'
import { categoryAuthorizationError, cleanError, labelState, labelStatus, productName, sourceLabel, tagClass } from '../labels'
import { Page, usePageRoute, type TaskProps } from '../ui'
import { imageStatusLabel, workflowFor } from './model'

type Shop = {
  shop_id: string
  shop_name: string
  is_active: boolean
  access_token_expires_at: string
  refresh_token_expires_at: string
}

function ShopAuthorization() {
  const { shopId, shopQueryKey, legacy, shop } = useShopScope()
  const { data, error } = useQuery({
    queryKey: shopQueryKey('shop-authorization'),
    queryFn: async () => legacy ? (await api<{ shops: Shop[] }>('/api/v2/shops?active_only=false')).shops
      : [await api<Shop>(`/api/v2/shops/${encodeURIComponent(shopId)}`)],
  })
  const date = new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', dateStyle: 'medium', timeStyle: 'short' })
  return <section id="shop-authorization" aria-label="店铺授权详情"
    className="mt-3 border-0 border-t border-solid border-line pt-3 text-[13px] leading-[1.6] break-normal wrap-anywhere">
    <div role="status">
      {error instanceof ApiError && error.status === 404 && shop?.account_bound ? `${shop.shop_name} 已关联 1688 账号，暂无授权到期记录。`
        : error ? `店铺授权读取失败：${error.message}` : !data ? '正在读取店铺授权…'
        : !data.length ? '店铺管理中暂无授权记录。' : data.map(item =>
          <dl key={item.shop_id} className="m-0 mt-1.5">
            <dt className="font-semibold">{item.shop_name} · {item.is_active ? '已启用' : '已停用'}</dt>
            <dd className="m-0 my-0.5">访问凭证到期时间 {date.format(new Date(item.access_token_expires_at))}</dd>
            <dd className="m-0 my-0.5">刷新凭证到期时间 {date.format(new Date(item.refresh_token_expires_at))}</dd>
          </dl>)}
    </div>
  </section>
}

function Lane({ name, status, line, children }: { name: string; status: string; line?: string; children: ReactNode }) {
  const kind = tagClass(status)
  return <Card className="panel lane">
    <Card.Header className="lane-top"><h2>{name}</h2><Chip className={`tag ${kind}`}>{status}</Chip></Card.Header>
    <ul className="steps">{line && <li><span className={`dot ${kind}`} /><span>{line}</span></li>}</ul>
    {children}
  </Card>
}

type CapabilityLaneProps = {
  branch: Branch
  task?: Task
  review?: Review
  capability?: Capability
  error: Error | null
}

function CapabilityLane({ branch, task, review, capability, error }: CapabilityLaneProps) {
  const { href } = usePageRoute()
  const { api, shopQueryKey } = useShopScope()
  const [showAuth, setShowAuth] = useState(false)
  const [recovery, setRecovery] = useState<Review>()
  const client = useQueryClient()
  const name = branch === 'title' ? '标题' : '属性'
  const workflow = task && workflowFor(task, branch)
  const result = review?.candidates[branch]
  const business = capability?.business_status || result?.business_status
  const status = business && business !== 'PENDING' ? business
    : capability?.technical_status || workflow?.status || result?.execution_status
  const reason = status && ['FAILED', 'PARTIAL_SUCCESS', 'COMPLETED'].includes(status)
    ? capability?.last_error || workflow?.last_error || result?.failure_reason || '' : ''
  const needsAuth = branch === 'attributes' && categoryAuthorizationError(reason)
  const total = result?.all_candidates?.length
  const showTitles = branch === 'title' && (review?.product.title_candidates.length || total ||
    result?.selected_title || result?.review_candidates?.length ||
    (business === 'SUCCESS' && capability?.available_actions.includes('view')))
  let line = cleanError(reason)
  const unit = branch === 'attributes' && review && !review.pending_candidates?.includes('attributes') && reviewUnit(review)
  const needsUnit = !!unit && unit.required && !unit.value.trim()
  if (unit && result?.unresolved_fields?.join() === 'cbuUnit' && reason.includes('动态 Schema')) {
    line = needsUnit ? '缺少必填的计量单位。' : '已补填计量单位，确认资料时将重新校验。'
  }
  if (needsAuth) line = /HTTP\s*401/i.test(reason) ? '本次 1688 类目查询返回 401，需要用户授权。' : '本次 1688 类目查询需要用户授权。'
  else if (branch === 'title' && total && business !== 'PENDING') {
    line = result.valid_count != null ? `${total} 条候选中有 ${result.valid_count} 条通过质检。` : `已生成 ${total} 条候选标题。`
  }

  const resume = useMutation({
    mutationFn: (choice?: { category_id: number; expected_revision: number }) =>
      api(`/api/v2/agent/sessions/${encodeURIComponent(task!.session_id!)}/capabilities/${branch}/resume`,
        choice ? json('POST', choice) : { method: 'POST' }),
    onSuccess: () => setRecovery(undefined),
    onSettled: async (_, err) => {
      if (!err || (err instanceof ApiError && err.status === 409)) {
        await Promise.all(['task', 'review', 'capabilities'].map(key =>
          client.invalidateQueries({ queryKey: shopQueryKey(key, task?.task_id) })))
      }
    },
  })
  let feedback = ''
  if (resume.isPending) feedback = `正在提交${name}恢复…`
  else if (resume.error) feedback = `${name}恢复失败：${resume.error.message}`
  else if (error) feedback = `${name}操作状态读取失败：${error.message}`
  else if (branch === 'attributes' && capability?.technical_status === 'RUNNING') feedback = '正在恢复属性…'
  else if (branch === 'attributes' && business === 'FAILED' && capability?.remaining_attempts === 0) feedback = '本任务的一次人工重试已使用。'
  else if (resume.isSuccess) feedback = `${name}恢复请求已受理。`

  const pending = branch === 'attributes' && review?.pending_candidates?.includes('attributes')
  const retry = capability?.available_actions.includes('resume') && business !== 'SUCCESS'
  const manual = branch === 'attributes' && ['FAILED', 'PARTIAL_SUCCESS'].includes(business ?? '') &&
    capability?.remaining_attempts === 0 && capability.technical_status !== 'RUNNING'
  return <Lane name={name} status={!task ? '读取中' : needsAuth ? '类目未授权' : labelStatus(status)} line={line}>
    <div className="actions mt-3.5 empty:hidden">
      {!!showTitles && <Link className="btn ghost" to={href('review')}>查看候选标题</Link>}
      {needsUnit && <Link className="btn" to={href('review')}>补填计量单位</Link>}
      {pending && <Link className="btn" to={href('review')}>查看并采用属性候选{result?.replacement_category && ` · ${result.replacement_category.category_name}`}</Link>}
      {!pending && task?.session_id && (retry || manual) &&
        <Button className="btn ghost" isDisabled={resume.isPending || (branch === 'attributes' && !review)}
          onPress={() => {
            if (branch === 'title') resume.mutate(undefined)
            else { resume.reset(); setRecovery(review) }
          }}>{retry ? `恢复${name}` : '手动填写属性'}</Button>}
      {needsAuth && <Button className="btn ghost" aria-controls="shop-authorization" aria-expanded={showAuth}
        onPress={() => setShowAuth(!showAuth)}>{showAuth ? '收起授权详情' : '查看授权'}</Button>}
    </div>
    <p className="action-feedback" role="status">{feedback}</p>
    {needsAuth && showAuth && <ShopAuthorization />}
    {recovery && task && <AttributeRecovery taskId={task.task_id} initial={recovery} reason={line}
      remaining={retry ? capability?.remaining_attempts ?? 1 : 0} busy={resume.isPending} error={resume.error}
      onClose={() => setRecovery(undefined)} onSubmit={resume.mutate} />}
  </Lane>
}

const refresh = { refetchInterval: 5000, refetchOnWindowFocus: true }

export default function Detail({ taskId, taskError }: TaskProps) {
  const { api, shopQueryKey } = useShopScope()
  const { href } = usePageRoute()
  const path = taskPath(taskId)
  const options = { ...refresh, enabled: !!taskId }
  const taskQuery = useQuery({ ...options, queryKey: shopQueryKey('task', taskId), queryFn: () => api<Task>(path) })
  const task = taskQuery.data
  const review = useQuery({ ...options, queryKey: shopQueryKey('review', taskId), queryFn: () => api<Review>(`${path}/review`) })
  const capabilities = useQuery({
    ...refresh, enabled: !!task?.session_id, queryKey: shopQueryKey('capabilities', taskId),
    queryFn: () => api<{ capabilities: Capability[] }>(`/api/v2/agent/sessions/${encodeURIComponent(task!.session_id!)}/capabilities`),
  })
  const generations = useQuery({ ...options, queryKey: shopQueryKey('image-generations', taskId),
    queryFn: () => api<Generation[]>(`${path}/image-generations`) })
  const related = useQuery({
    ...refresh, enabled: !!task?.source_record_id, queryKey: shopQueryKey('related-tasks', taskId),
    queryFn: () => api<TaskPage>('/api/v2/tasks?page=1&page_size=100'),
  })
  const latest = task && related.data?.items.filter(item => item.source_record_id === task.source_record_id && item.created_at > task.created_at)
    .sort((a, b) => b.created_at.localeCompare(a.created_at))[0]
  const error = taskError ?? taskQuery.error
  const generation = generations.data?.find(item => item.selected) ?? generations.data?.at(-1)
  const remote = generation?.remote
  const progress = remote?.progress
  const running = task?.state !== 'WORKFLOW_STOPPED' && ['queued', 'running', 'stopping'].includes(remote?.status ?? '')
  const unresolved = hasUnresolvedRequest(remote)
  const imageLabel = generations.error ? '读取失败' : unresolved ? '待核实' : task ? imageStatusLabel(task, generation) : '读取中'
  const imageLine = generations.error?.message || (unresolved ? '供应方尚未确认生图结果，暂时无法提交审核。'
    : cleanError(generation?.last_error || remote?.reason?.message))
    || (progress?.total_images ? `已生成 ${progress.generated_images}/${progress.total_images} 张`
      : remote?.status === 'running' ? '正在分析商品与规划图片，图片数量待方案确定。' : '')
  return <Page error={error} pending={taskQuery.isPending}>
    {task && <p className="kicker">{sourceLabel(task.source)} · {running ? '生图' + imageLabel : labelState(task.state)}</p>}
    <div className="hero">
      <div>
        <h1 className="m-0">{task ? productName(task) : '任务详情'}</h1>
        {error && <p className="lead">没有读到任务：{error.message}</p>}
        {latest && <p className="hint" role="status">此为历史任务，该商品已有新一轮任务。
          <Link to={href('detail', latest.task_id)}>查看最新任务</Link></p>}
      </div>
      <div className="actions">
        <Link className="btn ghost" to={href('review')}>商品资料</Link>
        <Link className="btn" to={href('images')}>生图审核</Link>
      </div>
    </div>
    <div className="lanes">
      {(['title', 'attributes'] as const).map(branch => <CapabilityLane key={branch} branch={branch} task={task}
        review={review.data} error={capabilities.error} capability={capabilities.data?.capabilities.find(item => item.name === branch)} />)}
      <Lane name="生图" status={imageLabel} line={imageLine}>
        <div className="actions mt-3.5 items-center [&_.btn]:h-11">
          <Link className="btn" to={href('images')}>
            {unresolved ? progress?.generated_images ? '查看已有图片' : '查看生图进度' : '去审核图片'}
          </Link>
          {generation && <ResumeImages taskId={taskId} generation={generation} state={task?.state} />}
        </div>
      </Lane>
    </div>
    {review.error && <p className="note text-fail" role="alert">商品资料读取失败：{review.error.message}</p>}
  </Page>
}
