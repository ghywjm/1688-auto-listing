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

async function openImages(page: Page, options: { state?: string; round?: Partial<Round>; generation?: Partial<Generation> } = {}) {
  const generation = { generation_revision: 2, selected: true, phase: 'active', ...options.generation }
  const round = { run_no: 3, review_token: 'token-a', images: [main, sku], ...options.round }
  const submissions: unknown[] = []
  await page.route('**/api/**', route => {
    const request = route.request()
    const path = new URL(request.url()).pathname
    if (request.method() === 'GET') {
      if (path === task) return route.fulfill({ json: { state: options.state ?? 'REVIEW_REQUIRED' } })
      if (path === `${task}/review`) return route.fulfill({ json: { revision: 7 } })
      if (path === `${task}/image-generations`) return route.fulfill({ json: [generation, { generation_revision: 4 }] })
      if (path === reviewPath) return route.fulfill({ json: round })
      if (path.startsWith(`${base}/images/`)) {
        return route.fulfill({ contentType: 'image/svg+xml', body: '<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"/>' })
      }
    } else if (request.method() === 'POST' && path === reviewPath) {
      submissions.push(request.postDataJSON())
      return route.fulfill({ status: 202, json: {} })
    }
    return route.fulfill({ status: 404, json: { detail: '未配置此接口' } })
  })
  await page.goto('/05-image-review.html?task_id=image-1')
  await expect(page.locator('[data-current-image]')).toBeVisible()
  return submissions
}

test('采用历史版本、恢复浏览器草稿并补全返工说明后提交整轮', async ({ page }) => {
  const submissions = await openImages(page)
  await page.getByRole('button', { name: '采用历史' }).click()
  await page.getByRole('button', { name: /历史版本/ }).click()
  await page.getByRole('option', { name: '尝试 1' }).click()
  await expect(page.getByRole('figure').getByRole('img')).toHaveAttribute('src', `${base}/images/old`)
  await page.getByRole('button', { name: '下一张' }).click()
  await page.getByRole('button', { name: '返工' }).click()
  await page.reload()
  await expect(page.locator('[data-draft-status]')).toHaveText('已恢复此浏览器的草稿')
  await expect(page.locator('[data-current-image]')).toContainText('规格图 1')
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
  const submissions = await openImages(page, { round: { images: [main, { ...sku, available_decisions: [] }] } })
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
      commands: [{ operation: 'review', status: 'accepted' }],
      remote: { status: 'running', progress: { finalized_images: 1, dropped_images: 0 } },
    },
  })
  await expect(page.locator('[data-review-progress]')).toContainText('返工中 · 已定稿 1 张 · 已放弃 0 张')
  await expect(page.locator('[data-submit-review]')).toBeDisabled()
  await expect(page.locator('[data-replacement-file]')).toBeEnabled()
})
