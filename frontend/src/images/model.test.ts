import { afterEach, expect, it, vi } from 'vitest'
import { imageId, prepareSubmission, readDraft, type Slot } from './model'

const main: Slot = {
  image_key: 'main_1', role: 'main', position: 1, status: 'waiting_review', current_attempt_id: 2,
  history: [{ attempt_id: 2, image: { image_id: 'current' } }, { attempt_id: 1, image: { image_id: 'first' } }],
}
const sku: Slot = { image_key: 'sku_3', role: 'sku', position: 3, status: 'waiting_review' }

afterEach(() => vi.unstubAllGlobals())

it('预览区按选中的历史版本、当前版本、最后一次尝试的顺序取图', () => {
  expect(imageId(main, { decision: 'use_attempt', attempt_id: 1 })).toBe('first')
  expect(imageId(main, { decision: 'approve', attempt_id: 1 })).toBe('current')
  expect(imageId({ ...main, current_attempt_id: null })).toBe('first')
  expect(imageId(sku)).toBeUndefined()
})

it('按图位编号恢复草稿，无法读取时仍能进入审核', () => {
  const decisions = { sku_3: { decision: 'reject', reason: '去掉阴影' } }
  const getItem = vi.fn().mockReturnValueOnce(JSON.stringify({ image_key: 'sku_3', decisions })).mockReturnValueOnce('{')
  vi.stubGlobal('localStorage', { getItem })
  expect(readDraft('draft', [main, sku])).toEqual({ index: 1, decisions, status: '已恢复此浏览器的草稿' })
  expect(readDraft('bad', [main, sku])).toEqual({ index: 0, decisions: {}, status: '草稿读取失败' })
})

it('先补齐审核决定，再按图位顺序定位未填写的返工说明', () => {
  expect(prepareSubmission([main, sku], { main_1: { decision: 'reject' } }).message).toContain('还有 1 个图位')
  expect(prepareSubmission([main, sku], { main_1: { decision: 'reject', reason: ' ' }, sku_3: { decision: 'reject' } }))
    .toEqual({ message: '请填写返工说明：主图 1、规格图 3。', focus: main })
})

it('只提交待审图位，只有返工会发送说明和目标', () => {
  expect(prepareSubmission([main, sku], {
    main_1: { decision: 'use_attempt', attempt_id: 1, reason: '旧备注', target: 'copy' },
    sku_3: { decision: 'reject', reason: '去掉阴影' },
    other: { decision: 'drop' },
  }).items).toEqual([
    { image_key: 'main_1', decision: 'use_attempt', attempt_id: 1 },
    { image_key: 'sku_3', decision: 'reject', reason: '去掉阴影', target: 'writer' },
  ])
})
