import { lazy, Suspense } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider, useQuery } from '@tanstack/react-query'
import { createBrowserRouter, Navigate, Outlet, RouterProvider } from 'react-router'
import { taskPath, type api, type TaskPage } from './api'
import { ListingShopProvider, useShopScope } from './shops'
import { pages, usePageRoute, type PageKey } from './ui'
import { UnsavedForms, useNavigationGuard } from './useUnsavedChanges'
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

async function defaultTask(request: typeof api, images: boolean) {
  const { items } = await request<TaskPage>(`/api/v2/tasks?page=1&page_size=${images ? 50 : 20}`)
  if (!items.length) throw new Error('任务列表是空的')
  if (!images) return (items.find(task => task.source === 'feishu') ?? items[0]).task_id
  for (const task of items) {
    const generations = await request<unknown[]>(`${taskPath(task.task_id)}/image-generations`).catch(() => [])
    if (generations.length) return task.task_id
  }
  return items[0].task_id
}

function TaskView({ page }: { page: Exclude<PageKey, 'tasks' | 'ops'> }) {
  const { taskId, href } = usePageRoute()
  const { api, shopQueryKey } = useShopScope()
  const fallback = useQuery({
    queryKey: shopQueryKey('default-task', page === 'images'), enabled: !taskId,
    queryFn: () => defaultTask(api, page === 'images'), gcTime: 0,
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

function AppLayout() {
  const forms = useNavigationGuard()
  return <UnsavedForms.Provider value={forms}><ListingShopProvider>
    <Suspense fallback={<p className="shop-message lead" role="status">正在加载页面…</p>}>
      <Outlet />
    </Suspense>
  </ListingShopProvider></UnsavedForms.Provider>
}

const router = createBrowserRouter([{
  element: <AppLayout />,
  children: [
    { path: '/', element: <Tasks /> },
    ...(Object.keys(pages) as PageKey[]).map(page => ({
      path: pages[page][0],
      element: page === 'tasks' ? <Tasks /> : page === 'ops' ? <Operations /> : <TaskView page={page} />,
    })),
    { path: '*', element: <Navigate replace to={pages.tasks[0]} /> },
  ],
}])

createRoot(document.getElementById('root')!).render(
  <QueryClientProvider client={client}><RouterProvider router={router} /></QueryClientProvider>,
)
