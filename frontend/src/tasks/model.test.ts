import { expect, test } from 'vitest'
import { taskGroup, workflowText } from './model'

test('暂停的运行任务优先进入待人工，成功和已完成草稿仍归为已完成', () => {
  expect(taskGroup({ state: 'WORKFLOWS_RUNNING', automation_halted: true }, false)).toBe('manual')
  expect(taskGroup({ state: 'WORKFLOWS_RUNNING', automation_halted: false }, false)).toBe('running')
  expect(taskGroup({ state: 'READY_FOR_PUBLISH', automation_halted: false }, false)).toBe('manual')
  expect(taskGroup({ state: 'READY_FOR_PUBLISH', automation_halted: false }, true)).toBe('done')
  expect(taskGroup({ state: 'PUBLISHED', automation_halted: true }, false)).toBe('done')
  expect(taskGroup({ state: 'WORKFLOW_STOPPED', automation_halted: false }, false)).toBe('all')
})

test('完成后仍显示业务失败，恢复运行后改用运行状态', () => {
  const last_error = 'search_category HTTP 401; log_id=test'
  expect(workflowText({ status: 'COMPLETED', last_error })).toBe('1688 接口需要商家授权')
  expect(workflowText({ status: 'RUNNING', last_error })).toBe('运行中')
  expect(workflowText({ status: 'FAILED', last_error: '任务失败; log_id=123' })).toBe('任务失败')
})
