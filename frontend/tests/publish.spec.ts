import { expect, test } from '@playwright/test'

test.beforeEach(async ({ page }) => {
  await page.route('**/api/v2/listing-shops', route => route.fulfill({ status: 404 }))
})

const path = '/api/v2/tasks/job-1'
const task = { task_id: 'job-1', product_name: '测试收纳盒', state: 'READY_FOR_PUBLISH' }
const review = {
  revision: 3, prepared_revision: 3, assembled_revision: 3, confirmed_revision: 3,
  publish_policy: 'DRAFT_ONLY', issues: [], failures: {},
}

test('组装页明确提交一次，结果页跟进新运行，收到发布成功才显示商品链接', async ({ page }) => {
  const requests: unknown[] = []
  let release!: () => void
  const hold = new Promise<void>(resolve => { release = resolve })
  let published = false
  let reads = 0
  const url = 'https://detail.1688.com/offer/123.html'
  await page.clock.install()
  await page.route('**/api/v2/{tasks,agent}/**', async route => {
    const request = route.request()
    const pathname = new URL(request.url()).pathname
    if (pathname === path) {
      reads++
      return route.fulfill({ json: published
        ? { ...task, state: 'PUBLISHED', published_item_id: '123', product_url: url }
        : { ...task, run_id: 'previous' } })
    }
    if (pathname === `${path}/review`) return route.fulfill({ json: review })
    if (pathname === `${path}/review/publish` && request.method() === 'POST') {
      requests.push(request.postDataJSON())
      await hold
      return route.fulfill({ status: 202, json: { run_id: 'new' } })
    }
    if (pathname === '/api/v2/agent/runs/previous') return route.fulfill({ json: { status: 'COMPLETED' } })
    if (pathname === '/api/v2/agent/runs/new') return route.fulfill({ json: { status: 'RUNNING' } })
    return route.abort()
  })
  await page.goto('/07-assembly.html?task_id=job-1')
  await expect(page.getByText('校验完成', { exact: true })).toBeVisible()
  await expect(page.locator('[aria-current=step]')).toHaveText('组装')
  const button = page.locator('[data-publish]')
  await button.click()
  await expect(button).toBeDisabled()
  await button.evaluate((element: HTMLButtonElement) => element.click())
  release()
  await expect(page.locator('[data-publish-feedback]')).toContainText('正在处理中')
  await expect(page.getByText('发布请求已提交，正在处理中。', { exact: true })).toHaveCount(1)
  await expect(page.locator('main')).not.toContainText('点击“发布到 1688”')
  await expect(button).toBeHidden()
  await page.getByRole('navigation').getByRole('link', { name: '发布结果' }).click()
  await expect(page).toHaveURL(/08-publish-result.html\?task_id=job-1$/)
  await expect(page.locator('[aria-current=step]')).toHaveText('发布结果')
  await expect(page.locator('[data-result] dt')).toHaveText(['发布设置', '任务状态', '商品编号', '商品链接'])
  await expect(page.locator('[data-result]')).toContainText('发布处理中')
  await expect(button).toBeHidden()
  await expect(page.locator('main')).not.toContainText('已准备完成')
  published = true
  await page.clock.fastForward(5100)
  await expect(page.locator('[data-result] a')).toHaveAttribute('href', url)
  await expect(page.locator('[data-policy]')).toHaveText('已发布')
  await expect(page.locator('[data-publish-feedback]')).toBeEmpty()
  const stoppedAt = reads
  await page.clock.fastForward(10500)
  expect(reads).toBe(stoppedAt)
  expect(requests).toEqual([{ expected_revision: 3, confirmed: true }])
})

test('只确认草稿时两页均不显示已提交发布，外部等待恢复后才可手动上架', async ({ page }) => {
  let status = 'RUNNING'
  await page.clock.install()
  await page.route('**/api/v2/{tasks,agent}/**', route => {
    const pathname = new URL(route.request().url()).pathname
    if (pathname === path) return route.fulfill({ json: { ...task, run_id: 'draft' } })
    if (pathname === `${path}/review`) return route.fulfill({ json: review })
    if (pathname === '/api/v2/agent/runs/draft') return route.fulfill({ json: {
      status, input_data: status === 'RUNNING' ? { confirm_revision: 1 } : { resume_external: true },
    } })
    return route.abort()
  })
  await page.goto('/07-assembly.html?task_id=job-1')
  await expect(page.locator('.lead')).toContainText('草稿')
  await expect(page.locator('main')).not.toContainText('发布请求已提交')
  await expect(page.locator('main')).not.toContainText('点击“发布到 1688”')
  await expect(page.locator('[data-publish]')).toBeHidden()
  status = 'WAITING_EXTERNAL'
  await page.getByRole('navigation').getByRole('link', { name: '发布结果' }).click()
  await page.clock.fastForward(5100)
  await expect(page.locator('.lead')).toContainText('外部服务')
  await expect(page.locator('main')).not.toContainText('继续发布')
  await expect(page.locator('[data-publish]')).toBeHidden()
  status = 'COMPLETED'
  await page.clock.fastForward(5100)
  await expect(page.locator('[data-publish]')).toBeEnabled()
})

test('过期资料和结果未知都不提示点击发布', async ({ page }) => {
  let state = task.state
  await page.route('**/api/v2/tasks/**', route => route.fulfill({ json: route.request().url().endsWith('/review')
    ? { ...review, revision: 4 } : { ...task, state } }))
  await page.goto('/07-assembly.html?task_id=job-1')
  await expect(page.getByText('待组装', { exact: true })).toBeVisible()
  await expect(page.getByText('待校验', { exact: true })).toBeVisible()
  await expect(page.locator('main')).not.toContainText('点击“发布到 1688”')
  await expect(page.locator('[data-publish]')).toBeHidden()
  state = 'PUBLISH_UNKNOWN'
  await page.reload()
  await expect(page.locator('.lead')).toContainText('请先到 1688 商家后台核对商品')
  await expect(page.locator('main')).not.toContainText('点击“发布到 1688”')
  await expect(page.locator('[data-publish]')).toBeHidden()
})

test('资料有阻塞项时去重显示处理提示并隐藏发布按钮', async ({ page }) => {
  const issue = { field: 'title', severity: 'error', message: '请补充标题' }
  await page.route('**/api/v2/tasks/**', route => route.fulfill({ json: route.request().url().endsWith('/review')
    ? { ...review, issues: [issue, issue], failures: { preparation: '请补充图片' } } : task }))
  await page.goto('/07-assembly.html?task_id=job-1')
  await expect(page.getByText('请补充标题', { exact: true })).toHaveCount(1)
  await expect(page.getByText('发布准备，请补充图片', { exact: true })).toBeVisible()
  await expect(page.locator('[data-publish]')).toBeHidden()
})

test('结果未知且审核资料缺失时仍提示先核对商家后台', async ({ page }) => {
  await page.route('**/api/v2/tasks/**', route => route.request().url().endsWith('/review')
    ? route.fulfill({ status: 404, json: { detail: '审核资料不存在' } })
    : route.fulfill({ json: { ...task, state: 'PUBLISH_UNKNOWN' } }))
  await page.goto('/08-publish-result.html?task_id=job-1')
  await expect(page.locator('.lead')).toContainText('请先到 1688 商家后台核对商品')
  await expect(page.locator('[data-policy]')).toHaveText('发布结果不确定')
  await expect(page.locator('[data-publish]')).toBeHidden()
  await page.getByRole('link', { name: '返回组装' }).click()
  await expect(page.locator('.lead')).toHaveText('没有读到组装进度：审核资料不存在')
})

test('发布冲突提示版本过期，重新读取后不允许发布旧版', async ({ page }) => {
  let revision = review.revision
  await page.route('**/api/v2/tasks/**', route => {
    if (route.request().method() === 'POST') {
      revision++
      return route.fulfill({ status: 409, json: { detail: '商品资料版本已更新' } })
    }
    return route.fulfill({ json: route.request().url().endsWith('/review') ? { ...review, revision } : task })
  })
  await page.goto('/08-publish-result.html?task_id=job-1')
  await expect(page.locator('.lead')).toContainText('组装和校验已完成')
  await expect(page.getByText('准备后手动发布', { exact: true })).toHaveCount(1)
  await page.getByRole('button', { name: '发布到 1688' }).click()
  await expect(page.locator('[data-publish-feedback]')).toHaveText('发布提交失败，商品资料版本已更新')
  await expect(page.locator('[data-publish]')).toBeHidden()
  await expect(page.locator('.lead')).not.toContainText('组装和校验已完成')
})
