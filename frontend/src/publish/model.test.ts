import { describe, expect, it } from 'vitest'
import { finished, publication } from './model'

const task = { state: 'READY_FOR_PUBLISH', last_error: null }
const review = {
  revision: 2, prepared_revision: 2, confirmed_revision: 2, assembled_revision: 2,
  publish_policy: 'DRAFT_ONLY' as const, issues: [], failures: {},
}

describe('发布条件', () => {
  it('只允许发布已校验的当前版本，警告不阻止提交', () => {
    const warning = { field: 'title', message: '标题建议调整', severity: 'warning' }
    expect(publication(task, { ...review, issues: [warning] }, null, false).canPublish).toBe(true)
    for (const data of [null, { ...review, prepared_revision: null }, { ...review, revision: 3 },
      { ...review, issues: [{ ...warning, severity: 'error' }] }]) {
      expect(publication(task, data, null, false).canPublish).toBe(false)
    }
    expect(publication({ ...task, state: 'PUBLISHING' }, review, null, false).canPublish).toBe(false)
  })

  it.each(['PENDING', 'RUNNING', 'WAITING_EXTERNAL'])('识别 %s 的确认和发布请求', status => {
    expect(publication(task, review, { status }, false).canPublish).toBe(true)
    for (const input_data of [{ publish_confirmed: true }, { confirm_revision: 0 }]) {
      const result = publication(task, review, { status, input_data }, false)
      expect(result.canPublish).toBe(false)
      expect(result.feedback).toContain(status === 'WAITING_EXTERNAL' ? '外部服务' : '正在处理中')
    }
    expect(publication(task, review, { status }, true).canPublish).toBe(false)
  })

  it('提交后等待新运行信息时锁定按钮，运行失败后提供重试和处理提示', () => {
    expect(publication(task, review, null, true)).toMatchObject({ canPublish: false, kind: 'ok' })
    const result = publication(task, review, { status: 'FAILED', error: 'Model not exist' }, true)
    expect(result.canPublish).toBe(true)
    expect(result.feedback).toContain('标题模型不存在')
    expect(result.feedback).toContain('重试')
    const missing = { ...review, prepared_revision: null, failures: { preparation: '缺少商品图片' } }
    expect(publication(task, missing, { status: 'WAITING_USER' }, true).feedback).toContain('缺少商品图片')
  })

  it.each(['PUBLISHED', 'PUBLISH_REJECTED', 'PUBLISH_UNKNOWN', 'WORKFLOW_STOPPED'])('%s 停止轮询并清空排队反馈', state => {
    expect(finished(state)).toBe(true)
    expect(publication({ ...task, state }, review, { status: 'RUNNING' }, true))
      .toMatchObject({ canPublish: false, feedback: '' })
  })
})
