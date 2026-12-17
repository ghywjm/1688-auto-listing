import { expect, test } from 'vitest'
import { taskStatus, workflowText } from './model'

const task = { state: 'REVIEW_REQUIRED', automation_halted: false, workflows: {} }
const running = { status: 'RUNNING', last_error: null }

test('暂停的运行任务优先进入待人工，成功和已完成草稿仍归为已完成', () => {
  const active = { ...task, state: 'WORKFLOWS_RUNNING' }
  const ready = { ...task, state: 'READY_FOR_PUBLISH' }
  expect(taskStatus({ ...active, automation_halted: true }, false)).toEqual({ group: 'manual', state: '自动流程已暂停' })
  expect(taskStatus(active, false).group).toBe('running')
  expect(taskStatus(ready, false).group).toBe('manual')
  expect(taskStatus(ready, true)).toEqual({ group: 'done', state: '草稿已完成' })
  const previous = { ...task, workflows: { images: running } }
  expect(taskStatus({ ...previous, state: 'PUBLISHED', automation_halted: true }, false).group).toBe('done')
  expect(taskStatus({ ...previous, state: 'WORKFLOW_STOPPED' }, false).group).toBe('all')
  expect(taskStatus({ ...previous, state: 'PUBLISH_UNKNOWN' }, false).group).toBe('manual')
})

test('资料待确认时按正在执行的环节显示任务状态，审核或阻塞后回到待人工', () => {
  for (const [name, label] of [['title', '标题'], ['attributes', '属性'], ['images', '生图']]) {
    expect(taskStatus({ ...task, workflows: { [name]: running } }, false))
      .toEqual({ group: 'running', state: `${label}运行中` })
  }
  expect(taskStatus({ ...task, workflows: { title: running, images: running } }, false))
    .toEqual({ group: 'running', state: '多项运行中' })
  for (const status of ['QUEUED', 'CREATING', 'STOPPING']) {
    expect(taskStatus({ ...task, workflows: { images: { status, last_error: null } } }, false).group).toBe('running')
  }
  for (const status of ['WAITING_REVIEW', 'BLOCKED', 'DONE', 'FAILED']) {
    expect(taskStatus({ ...task, workflows: { images: { status, last_error: null } } }, false).group).toBe('manual')
  }
})

test('完成后仍显示业务失败，恢复运行后改用运行状态', () => {
  const last_error = 'search_category HTTP 401; log_id=test'
  expect(workflowText({ status: 'COMPLETED', last_error })).toBe('1688 接口需要商家授权')
  expect(workflowText({ status: 'RUNNING', last_error })).toBe('运行中')
  expect(workflowText({ status: 'FAILED', last_error: '任务失败; log_id=123' })).toBe('任务失败')
})
