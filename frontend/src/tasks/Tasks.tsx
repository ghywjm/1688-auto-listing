import { ToggleButton } from '@heroui/react'
import { useQuery } from '@tanstack/react-query'
import { Link, useSearchParams } from 'react-router'
import { labelState, productName, sourceLabel, tagClass } from '../labels'
import { href, Page } from '../ui'
import { loadTasks, workflowFor, workflowText } from './model'

const filters = {
  manual: ['待人工', '暂无待人工处理的任务'],
  running: ['运行中', '暂无运行中的任务'],
  done: ['已完成', '暂无已完成的任务'],
  all: ['全部', '暂无任务'],
}

export default function Tasks() {
  const [params, setParams] = useSearchParams()
  const keys = Object.keys(filters) as (keyof typeof filters)[]
  const filter = keys.find(key => key === params.get('filter')) ?? 'manual'
  const { data, error, isPending } = useQuery({ queryKey: ['tasks'], queryFn: loadTasks })
  const rows = data?.filter(row => filter === 'all' || row.group === filter)

  return <Page pending={isPending} error={error}>
    <div className="toolbar">
      <div className="chips" role="group" aria-label="按任务状态筛选">
        {keys.map(key => <ToggleButton key={key} className={`chip${filter === key ? ' on' : ''}`}
          isSelected={filter === key} onPress={() => {
            params.set('filter', key)
            setParams(params, { replace: true })
          }}>{filters[key][0]}</ToggleButton>)}
      </div>
      <span className="task-count" role="status">{rows && `共 ${rows.length} 条`}</span>
    </div>
    <section className="card task-table" aria-label="任务列表">
      <table>
        <thead><tr><th>商品</th><th>来源</th><th>标题</th><th>属性</th><th>生图</th><th>任务状态</th><th /></tr></thead>
        <tbody>
          {error ? <tr><td colSpan={7}>任务列表读取失败。{error.message}</td></tr>
            : !rows ? <tr><td colSpan={7}>正在读取任务列表…</td></tr>
            : !rows.length ? <tr><td colSpan={7} className="empty-list">{filters[filter][1]}</td></tr>
            : rows.map(({ task, draftDone }) => {
              const state = draftDone ? '草稿已完成' : labelState(task.state)
              return <tr key={task.task_id}>
                <td><div className="prod">
                  <div className="thumb">任务</div>
                  <div><div className="name">{productName(task)}</div><div className="sub">{task.task_id}</div></div>
                </div></td>
                <td><span className="tag mute">{sourceLabel(task.source)}</span></td>
                {(['title', 'attributes', 'images'] as const).map(branch => {
                  const text = workflowText(workflowFor(task, branch))
                  return <td key={branch}><span className={`tag ${tagClass(text)}`} title={text}>
                    {text.length > 28 ? text.slice(0, 28) + '…' : text}
                  </span></td>
                })}
                <td><span className={`tag ${tagClass(state)}`}>{state}</span></td>
                <td><Link className="btn" to={href('detail', task.task_id)}>去处理</Link></td>
              </tr>
            })}
        </tbody>
      </table>
    </section>
  </Page>
}
