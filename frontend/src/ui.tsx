import type { KeyboardEvent, ReactNode, SyntheticEvent } from 'react'
import { Chip } from '@heroui/react'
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

// 表格内的编辑控件和链接保留自己的焦点及 Tab 顺序，避免焦点被移到整行。
export const tableControlProps = {
  onFocus: (event: SyntheticEvent) => event.stopPropagation(),
  onKeyDown: (event: KeyboardEvent) => { if (event.key === 'Tab') event.stopPropagation() },
}

export const taskFilters = ['manual', 'running', 'done', 'all'] as const

export function usePageRoute() {
  const [params] = useSearchParams()
  const taskId = params.get('task_id') || ''
  const filter = taskFilters.find(key => key === params.get('filter'))
  function href(page: PageKey, targetId = taskId) {
    const search = new URLSearchParams()
    if (targetId) search.set('task_id', targetId)
    if (filter) search.set('filter', filter)
    return pages[page][0] + (search.size ? `?${search}` : '')
  }
  return { taskId, filter, href }
}

type PageProps = {
  children: ReactNode
  pending: boolean
  error: Error | null
  flag?: string
}

export function Page({ children, pending, error, flag }: PageProps) {
  const { pathname } = useLocation()
  const { href } = usePageRoute()
  const keys = Object.keys(pages) as PageKey[]
  const active = keys.find(key => pages[key][0] === pathname) ?? 'tasks'
  const status = error ? '接口未连通' : pending ? '正在连接接口' : '已接接口'
  return <>
    <title>{pages[active][1]}</title>
    <header className="flex h-[60px] items-center justify-between border-0 border-b border-solid border-line bg-white/92 px-7
      max-[961px]:h-auto max-[961px]:flex-wrap max-[961px]:gap-2 max-[961px]:px-4 max-[961px]:py-2.5">
      <div className="flex items-center max-[961px]:contents">
        <div className="flex items-center gap-2.5 text-[15px] font-[650]">
          <span className="grid size-[26px] place-items-center rounded-lg bg-ink text-[12px] font-bold text-white">上</span>上架工作台
        </div>
        <nav className="ml-7 flex gap-1.5 max-[961px]:order-3 max-[961px]:ml-0 max-[961px]:w-full max-[961px]:overflow-x-auto" aria-label="主导航">
          {keys.map(key => <Link key={key} to={href(key)}
            className="flex-none rounded-full px-3 py-[7px] text-[14px] text-muted no-underline aria-[current=page]:bg-ink aria-[current=page]:text-white"
            aria-current={key === active ? 'page' : undefined}>{pages[key][1]}</Link>)}
        </nav>
      </div>
      <Chip className="rounded-full border border-solid border-line bg-white px-2.5 py-[5px] text-[12px] text-muted" role="status">
        {flag || status}
      </Chip>
    </header>
    <main className="mx-auto mt-7 mb-12 w-[calc(100%-56px)] max-w-[1180px] max-[961px]:mt-5 max-[961px]:w-[calc(100%-32px)]"
      data-page={active} aria-label={active === 'tasks' ? '上架任务' : pages[active][1]}>
      {children}
    </main>
  </>
}
