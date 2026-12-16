import { expect, test, type Page } from '@playwright/test'
import type { Generation, Round, Slot } from '../src/images/model'

const task = '/api/v2/tasks/image-1'
const base = `${task}/image-generations/2`
const reviewPath = `${base}/review`
const main: Slot = {
  image_key: 'main_1', role: 'main', position: 1, status: 'waiting_review', current_attempt_id: 2,
  history: [{ attempt_id: 1, image: { image_id: 'old' } }, { attempt_id: 2, image: { image_id: 'new' } }],
  available_decisions: ['approve', 'reject', 'use_attempt', 'drop'], rework_targets: ['writer', 'copy', 'plan'],
}
const sku: Slot = { ...main, role: 'sku', image_key: 'sku_1', client_variant_id: 'green' }

async function openImages(page: Page, options: { state?: string; round?: Partial<Round>; generation?: Partial<Generation>; shopId?: string; contextReady?: Promise<void> } = {}) {
  const round: Round = { run_no: 3, review_token: 'token-a', images: [main, sku], ...options.round }
  const generation: Generation = {
    generation_revision: 2, selected: true, phase: 'active', commands: [],
    remote: { run_no: round.run_no, status: 'waiting_review' }, ...options.generation,
  }
  const listing = { state: options.state ?? 'REVIEW_REQUIRED' }
  const reads = { generations: 0, round: 0, full: 0 }
  const submissions: unknown[] = []
  await page.route('**/api/**', async route => {
    const request = route.request()
    const path = new URL(request.url()).pathname
    if (request.method() === 'GET') {
      if (path === `${base}/context` && options.shopId) {
        await options.contextReady
        return route.fulfill({ json: { ...listing, revision: 7, image_replacements: {} } })
      }
      if (path === task || path === `${task}/review`) reads.full++
      if (path === task) return route.fulfill({ json: listing })
      if (path === `${task}/review`) return route.fulfill({ json: { revision: 7 } })
      if (path === `${task}/image-generations`) {
        reads.generations++
        return route.fulfill({ json: [generation, { generation_revision: 4, selected: false, phase: 'stopped' }] })
      }
      if (path === reviewPath) {
        reads.round++
        return route.fulfill({ json: round })
      }
      if (path.startsWith(`${base}/images/`)) {
        return route.fulfill({ contentType: 'image/svg+xml', body: '<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"/>' })
      }
    } else if (request.method() === 'POST' && path === reviewPath) {
      const body = request.postDataJSON()
      submissions.push(body)
      generation.commands!.push({ command_id: body.command_id, operation: 'review', status: 'pending', error: null })
      return route.fulfill({ status: 202, json: generation })
    }
    return route.fulfill({ status: 404, json: { detail: '未配置此接口' } })
  })
  if (options.shopId) await page.route('**/api/v2/listing-shops', route => route.fulfill({ json: {
    intake_enabled: false, shops: [{ shop_id: options.shopId, shop_name: '二号店', is_active: true }],
  } }))
  await page.goto('/05-image-review.html?task_id=image-1' + (options.shopId ? `&shop_id=${options.shopId}` : ''))
  await expect(page.locator('[data-current-image]')).toBeVisible()
  return { submissions, generation, round, listing, reads }
}

test('未决请求必须确认计费，取消不发请求，确认后只发给当前店铺', async ({ page }) => {
  const { generation } = await openImages(page, { shopId: 'shop_two', generation: {
    remote: { status: 'blocked', run_no: 3, available_actions: ['stop', 'resume_with_replay'] },
  } })
  const writes: unknown[] = []
  await page.route(`**${base}/resume*`, route => {
    const request = route.request()
    writes.push([new URL(request.url()).search, request.postDataJSON()])
    generation.commands!.push({ command_id: request.postDataJSON().command_id, operation: 'resume', status: 'pending' })
    return route.fulfill({ status: 202, json: generation })
  })
  const button = page.getByRole('button', { name: '重发并续跑' })
  page.once('dialog', async dialog => {
    expect(dialog.message()).toContain('再次计费')
    await dialog.dismiss()
  })
  await button.click()
  expect(writes).toEqual([])
  page.once('dialog', dialog => dialog.accept())
  await button.click()
  await expect(page.getByRole('button', { name: '续跑已排队' })).toBeDisabled()
  expect(writes).toEqual([['?shop_id=shop_two', {
    command_id: expect.any(String), expected_run_no: 3, confirmed_replay: true, allow_uncertain_replay: true,
  }]])
})

test('补齐缺图只发普通续跑命令，排队时禁止重复补图和提交旧审核', async ({ page }) => {
  const { generation } = await openImages(page, { shopId: 'shop_two', generation: {
    remote: { status: 'waiting_review', run_no: 3, available_actions: ['review', 'resume'],
      reason: { code: 'missing_images', message: '有 1 个图位尚未生成，可单独补图。' } },
  } })
  const writes: unknown[] = []
  await page.route(`**${base}/resume*`, route => {
    const body = route.request().postDataJSON()
    writes.push(body)
    generation.commands!.push({ command_id: body.command_id, operation: 'resume', status: 'pending' })
    return route.fulfill({ status: 202, json: generation })
  })
  const fill = page.getByRole('button', { name: '补齐缺图' })
  page.once('dialog', async dialog => {
    expect(dialog.message()).toContain('1 个图位')
    await dialog.dismiss()
  })
  await fill.click()
  expect(writes).toEqual([])
  page.once('dialog', dialog => dialog.accept())
  await fill.click()
  await expect(page.getByRole('button', { name: '补图已排队' })).toBeDisabled()
  await expect(page.getByRole('button', { name: '提交本轮审核' })).toBeDisabled()
  expect(writes).toEqual([{ command_id: expect.any(String), expected_run_no: 3,
    confirmed_replay: false, allow_uncertain_replay: false }])
})

test('已发布的任务不开放续跑', async ({ page }) => {
  await openImages(page, { state: 'PUBLISHED', generation: {
    remote: { status: 'failed', run_no: 3, available_actions: ['resume'] },
  } })
  await expect(page.getByRole('button', { name: /续跑/ })).toHaveCount(0)
})

test('任务状态未返回时可先看图，状态就绪后解锁审核且不请求完整资料', async ({ page }) => {
  let ready!: () => void
  const contextReady = new Promise<void>(resolve => { ready = resolve })
  const { reads } = await openImages(page, { shopId: 'shop_two', contextReady })
  await expect(page.getByRole('figure').getByRole('img')).toHaveJSProperty('naturalWidth', 10)
  await expect(page.locator('[data-slot="0"] img')).toHaveAttribute('src', `${base}/images/new?thumbnail=true&shop_id=shop_two`)
  await expect(page.locator('[data-submit-review]')).toBeDisabled()
  await expect(page.locator('[data-replacement-file]')).toBeDisabled()
  await page.locator('[data-next]').click()
  await expect(page.locator('[data-current-image]')).toContainText('规格图 1')
  ready()
  await expect(page.locator('[data-submit-review]')).toBeEnabled()
  expect(reads.full).toBe(0)
})

test('旧后端返回 404 时保留既有图片审核草稿和未加店铺参数的链接', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('1688:image-review:image-1:2:3:token-a', JSON.stringify({
    image_key: 'main_1', decisions: { main_1: { decision: 'approve', attempt_id: 2 } },
  })))
  await openImages(page)
  await expect(page.getByRole('banner')).toContainText('巨妙')
  await expect(page.locator('[data-draft-status]')).toHaveText('已恢复此浏览器的草稿')
  await expect(page.locator('[data-decision="approve"]')).toHaveAttribute('aria-pressed', 'true')
  await expect(page.getByRole('figure').getByRole('img')).toHaveAttribute('src', `${base}/images/new`)
})

test('缺少决定时列出所有图位并定位第一张未决定图片', async ({ page }) => {
  const { submissions } = await openImages(page)
  await page.getByRole('button', { name: '下一张' }).click()
  let message = ''
  page.once('dialog', async dialog => {
    message = dialog.message()
    await dialog.accept()
  })
  await page.getByRole('button', { name: '提交本轮审核' }).click()
  expect(message).toBe('还有 2 个图位没有决定：主图 1、规格图 1。请逐一选择后提交本轮审核。')
  await expect(page.locator('[data-current-image]')).toContainText('主图 1')
  expect(submissions).toEqual([])
})

test('当前店铺的候选图、换图上传和资料媒体预览使用同一 shop_id', async ({ page }) => {
  const urls: URL[] = []
  page.on('request', request => {
    const url = new URL(request.url())
    if (url.pathname.startsWith('/api/v2/tasks/')) urls.push(url)
  })
  await openImages(page, { shopId: 'shop_two', round: { images: [main] } })
  const preview = page.getByRole('figure').getByRole('img')
  await expect(preview).toHaveAttribute('src', `${base}/images/new?shop_id=shop_two`)
  const media = `${task}/review/media/${'a'.repeat(64)}.png`
  await page.route(`**${base}/replacements/main_1*`, route => {
    const request = route.request()
    expect(request.method()).toBe('POST')
    expect(request.postDataBuffer()!.toString()).toContain('name="expected_revision"\r\n\r\n7')
    expect(request.postDataBuffer()!.toString()).toContain('name="file"; filename="new.png"')
    return route.fulfill({ json: { revision: 8, image_replacements: { '2:main_1': { preview_url: media } } } })
  })
  await page.route(`**${media}*`, route => route.fulfill({
    contentType: 'image/svg+xml', body: '<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"/>',
  }))
  await page.locator('[data-replacement-file]').setInputFiles({ name: 'new.png', mimeType: 'image/png', buffer: Buffer.from('example') })
  await expect(preview).toHaveAttribute('src', `${media}?shop_id=shop_two`)
  await expect(page.locator('[data-slot="0"] img')).toHaveAttribute('src', `${media}?shop_id=shop_two`)
  await expect.poll(() => urls.some(url => url.pathname === media)).toBe(true)
  expect(urls.every(url => url.searchParams.get('shop_id') === 'shop_two')).toBe(true)
})

test('采用历史版本、恢复浏览器草稿并补全返工说明后提交整轮', async ({ page }) => {
  const { submissions } = await openImages(page)
  await page.getByRole('button', { name: '采用历史' }).click()
  await page.getByRole('button', { name: /历史版本/ }).click()
  await page.getByRole('option', { name: '尝试 1' }).click()
  await expect(page.getByRole('figure').getByRole('img')).toHaveAttribute('src', `${base}/images/old`)
  await expect(page.locator('[data-slot="0"] img')).toHaveAttribute('src', `${base}/images/old?thumbnail=true`)
  await page.getByRole('button', { name: '下一张' }).click()
  await page.getByRole('button', { name: '返工' }).click()
  await page.reload()
  await expect(page.locator('[data-draft-status]')).toHaveText('已恢复此浏览器的草稿')
  await expect(page.locator('[data-current-image]')).toContainText('规格图 1')
  await expect(page.locator('[data-slot="0"] img')).toHaveAttribute('src', `${base}/images/old?thumbnail=true`)
  await page.getByRole('button', { name: '上一张' }).click()
  const submit = page.getByRole('button', { name: '提交本轮审核' })
  page.once('dialog', dialog => dialog.accept())
  await submit.click()
  await expect(page.getByLabel('返工说明（必填）')).toBeFocused()
  expect(submissions).toEqual([])
  await page.getByLabel('返工说明（必填）').fill('颜色不符')
  await page.getByRole('button', { name: /返工目标/ }).click()
  await page.getByRole('option', { name: '画面规划' }).click()
  await submit.click()
  await expect(page.getByRole('banner').getByRole('status')).toHaveText('审核已排队')
  await expect(submit).toBeDisabled()
  expect(submissions).toEqual([{
    command_id: expect.any(String), expected_run_no: 3, review_token: 'token-a', items: [
      { image_key: 'main_1', decision: 'use_attempt', attempt_id: 1 },
      { image_key: 'sku_1', decision: 'reject', attempt_id: 2, reason: '颜色不符', target: 'plan' },
    ],
  }])
})

test('运营换图后更新大图与缩略图，连续上传传递新版本，原图决定固定为放弃', async ({ page }) => {
  const { submissions } = await openImages(page, { round: { images: [main, { ...sku, available_decisions: [] }] } })
  const versions: string[] = []
  await page.route(`**${base}/replacements/main_1`, route => {
    const form = route.request().postDataBuffer()!.toString()
    versions.push(form.match(/name="expected_revision"\r\n\r\n(\d+)/)![1])
    const revision = 7 + versions.length
    return route.fulfill({ json: { revision, image_replacements: { '2:main_1': { preview_url: `${base}/images/r${revision}` } } } })
  })
  const file = { name: 'main.png', mimeType: 'image/png', buffer: Buffer.from('example') }
  for (const revision of [8, 9]) {
    const chooser = page.waitForEvent('filechooser')
    await page.getByRole('button', { name: /上传替换图/ }).click()
    await (await chooser).setFiles(file)
    await expect(page.getByRole('figure').getByRole('img')).toHaveAttribute('src', `${base}/images/r${revision}`)
    await expect(page.locator('[data-slot="0"] img')).toHaveAttribute('src', `${base}/images/r${revision}`)
  }
  expect(versions).toEqual(['7', '8'])
  await expect(page.locator('[data-decision="drop"]')).toBeDisabled()
  await expect(page.locator('[data-decision="drop"]')).toHaveAttribute('aria-pressed', 'true')
  await page.locator('[data-submit-review]').click()
  await expect(page.getByRole('banner').getByRole('status')).toHaveText('审核已排队')
  expect(submissions).toMatchObject([{ items: [{ image_key: 'main_1', decision: 'drop' }] }])
})

test('审核凭据冲突时重新加载候选，新轮次不复用旧决定', async ({ page }) => {
  await openImages(page, { round: { images: [main] } })
  await page.route(`**${reviewPath}`, route => route.request().method() === 'POST'
    ? route.fulfill({ status: 409, json: { detail: '审核已过期' } })
    : route.fulfill({ json: { run_no: 4, review_token: 'token-b', images: [main] } }))
  await page.getByRole('button', { name: '通过' }).click()
  page.once('dialog', dialog => dialog.accept())
  await page.locator('[data-submit-review]').click()
  await expect(page.locator('[data-review-progress]')).toHaveText('第 2 版 · 第 4 轮 · 共 1 张 · 已决定 0/1')
  await expect(page.locator('[data-decision="approve"]')).toHaveAttribute('aria-pressed', 'false')
})

test('发布中禁止上传和审核，仍可查看其他图位', async ({ page }) => {
  await openImages(page, { state: 'PUBLISHING' })
  await expect(page.getByRole('button', { name: '上传替换图' })).toBeDisabled()
  await expect(page.locator('[data-replacement-file]')).toBeDisabled()
  await expect(page.locator('[data-decision="approve"]')).toBeDisabled()
  await expect(page.locator('[data-submit-review]')).toBeDisabled()
  await page.locator('[data-next]').click()
  await expect(page.getByText('规格编号 green')).toBeVisible()
})

test('窄屏按大图、决定和缩略图纵向排列，选择缩略图后能继续审核', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 780 })
  await openImages(page)
  const preview = page.getByRole('figure')
  const rail = page.getByRole('complementary')
  const gallery = page.getByRole('group', { name: '本轮所有图片' })
  const [picture, controls, strip] = await Promise.all([preview.boundingBox(), rail.boundingBox(), gallery.boundingBox()])
  expect(controls!.y).toBeGreaterThanOrEqual(picture!.y + picture!.height)
  expect(strip!.y).toBeGreaterThanOrEqual(controls!.y + controls!.height)
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375)
  await gallery.getByRole('button', { name: /规格图 1/ }).click()
  await expect(preview.getByRole('img', { name: '规格图 1' })).toBeInViewport()
  await rail.getByRole('button', { name: '通过' }).click()
  await expect(gallery.getByRole('button', { name: '规格图 1 通过' })).toHaveAttribute('aria-pressed', 'true')
})

test('换图遇到商品资料版本冲突时保留现有候选和决定，提示刷新', async ({ page }) => {
  await openImages(page)
  await page.route(`**${base}/replacements/main_1`, route =>
    route.fulfill({ status: 409, json: { detail: '资料版本冲突' } }))
  await page.locator('[data-decision="approve"]').click()
  await page.locator('[data-replacement-file]').setInputFiles({
    name: 'main.png', mimeType: 'image/png', buffer: Buffer.from('example'),
  })
  await expect(page.locator('[data-replacement-feedback]')).toContainText('资料版本冲突 请刷新页面后重试。')
  await expect(page.getByRole('figure').getByRole('img')).toHaveAttribute('src', `${base}/images/new`)
  await expect(page.locator('[data-decision="approve"]')).toHaveAttribute('aria-pressed', 'true')
  await expect(page.locator('[data-replacement-file]')).toBeEnabled()
})

test('返工中锁定本轮决定，仍保留运营换图入口', async ({ page }) => {
  await openImages(page, {
    round: { review_token: null }, generation: {
      commands: [{ command_id: 'review-a', operation: 'review', status: 'accepted' }],
      remote: { run_no: 3, status: 'running', progress: { finalized_images: 1, dropped_images: 0 } },
    },
  })
  await expect(page.locator('[data-review-progress]')).toContainText('返工中 · 已定稿 1 张 · 已放弃 0 张')
  await expect(page.locator('[data-submit-review]')).toBeDisabled()
  await expect(page.locator('[data-replacement-file]')).toBeEnabled()
})

test('排队后被拒绝会恢复同轮草稿并允许重新提交，拒绝后停止轮询', async ({ page }) => {
  await page.clock.install()
  const { generation, reads, submissions } = await openImages(page, { round: { images: [main] } })
  const submit = page.locator('[data-submit-review]')
  await page.getByRole('button', { name: '返工' }).click()
  await page.getByLabel('返工说明（必填）').fill('保留背景')
  await submit.click()
  await expect(page.getByRole('banner').getByRole('status')).toHaveText('审核已排队')
  await expect(page.getByRole('button', { name: '上传替换图' })).toBeDisabled()
  await expect(page.locator('[data-replacement-file]')).toBeDisabled()
  Object.assign(generation.commands!.at(-1)!, { status: 'rejected', error: '候选不符合要求' })
  generation.commands!.push({ command_id: 'resume', operation: 'resume', status: 'accepted' })
  await page.clock.fastForward(6000)
  await expect(page.locator('[data-draft-status]')).toContainText('候选不符合要求')
  await expect(page.getByLabel('返工说明（必填）')).toHaveValue('保留背景')
  await expect(submit).toBeEnabled()
  await expect(page.locator('[data-replacement-file]')).toBeEnabled()
  const count = reads.generations
  await page.clock.fastForward(15000)
  expect(reads.generations).toBe(count)
  await page.getByRole('button', { name: '通过' }).click()
  await submit.click()
  await expect(page.getByRole('banner').getByRole('status')).toHaveText('审核已排队')
  expect(submissions).toHaveLength(2)
  expect(submissions[1]).toMatchObject({ items: [{ image_key: 'main_1', decision: 'approve' }] })
})

test('排队期间临时刷新失败仍能查看已提交的图片，下次刷新自动恢复', async ({ page }) => {
  await page.clock.install()
  const { generation } = await openImages(page, { round: { images: [main] } })
  await page.getByRole('button', { name: '通过' }).click()
  await page.locator('[data-submit-review]').click()
  const status = page.getByRole('banner').getByRole('status')
  await expect(status).toHaveText('审核已排队')
  await page.route(`**${task}/image-generations`, route =>
    route.fulfill({ status: 503, json: { detail: '服务暂不可用' } }), { times: 1 })
  await page.clock.fastForward(6000)
  await expect(status).toContainText('刷新失败')
  await expect(page.getByRole('figure').getByRole('img')).toHaveAttribute('src', `${base}/images/new`)
  await expect(page.locator('[data-decision="approve"]')).toHaveAttribute('aria-pressed', 'true')
  generation.commands!.at(-1)!.status = 'rejected'
  await page.clock.fastForward(6000)
  await expect(status).toHaveText('上次审核被拒绝')
  await expect(page.locator('[data-submit-review]')).toBeEnabled()
})

test('审核被接收后显示返工，新一轮候选自动加载且不会套用上一轮决定', async ({ page }) => {
  await page.clock.install()
  const { generation, round, reads } = await openImages(page, { round: { images: [main] } })
  const submit = page.locator('[data-submit-review]')
  await page.getByRole('button', { name: '通过' }).click()
  await submit.click()
  await expect(page.getByRole('banner').getByRole('status')).toHaveText('审核已排队')
  generation.commands!.at(-1)!.status = 'accepted'
  generation.remote!.status = 'running'
  round.review_token = null
  await page.clock.fastForward(6000)
  await expect(page.locator('[data-review-progress]')).toContainText('返工中')
  await expect(submit).toBeDisabled()
  generation.remote = { run_no: 4, status: 'waiting_review' }
  Object.assign(round, { run_no: 4, review_token: 'token-b', images: [sku] })
  await page.clock.fastForward(6000)
  await expect(page.locator('[data-review-progress]')).toContainText('第 4 轮 · 共 1 张 · 已决定 0/1')
  await expect(page.locator('[data-current-image]')).toContainText('规格图 1')
  await expect(submit).toBeEnabled()
  const count = reads.generations
  await page.clock.fastForward(15000)
  expect(reads.generations).toBe(count)
})

test('重进页面自动跟进后台排队命令，任务停止后锁定操作并停止请求', async ({ page }) => {
  await page.clock.install()
  const { reads, listing } = await openImages(page, { generation: {
    commands: [{ command_id: 'pending-review', operation: 'review', status: 'pending' }],
  } })
  await expect(page.getByRole('banner').getByRole('status')).toHaveText('审核已排队')
  listing.state = 'WORKFLOW_STOPPED'
  await page.clock.fastForward(6000)
  await expect(page.getByRole('button', { name: '上传替换图' })).toBeDisabled()
  await expect(page.getByRole('banner')).not.toContainText('审核已排队')
  const count = reads.generations
  await page.clock.fastForward(15000)
  expect(reads.generations).toBe(count)
})
