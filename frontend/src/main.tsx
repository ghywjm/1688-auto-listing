import { lazy, Suspense } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider, useQuery } from '@tanstack/react-query'
import { BrowserRouter, Navigate, Route, Routes, useSearchParams } from 'react-router'
import { api, taskPath, type TaskPage } from './api'
import { href, Page, pages, type PageKey } from './ui'
import './styles.css'

const Tasks = lazy(() => import('./tasks/Tasks'))
const Detail = lazy(() => import('./tasks/Detail'))
const Review = lazy(() => import('./review/Review'))
const Images = lazy(() => import('./images/Images'))
const Progress = lazy(() => import('./publish/Progress'))
const Operations = lazy(() => import('./Operations'))

const client = new QueryClient({
  defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false } },
})

async function defaultTask(images: boolean) {
  const { items } = await api<TaskPage>(`/api/v2/tasks?page=1&page_size=${images ? 50 : 20}`)
  if (!items.length) throw new Error('任务列表是空的')
  if (!images) return (items.find(task => task.source === 'feishu') ?? items[0]).task_id
  for (const task of items) {
    const generations = await api<unknown[]>(`${taskPath(task.task_id)}/image-generations`).catch(() => [])
    if (generations.length) return task.task_id
  }
  return items[0].task_id
}

function TaskView({ page }: { page: Exclude<PageKey, 'tasks' | 'ops'> }) {
  const [params] = useSearchParams()
  const taskId = params.get('task_id') || ''
  const fallback = useQuery({
    queryKey: ['default-task', page === 'images'], enabled: !taskId,
    queryFn: () => defaultTask(page === 'images'), gcTime: 0,
  })
  if (!taskId && fallback.data) return <Navigate replace to={href(page, fallback.data)} />
  const props = { taskId, taskError: taskId ? null : fallback.error }
  switch (page) {
    case 'detail': return <Detail key={taskId} {...props} />
    case 'review': return <Review key={taskId} {...props} />
    case 'images': return <Images key={taskId} {...props} />
    default: return <Progress key={taskId} {...props} page={page} />
  }
}

createRoot(document.getElementById('root')!).render(
  <QueryClientProvider client={client}>
    <BrowserRouter>
      <Suspense fallback={<Page pending error={null}><p className="lead">正在加载页面…</p></Page>}>
        <Routes>
          <Route path="/" element={<Tasks />} />
          {(Object.keys(pages) as PageKey[]).map(page =>
            <Route key={page} path={href(page)} element={page === 'tasks' ? <Tasks />
              : page === 'ops' ? <Operations /> : <TaskView page={page} />} />)}
          <Route path="*" element={<Navigate replace to={href('tasks')} />} />
        </Routes>
      </Suspense>
    </BrowserRouter>
  </QueryClientProvider>,
)
