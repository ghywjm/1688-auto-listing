import type { ReactNode } from 'react'
import { Link, useLocation, useSearchParams } from 'react-router'

export const pages = {
  tasks: ['/01-tasks.html', '任务'],
  detail: ['/03-detail.html', '任务详情'],
  review: ['/04-product-review.html', '商品资料'],
  images: ['/05-image-review.html', '生图审核'],
  assembly: ['/07-assembly.html', '组装'],
  publish: ['/08-publish-result.html', '发布结果'],
  ops: ['/06-operations.html', '运营配置'],
} as const

export type PageKey = keyof typeof pages
export type TaskProps = { taskId: string; taskError: Error | null }

export function href(page: PageKey, taskId?: string | null) {
  return pages[page][0] + (taskId ? `?task_id=${encodeURIComponent(taskId)}` : '')
}

type PageProps = {
  children: ReactNode
  pending: boolean
  error: Error | null
  flag?: string
}

export function Page({ children, pending, error, flag }: PageProps) {
  const { pathname } = useLocation()
  const [params] = useSearchParams()
  const taskId = params.get('task_id')
  const keys = Object.keys(pages) as PageKey[]
  const active = keys.find(key => pages[key][0] === pathname) ?? 'tasks'
  const status = error ? '接口未连通' : pending ? '正在连接接口' : '已接接口'
  return <>
    <title>{pages[active][1]}</title>
    <header className="app-header">
      <div className="header-left">
        <div className="brand"><span className="mark">上</span>上架工作台</div>
        <nav className="nav" aria-label="主导航">
          {keys.map(key => <Link key={key} to={href(key, taskId)} className={key === active ? 'on' : ''}
            aria-current={key === active ? 'page' : undefined}>{pages[key][1]}</Link>)}
        </nav>
      </div>
      <span className="draft-flag" role="status">{flag || status}</span>
    </header>
    <main className="page" data-page={active} aria-label={active === 'tasks' ? '上架任务' : pages[active][1]}>
      {children}
    </main>
  </>
}
