import { Card, Chip, Table, ToggleButton } from '@heroui/react'
import { useQuery } from '@tanstack/react-query'
import { Link, useSearchParams } from 'react-router'
import { labelState, productName, sourceLabel, tagClass } from '../labels'
import { Page, tableControlProps, taskFilters, usePageRoute } from '../ui'
import { imageStatusLabel, loadTasks, workflowFor, workflowText } from './model'

const filters = {
  manual: ['待人工', '暂无待人工处理的任务'],
  running: ['运行中', '暂无运行中的任务'],
  done: ['已完成', '暂无已完成的任务'],
  all: ['全部', '暂无任务'],
}

export default function Tasks() {
  const [params, setParams] = useSearchParams()
  const { href, filter = 'manual' } = usePageRoute()
  const { data, error, isPending } = useQuery({ queryKey: ['tasks'], queryFn: loadTasks })
  const rows = data?.filter(row => filter === 'all' || row.group === filter)

  return <Page pending={isPending} error={error}>
    <div className="mt-[22px] mb-3.5 flex items-center justify-between gap-4 max-[961px]:flex-wrap max-[961px]:gap-2">
      <div className="flex flex-wrap gap-2" role="group" aria-label="按任务状态筛选">
        {taskFilters.map(key => <ToggleButton key={key} className="chip"
          isSelected={filter === key} onPress={() => {
            params.set('filter', key)
            setParams(params, { replace: true })
          }}>{filters[key][0]}</ToggleButton>)}
      </div>
      <span className="text-[13px] whitespace-nowrap text-muted tabular-nums" role="status">{rows && `共 ${rows.length} 条`}</span>
    </div>
    <Card className="panel relative overflow-x-auto p-2" role="region" aria-label="任务列表">
      <Table>
        <Table.Content aria-label="任务列表" aria-busy={isPending}>
          <Table.Header>
            <Table.Column isRowHeader>商品</Table.Column>
            <Table.Column>来源</Table.Column>
            <Table.Column>标题</Table.Column>
            <Table.Column>属性</Table.Column>
            <Table.Column>生图</Table.Column>
            <Table.Column>任务状态</Table.Column>
            <Table.Column><span className="sr-only">操作</span></Table.Column>
          </Table.Header>
          <Table.Body renderEmptyState={() => error ? `任务列表读取失败。${error.message}`
            : isPending ? '正在读取任务列表…' : <div className="py-8 text-center text-muted">{filters[filter][1]}</div>}>
            {(error ? [] : rows ?? []).map(({ task, draftDone }) => {
              const state = draftDone ? '草稿已完成' : labelState(task.state)
              return <Table.Row key={task.task_id} id={task.task_id} textValue={productName(task)}>
                <Table.Cell><div className="flex items-center gap-3">
                  <div className="grid size-11 shrink-0 place-items-center rounded-xl bg-[#ececee] text-[11px] text-[#a1a1aa]">任务</div>
                  <div><div className="font-[650]">{productName(task)}</div><div className="sub">{task.task_id}</div></div>
                </div></Table.Cell>
                <Table.Cell><Chip className="tag mute">{sourceLabel(task.source)}</Chip></Table.Cell>
                {(['title', 'attributes', 'images'] as const).map(branch => {
                  const text = branch === 'images' ? imageStatusLabel(task) : workflowText(workflowFor(task, branch))
                  return <Table.Cell key={branch}><Chip className={`tag ${tagClass(text)}`} title={text}>
                    {text.length > 28 ? text.slice(0, 28) + '…' : text}
                  </Chip></Table.Cell>
                })}
                <Table.Cell><Chip className={`tag ${tagClass(state)}`}>{state}</Chip></Table.Cell>
                <Table.Cell focusMode="child">
                  <Link className="btn" to={href('detail', task.task_id)} {...tableControlProps}>去处理</Link>
                </Table.Cell>
              </Table.Row>
            })}
          </Table.Body>
        </Table.Content>
      </Table>
    </Card>
  </Page>
}
