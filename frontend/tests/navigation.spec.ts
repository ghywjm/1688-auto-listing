import { expect, test } from '@playwright/test'

test('窄屏只在表格内横向滚动，主导航切换和刷新后仍保留任务编号', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  const task = {
    task_id: 'F+2', product_name: '折叠收纳箱', source: 'feishu', state: 'REVIEW_REQUIRED', workflows: {},
  }
  await page.route('**/api/**', route => {
    const path = new URL(route.request().url()).pathname
    if (path === '/api/v2/tasks') return route.fulfill({ json: { items: [task], total_pages: 1 } })
    if (path === '/api/v2/tasks/F%2B2') return route.fulfill({ json: task })
    if (path.endsWith('/image-generations')) return route.fulfill({ json: [] })
    if (path.endsWith('/operations-config')) return route.fulfill({ json: { logistics_profiles: [], pricing_rules: [] } })
    return route.fulfill({ status: 404, json: { detail: '暂无商品资料' } })
  })

  await page.goto('/')
  const nav = page.getByRole('navigation', { name: '主导航' })
  const list = page.getByRole('region', { name: '任务列表' })
  await expect(list.getByText(task.product_name)).toBeVisible()
  await expect(nav.getByRole('link')).toHaveCount(7)
  await expect(nav.getByRole('link', { name: '任务', exact: true })).toHaveAttribute('aria-current', 'page')
  expect(await list.evaluate(el => el.scrollWidth > el.clientWidth)).toBe(true)
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390)
  await list.getByRole('link', { name: '去处理' }).click()
  await expect(page.getByRole('heading', { name: task.product_name })).toBeVisible()
  await nav.getByRole('link', { name: '运营配置' }).click()
  await expect(page).toHaveURL('/06-operations.html?task_id=F%2B2')
  await page.reload()
  await expect(page.getByText('没有物流配置')).toBeVisible()
  await expect(nav.getByRole('link', { name: '运营配置' })).toHaveAttribute('aria-current', 'page')
  await expect(nav.getByRole('link', { name: '任务详情' })).toHaveAttribute('href', '/03-detail.html?task_id=F%2B2')
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390)
})
