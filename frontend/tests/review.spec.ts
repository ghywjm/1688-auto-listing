import { expect, test, type Page } from '@playwright/test'
import type { Review } from '../src/api'

const taskPath = '/api/v2/tasks/review-1'
const reviewPath = `${taskPath}/review`
const product = {
  title: '收纳箱', selected_title: '收纳箱原始标题', title_candidates: ['收纳箱原始标题', '收纳箱候选标题'],
  attributes: { size: { label: '容量', value: '30L' } },
}

async function openReview(page: Page, fields: Partial<Review> = {}, state = 'REVIEW_REQUIRED', filter?: string) {
  let review: Review = {
    task_id: 'review-1', revision: 7, publish_policy: 'DRAFT_ONLY', confirmed_revision: null,
    prepared_revision: null, assembled_revision: null, pending_candidates: ['attributes'],
    candidates: { attributes: { output: { cat_prop: { color: { label: '颜色', text: ['白色', '米色'] } } } } },
    failures: {}, issues: [], product, ...fields,
  }
  const writes: { method: string; path: string; body: unknown }[] = []
  await page.route('**/api/**', async route => {
    const request = route.request()
    const path = new URL(request.url()).pathname
    const method = request.method()
    if (method === 'GET') {
      if (path === taskPath) return route.fulfill({ json: { task_id: review.task_id, state, workflows: {} } })
      if (path === reviewPath) return route.fulfill({ json: review })
    } else {
      const body = request.postDataJSON()
      writes.push({ method, path, body })
      if (method === 'PATCH' && path === reviewPath) {
        review = { ...review, revision: review.revision + 2, product: { ...review.product, ...body.changes } }
        return route.fulfill({ json: review })
      }
      if (method === 'POST' && path === `${reviewPath}/candidates/attributes/adopt`) {
        review = { ...review, revision: review.revision + 1, pending_candidates: [],
          product: { ...review.product, attributes: review.candidates.attributes!.output!.cat_prop! } }
        return route.fulfill({ json: review })
      }
      if (method === 'POST' && path === `${reviewPath}/confirm`) return route.fulfill({ json: {} })
    }
    return route.fulfill({ status: 404, json: { detail: '未配置此接口' } })
  })
  await page.goto('/04-product-review.html?task_id=review-1' + (filter ? `&filter=${filter}` : ''))
  await expect(page.getByRole('heading', { name: '商品图片' })).toBeVisible()
  return writes
}

test('选择标题后立即保存，采用属性保留草稿，确认使用最新版本且不触发正式发布', async ({ page }) => {
  const writes = await openReview(page, {}, 'REVIEW_REQUIRED', 'all')
  const input = page.getByLabel('修改标题')
  const save = page.getByRole('button', { name: '保存标题' })
  await expect(page.locator('[data-confirm-policy]')).toContainText('准备后手动发布')
  await expect(save).toBeDisabled()
  await expect(page.getByRole('button', { name: /收纳箱原始标题/ })).toHaveAttribute('aria-pressed', 'true')
  await page.getByRole('button', { name: '收纳箱候选标题' }).click()
  await expect(input).toHaveValue('收纳箱候选标题')
  await expect(page.getByRole('button', { pressed: true })).toContainText('收纳箱候选标题')
  await expect(page.locator('[data-title-save-status]')).toHaveText('标题已保存')
  await input.fill('  手动补充的标题  ')
  await expect(save).toBeEnabled()
  await expect(page.locator('[data-title-save-status]')).toHaveText('尚未保存')
  await expect(page.locator('[data-attrs]')).toContainText('白色、米色')
  await expect(page.locator('[data-attrs]')).not.toContainText('30L')
  await page.getByRole('button', { name: '采用属性候选' }).click()
  await expect(page.locator('[data-attribute-save-status]')).toHaveText('属性候选已采用')
  await expect(page.getByRole('button', { name: '采用属性候选' })).toHaveCount(0)
  await expect(input).toHaveValue('  手动补充的标题  ')
  await page.getByRole('button', { name: '确认并准备发布' }).click()
  await expect(page).toHaveURL('/07-assembly.html?task_id=review-1&filter=all')
  await expect(page.getByRole('link', { name: '返回商品资料' })).toHaveAttribute('href', '/04-product-review.html?task_id=review-1&filter=all')
  expect(writes).toEqual([
    { method: 'PATCH', path: reviewPath, body: { expected_revision: 7, changes: { selected_title: '收纳箱候选标题' } } },
    { method: 'POST', path: `${reviewPath}/candidates/attributes/adopt`, body: { expected_revision: 9 } },
    { method: 'PATCH', path: reviewPath, body: { expected_revision: 10, changes: { selected_title: '手动补充的标题' } } },
    { method: 'POST', path: `${reviewPath}/confirm`, body: { expected_revision: 12, confirmed: true } },
  ])
})

test('未保存的标题在离开和选用其他候选前确认，取消保留草稿，保存后直接放行', async ({ page }) => {
  const writes = await openReview(page)
  const input = page.getByLabel('修改标题')
  const dialogs: string[] = []
  page.on('dialog', async dialog => {
    dialogs.push(dialog.message())
    await dialog.dismiss()
  })
  await input.fill('手写标题')
  await page.getByRole('link', { name: '打开图片替换' }).click()
  await expect.poll(() => dialogs.length).toBe(1)
  await expect(input).toHaveValue('手写标题')
  await page.getByRole('button', { name: '收纳箱候选标题' }).click()
  await expect.poll(() => dialogs.length).toBe(2)
  await expect(input).toHaveValue('手写标题')
  expect(writes).toEqual([])
  await page.getByRole('button', { name: '保存标题' }).click()
  await expect(page.locator('[data-title-save-status]')).toHaveText('标题已保存')
  await page.getByRole('link', { name: '打开图片替换' }).click()
  await expect(page).toHaveURL('/05-image-review.html?task_id=review-1')
  expect(dialogs).toHaveLength(2)
  expect(writes).toHaveLength(1)
})

test('人工重试仅返回新标题时能看到新旧候选，点击前保留原来的标题', async ({ page }) => {
  const writes = await openReview(page, {
    pending_candidates: ['title'], candidates: { title: { selected_title: '人工重试的新标题' } },
  })
  await expect(page.locator('[data-titles]').getByRole('button').first()).toHaveText('人工重试的新标题')
  await expect(page.getByRole('button', { name: '收纳箱候选标题' })).toBeVisible()
  await expect(page.getByLabel('修改标题')).toHaveValue(product.selected_title)
  expect(writes).toEqual([])
  await page.getByRole('button', { name: '人工重试的新标题' }).click()
  await expect(page.getByLabel('修改标题')).toHaveValue('人工重试的新标题')
  expect(writes).toEqual([
    { method: 'PATCH', path: reviewPath, body: { expected_revision: 7, changes: { selected_title: '人工重试的新标题' } } },
  ])
})

test('候选兼容标题对象，未填写标题不能保存，保存冲突时保留输入并停止确认', async ({ page }) => {
  const writes = await openReview(page, {
    publish_policy: 'CONFIRM_BEFORE_PUBLISH', product: { ...product, title_candidates: [] },
    candidates: { title: { all_candidates: [{ title: '备选一' }, { text: '备选二' }] } }, pending_candidates: [],
  })
  await expect(page.getByRole('button', { name: '备选一' })).toBeVisible()
  await expect(page.getByRole('button', { name: '备选二' })).toBeVisible()
  const input = page.getByLabel('修改标题')
  await input.fill('  ')
  await expect(page.getByRole('button', { name: '保存标题' })).toBeDisabled()
  await input.fill('待保存的标题')
  await page.route(`**${reviewPath}`, route => route.fulfill({ status: 409, json: { detail: '资料版本冲突' } }))
  await page.getByRole('button', { name: '保存标题' }).click()
  await expect(page.locator('[data-title-save-status]')).toHaveText('标题保存失败：资料版本冲突')
  page.once('dialog', dialog => dialog.accept())
  await page.getByRole('button', { name: '确认并继续发布' }).click()
  await expect(page.locator('[data-title-save-status]')).toHaveText('确认没有成功：资料版本冲突')
  await expect(input).toHaveValue('待保存的标题')
  expect(writes).toEqual([])
})

test('确认失败可重试，已成功保存的标题不重复提交', async ({ page }) => {
  const writes = await openReview(page)
  await page.getByLabel('修改标题').fill('新标题')
  await page.route(`**${reviewPath}/confirm`, route => route.fulfill({ status: 409, json: { detail: '请先补全属性' } }), { times: 1 })
  page.once('dialog', dialog => dialog.accept())
  const confirm = page.getByRole('button', { name: '确认并准备发布' })
  await confirm.click()
  await expect(page.locator('[data-title-save-status]')).toHaveText('确认没有成功：请先补全属性')
  await expect(page.getByRole('button', { name: '保存标题' })).toBeDisabled()
  await confirm.click()
  await expect(page).toHaveURL(/\/07-assembly\.html\?task_id=review-1$/)
  expect(writes).toEqual([
    { method: 'PATCH', path: reviewPath, body: { expected_revision: 7, changes: { selected_title: '新标题' } } },
    { method: 'POST', path: `${reviewPath}/confirm`, body: { expected_revision: 9, confirmed: true } },
  ])
})

test('停止任务只读，授权错误单独展示并可查看原文，跳转保留任务编号', async ({ page }) => {
  const detail = 'search_category HTTP 401 response=need user authorized'
  const writes = await openReview(page, {
    failures: { operations: '缺少阶梯价', preparation: detail },
    issues: [
      { field: 'preparation', message: detail, severity: 'error' },
      { field: 'title', message: '标题长度不足', severity: 'warning' },
    ],
  }, 'WORKFLOW_STOPPED')
  await expect(page.getByLabel('修改标题')).toBeDisabled()
  await expect(page.getByRole('button', { name: '采用属性候选' })).toBeDisabled()
  await expect(page.getByRole('button', { name: '确认并准备发布' })).toBeDisabled()
  await expect(page.getByText('此任务已停止，图片仅供查看。')).toBeVisible()
  await expect(page.getByText('上次组装未通过 1688 授权校验')).toBeVisible()
  await expect(page.getByText(detail)).toBeHidden()
  const disclosure = page.getByRole('button', { name: '查看错误详情' })
  await disclosure.click()
  await expect(disclosure).toHaveAttribute('aria-expanded', 'true')
  await expect(page.getByText(detail)).toBeVisible()
  await disclosure.press('Enter')
  await expect(page.getByText(detail)).toBeHidden()
  await expect(page.getByText('建议', { exact: true })).toBeVisible()
  await expect(page.getByRole('link', { name: '查看运营配置' })).toHaveAttribute('href', '/06-operations.html?task_id=review-1')
  await expect(page.getByRole('link', { name: '打开图片替换' })).toHaveAttribute('href', '/05-image-review.html?task_id=review-1')
  expect(writes).toEqual([])
})
