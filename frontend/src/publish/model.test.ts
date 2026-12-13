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

  it('过期的确认、组装和校验不沿用旧的完成状态', () => {
    const stale = publication(task, { ...review, revision: 3 }, null, false)
    expect(stale).toMatchObject({ confirmed: false, assembled: false, prepared: false, canPublish: false })
    expect(stale.lead).toContain('确认商品资料')
    expect(publication(task, { ...review, confirmed_revision: 1 }, null, false).canPublish).toBe(false)
    expect(publication(task, { ...review, failures: { preparation: '缺少商品图片' } }, null, false).canPublish).toBe(false)
  })

  it.each(['PENDING', 'RUNNING', 'WAITING_EXTERNAL'])('%s 区分草稿确认、确认后发布与明确发布', status => {
    const input_data = status === 'WAITING_EXTERNAL' ? { resume_external: true } : { confirm_revision: 0 }
    const draft = publication(task, review, { status, input_data }, false)
    expect(draft.canPublish).toBe(false)
    expect(draft.lead).toContain('草稿')
    expect(draft.lead + draft.feedback).not.toMatch(/发布请求|继续发布|点击/)
    expect(draft.lead).not.toContain('正在组装')
    if (status === 'WAITING_EXTERNAL') expect(draft.lead).toContain('外部服务')

    const automatic = publication(task, { ...review, publish_policy: 'CONFIRM_BEFORE_PUBLISH' }, { status, input_data }, false)
    expect(automatic.canPublish).toBe(false)
    expect(automatic.lead).toContain('发布')
    expect(automatic.lead).not.toContain('发布请求已提交')

    const requested = publication(task, review, { status, input_data: { ...input_data, publish_confirmed: true } }, false)
    expect(requested.canPublish).toBe(false)
    expect(requested.feedback).toContain(status === 'WAITING_EXTERNAL' ? '外部服务' : '发布请求已提交')
    expect(requested.lead).not.toBe(requested.feedback)
    expect(publication(task, review, { status }, true).canPublish).toBe(false)
  })

  it('确认过的资料按当前版本显示实际组装进度', () => {
    const run = { status: 'RUNNING', input_data: { confirm_revision: 2 } }
    const draft = { ...review, prepared_revision: null }
    expect(publication(task, { ...draft, assembled_revision: null }, run, false).lead).toContain('正在组装')
    expect(publication(task, draft, run, false).lead).toContain('已组装')
    expect(publication(task, review, run, false).lead).toContain('已通过校验')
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
