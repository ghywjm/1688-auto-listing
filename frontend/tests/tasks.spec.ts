import { expect, test, type Page } from '@playwright/test'

const task = {
  task_id: 'F+2', product_name: '折叠收纳箱', state: 'REVIEW_REQUIRED', source: 'feishu',
  created_at: '2026-12-10T08:00:00Z', session_id: 's-2', automation_halted: false, workflows: {},
}
const review = {
  revision: 3, confirmed_revision: null, product: { title_candidates: ['收纳箱标题'] },
  candidates: { title: { all_candidates: ['收纳箱标题', '备用标题'], valid_count: 1 } },
}
const detail = {
  'GET /api/v2/tasks/F%2B2': { json: task },
  'GET /api/v2/tasks/F%2B2/review': { json: review },
  'GET /api/v2/tasks/F%2B2/image-generations': { json: [] },
  'GET /api/v2/agent/sessions/s-2/capabilities': { json: { capabilities: [] } },
}
type Reply = { status?: number; json: unknown }

async function mockApi(page: Page, routes: Record<string, Reply | (() => Reply)>) {
  const requests: string[] = []
  await page.route('**/api/**', route => {
    const request = route.request()
    const url = new URL(request.url())
    const key = `${request.method()} ${url.pathname}${url.search}`
    requests.push(key)
    const reply = routes[key] ?? { status: 404, json: { detail: `未配置模拟接口 ${key}` } }
    return route.fulfill(typeof reply === 'function' ? reply() : reply)
  })
  return requests
}

test('任务详情可补计量单位并对原生图轮次普通续跑，排队后禁止重复提交', async ({ page }) => {
  const generation = { selected: true, generation_revision: 2, phase: 'active',
    remote: { run_no: 3, status: 'failed', available_actions: ['resume'], reason: { code: 'qc_incomplete' } } }
  await mockApi(page, { ...detail,
    'GET /api/v2/tasks/F%2B2/review': { json: { ...review, pending_candidates: [],
      candidates: { attributes: { unresolved_fields: ['cbuUnit'] } } } },
    'GET /api/v2/tasks/F%2B2/image-generations': { json: [generation] },
    'POST /api/v2/tasks/F%2B2/image-generations/2/resume': { status: 202, json: { ...generation,
      commands: [{ operation: 'resume', status: 'pending' }] } },
  })
  await page.goto('/03-detail.html?task_id=F%2B2')
  await expect(page.getByRole('link', { name: '补填计量单位' })).toHaveAttribute('href', /04-product-review/)
  const request = page.waitForRequest(req => req.url().endsWith('/resume'))
  await page.getByRole('button', { name: '续跑质检' }).click()
  expect((await request).postDataJSON()).toEqual({
    command_id: expect.any(String), expected_run_no: 3, allow_uncertain_replay: false, confirmed_replay: false,
  })
  await expect(page.getByRole('button', { name: '续跑已排队' })).toBeDisabled()
})

test('生图未决时先查看已有图片，计费提示独立成行，取消重发不写入', async ({ page }) => {
  const generation = { selected: true, generation_revision: 1, phase: 'active',
    remote: { run_no: 1, status: 'blocked', available_actions: ['stop', 'resume_with_replay'],
      reason: { code: 'external_request_unresolved' }, progress: { generated_images: 20, total_images: 20 } } }
  const requests = await mockApi(page, { ...detail,
    'GET /api/v2/tasks/F%2B2/image-generations': { json: [generation] },
  })
  await page.goto('/03-detail.html?task_id=F%2B2')
  const lane = page.locator('.lane').filter({ hasText: '待核实' })
  const view = lane.getByRole('link', { name: '查看已有图片' })
  const replay = lane.getByRole('button', { name: '重发并续跑' })
  await expect(view).toHaveAttribute('href', '/05-image-review.html?task_id=F%2B2')
  await expect(replay).toHaveAccessibleDescription(/再次计费/)
  await expect(lane).toContainText('暂时无法提交审核')
  for (const width of [1440, 768, 375]) {
    await page.setViewportSize({ width, height: 900 })
    const [first, second, warning] = await Promise.all([view, replay, lane.getByText(/再次计费/)].map(el => el.boundingBox()))
    expect(first!.height).toEqual(second!.height)
    expect(first!.height).toBeLessThan(50)
    if (width === 1440) {
      expect(first!.y).toEqual(second!.y)
      expect(first!.x).toBeLessThan(second!.x)
    }
    expect(warning!.y).toBeGreaterThan(second!.y + second!.height)
    expect(await lane.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true)
  }
  page.once('dialog', dialog => dialog.dismiss())
  await replay.click()
  await view.click()
  await expect(page).toHaveURL(/05-image-review\.html\?task_id=F%2B2/)
  expect(requests.filter(key => key.startsWith('POST'))).toEqual([])
})

test('跨页筛选任务，仅将已完成的手动发布草稿归入已完成，列表可进入详情', async ({ page }) => {
  await mockApi(page, {
    ...detail,
    'GET /api/v2/tasks?page=1&page_size=100': { json: { total_pages: 2, items: [
      task,
      { ...task, task_id: 'T3', product_name: '运行商品', state: 'WORKFLOWS_RUNNING' },
      { ...task, task_id: 'T4', product_name: '草稿商品', state: 'READY_FOR_PUBLISH', session_id: 'draft' },
    ] } },
    'GET /api/v2/tasks?page=2&page_size=100': { json: { total_pages: 2, items: [
      { ...task, task_id: 'T5', product_name: '上架商品', state: 'PUBLISHED' },
      { ...task, task_id: 'T6', product_name: '待核实商品', state: 'READY_FOR_PUBLISH', session_id: 'offline' },
    ] } },
    'GET /api/v2/agent/sessions/draft': { json: { status: 'COMPLETED', goal: { publish_policy: 'DRAFT_ONLY' } } },
    'GET /api/v2/agent/sessions/offline': { status: 503, json: { detail: '会话读取失败' } },
  })
  await page.goto('/01-tasks.html')
  const table = page.getByRole('grid', { name: '任务列表' })
  await expect(table.getByRole('columnheader')).toHaveCount(7)
  await expect(table.getByRole('columnheader', { name: '操作' })).toHaveCount(1)
  await expect(page.getByRole('button', { name: '待人工' })).toHaveAttribute('aria-pressed', 'true')
  await expect(page.getByText('共 2 条')).toBeVisible()
  await expect(table).toContainText('待核实商品')
  await expect(table).not.toContainText('草稿商品')
  await page.getByRole('button', { name: '运行中' }).click()
  await expect(page.getByText('共 1 条')).toBeVisible()
  await expect(table).toContainText('运行商品')
  await page.getByRole('button', { name: '已完成' }).click()
  await expect(page).toHaveURL('/01-tasks.html?filter=done')
  await expect(table.getByRole('row').filter({ hasText: '草稿商品' })).toContainText('草稿已完成')
  await expect(table.getByRole('row').filter({ hasText: '上架商品' })).toContainText('已发布')
  await page.getByRole('button', { name: '全部' }).click()
  await expect(page.getByText('共 5 条')).toBeVisible()
  await table.getByRole('row').filter({ hasText: task.product_name }).getByRole('link', { name: '去处理' }).press('Enter')
  await expect(page).toHaveURL('/03-detail.html?task_id=F%2B2&filter=all')
  await expect(page.getByRole('heading', { name: task.product_name })).toBeVisible()
  await page.goBack()
  await expect(page.getByRole('button', { name: '全部' })).toHaveAttribute('aria-pressed', 'true')
})

test('汀宝同名任务按实际生图进度分组，刷新时保留店铺和筛选', async ({ page }) => {
  await page.clock.install()
  const hat = { ...task, product_name: '豹纹渔夫帽' }
  let status = 'RUNNING'
  const requests = await mockApi(page, {
    'GET /api/v2/listing-shops': { json: { shops: [{ shop_id: 'tingbao', shop_name: '汀宝', is_active: true }] } },
    'GET /api/v2/tasks?page=1&page_size=100&shop_id=tingbao': () => ({ json: { total_pages: 1, items: [
      { ...hat, task_id: 'hat-1', workflows: { images: { status } } },
      { ...hat, task_id: 'hat-2', workflows: { images: { status: 'WAITING_REVIEW' } } },
    ] } }),
  })
  await page.goto('/01-tasks.html?shop_id=tingbao&filter=manual')
  const table = page.getByRole('grid', { name: '任务列表' })
  const filter = (name: string) => page.getByRole('button', { name, exact: true }).click()
  await expect(table).toContainText('hat-2')
  await expect(table).not.toContainText('hat-1')
  await filter('全部')
  await expect(page.getByText('共 2 条')).toBeVisible()
  await filter('运行中')
  await expect(table.getByRole('row').filter({ hasText: 'hat-1' })).toContainText('生图运行中')
  await expect(table).not.toContainText('hat-2')
  status = 'WAITING_REVIEW'
  await page.clock.fastForward(5100)
  await expect(table).toContainText('暂无运行中的任务')
  await expect(page).toHaveURL('/01-tasks.html?shop_id=tingbao&filter=running')
  await filter('待人工')
  await expect(page.getByText('共 2 条')).toBeVisible()
  await expect(table).not.toContainText('生图运行中')
  expect(requests.every(key => key.startsWith('GET ') && !key.includes('image-generations'))).toBe(true)
})

test('列表直接显示当前生图状态，进入详情再返回后保持一致', async ({ page }) => {
  const done = { ...task, workflows: { images: { status: 'DONE' } } }
  const requests = await mockApi(page, {
    ...detail,
    'GET /api/v2/tasks?page=1&page_size=100': { json: { total_pages: 1, items: [
      done,
      { ...task, task_id: 'T3', product_name: '待审商品', workflows: { images: { status: 'WAITING_REVIEW' } } },
      { ...task, task_id: 'T4', product_name: '无生图商品' },
    ] } },
    'GET /api/v2/tasks/F%2B2': { json: done },
    'GET /api/v2/tasks/F%2B2/image-generations': { json: [{ selected: true, phase: 'active', remote: { status: 'done' } }] },
  })
  await page.goto('/01-tasks.html?filter=all')
  const row = (name: string) => page.getByRole('row').filter({ hasText: name })
  const imageCell = (name: string) => row(name).locator('td, th').nth(4)
  await expect(imageCell(task.product_name)).toHaveText('已完成')
  await expect(imageCell('待审商品')).toHaveText('待人工审核')
  await expect(imageCell('无生图商品')).toHaveText('尚未创建')
  expect(requests.filter(key => key.endsWith('/image-generations'))).toHaveLength(0)
  await row(task.product_name).getByRole('link', { name: '去处理' }).click()
  await expect(page.locator('.lane').filter({ hasText: '去审核图片' }).locator('.tag')).toHaveText('已完成')
  await page.goBack()
  await expect(imageCell(task.product_name)).toHaveText('已完成')
})

test('已完成筛选随详情和图片审核跳转，刷新后从返回任务和主导航均可恢复', async ({ page }) => {
  const done = { ...task, state: 'PUBLISHED' }
  await mockApi(page, {
    ...detail,
    'GET /api/v2/tasks?page=1&page_size=100': { json: { items: [done], total_pages: 1 } },
    'GET /api/v2/tasks/F%2B2': { json: done },
  })
  await page.goto('/01-tasks.html?filter=done&other=discard')
  await page.getByRole('link', { name: '去处理' }).click()
  await page.getByRole('link', { name: '去审核图片' }).click()
  await page.reload()
  await page.getByRole('link', { name: '返回任务' }).click()
  const selected = page.getByRole('button', { name: '已完成' })
  await expect(selected).toHaveAttribute('aria-pressed', 'true')
  await expect(page.getByText('共 1 条')).toBeVisible()
  await page.getByRole('link', { name: '任务详情' }).click()
  await page.getByRole('link', { name: '任务', exact: true }).click()
  await expect(page).toHaveURL('/01-tasks.html?task_id=F%2B2&filter=done')
  await expect(selected).toHaveAttribute('aria-pressed', 'true')
})

test('空任务表保留列标题，键盘切换筛选后显示对应空状态，加载失败单独提示', async ({ page }) => {
  let failed = false
  await mockApi(page, {
    'GET /api/v2/tasks?page=1&page_size=100': () => failed
      ? { status: 503, json: { detail: '任务服务暂不可用' } }
      : { json: { total_pages: 1, items: [] } },
  })
  await page.goto('/01-tasks.html')
  const table = page.getByRole('grid', { name: '任务列表' })
  await expect(table.getByRole('columnheader', { name: '商品' })).toBeVisible()
  await expect(table.getByText('暂无待人工处理的任务')).toBeVisible()
  await expect(page.getByText('共 0 条')).toBeVisible()
  await page.getByRole('button', { name: '运行中' }).press('Space')
  await expect(table.getByText('暂无运行中的任务')).toBeVisible()
  await expect(table.getByRole('link')).toHaveCount(0)
  failed = true
  await page.reload()
  await expect(table.getByText('任务列表读取失败。任务服务暂不可用')).toBeVisible()
  await expect(table.getByText('暂无运行中的任务')).toHaveCount(0)
})

test('缺省详情优先选择飞书任务，保留任务编号并提示同一记录的最新任务', async ({ page }) => {
  const current = { ...task, source_record_id: 'record1' }
  await mockApi(page, {
    ...detail,
    'GET /api/v2/tasks?page=1&page_size=20': { json: { items: [{ ...task, task_id: 'T1', source: 'local' }, current] } },
    'GET /api/v2/tasks/F%2B2': { json: current },
    'GET /api/v2/tasks?page=1&page_size=100': { json: { items: [
      current, { ...current, task_id: 'T3', created_at: '2026-12-11T08:00:00Z' },
      { ...current, task_id: 'T4', source_record_id: 'record2', created_at: '2026-12-12T08:00:00Z' },
    ] } },
    'GET /api/v2/tasks/F%2B2/image-generations': { json: [
      { selected: true, remote: { status: 'running', progress: { generated_images: 3, total_images: 8 } } },
      { selected: false, remote: { status: 'failed' } },
    ] },
  })
  await page.goto('/03-detail.html')
  await expect(page).toHaveURL('/03-detail.html?task_id=F%2B2')
  await expect(page.getByRole('link', { name: '查看最新任务' })).toHaveAttribute('href', '/03-detail.html?task_id=T3')
  await expect(page.getByText('2 条候选中有 1 条通过质检。')).toBeVisible()
  await expect(page.getByText('已生成 3/8 张')).toBeVisible()
  await expect(page.getByRole('link', { name: '查看候选标题' })).toHaveAttribute('href', '/04-product-review.html?task_id=F%2B2')
  await expect(page.getByRole('link', { name: '去审核图片' })).toHaveAttribute('href', '/05-image-review.html?task_id=F%2B2')
  await expect(page.getByRole('navigation').getByRole('link', { name: '组装' })).toHaveAttribute('href', '/07-assembly.html?task_id=F%2B2')
})

test('类目授权按需展开，恢复属性后重新读取能力状态并移除恢复入口', async ({ page }) => {
  let resumed = false
  const resume = 'POST /api/v2/agent/sessions/s-2/capabilities/attributes/resume'
  const requests = await mockApi(page, {
    ...detail,
    'GET /api/v2/agent/sessions/s-2/capabilities': () => ({ json: { capabilities: [{
      name: 'attributes', technical_status: resumed ? 'RUNNING' : 'FAILED', business_status: resumed ? 'PENDING' : 'FAILED',
      available_actions: resumed ? [] : ['resume'], last_error: resumed ? null : 'search_category HTTP 401',
    }] } }),
    'GET /api/v2/shops?active_only=false': { json: { shops: [{
      shop_id: 'S1', shop_name: '收纳用品店', is_active: true,
      access_token_expires_at: '2026-12-21T00:00:00Z', refresh_token_expires_at: '2027-01-15T00:00:00Z',
    }] } },
    [resume]: () => {
      resumed = true
      return { status: 202, json: {} }
    },
  })
  await page.goto('/03-detail.html?task_id=F%2B2')
  await expect(page.getByText('类目未授权')).toBeVisible()
  expect(requests).not.toContain('GET /api/v2/shops?active_only=false')
  await page.getByRole('button', { name: '查看授权' }).click()
  const panel = page.getByRole('region', { name: '店铺授权详情' })
  await expect(panel).toContainText('收纳用品店 · 已启用')
  await expect(panel).toContainText('访问凭证到期时间')
  await page.getByRole('button', { name: '收起授权详情' }).click()
  await expect(panel).toBeHidden()
  await page.getByRole('button', { name: '恢复属性' }).click()
  await expect(page.getByText('正在恢复属性…')).toBeVisible()
  await expect(page.getByRole('button', { name: '恢复属性' })).toHaveCount(0)
  expect(requests.filter(key => key.startsWith('POST '))).toEqual([resume])
})

test('审核、能力和生图服务分别报错时仍可读取任务并进入关联页面', async ({ page }) => {
  await mockApi(page, {
    ...detail,
    'GET /api/v2/tasks/F%2B2/review': { status: 404, json: { detail: '尚未生成资料' } },
    'GET /api/v2/tasks/F%2B2/image-generations': { status: 503, json: { detail: '生图服务不可用' } },
    'GET /api/v2/agent/sessions/s-2/capabilities': { status: 503, json: { detail: '能力服务不可用' } },
  })
  await page.goto('/03-detail.html?task_id=F%2B2')
  await expect(page.getByRole('heading', { name: task.product_name })).toBeVisible()
  await expect(page.getByText('商品资料读取失败：尚未生成资料')).toBeVisible()
  await expect(page.getByText('标题操作状态读取失败：能力服务不可用')).toBeVisible()
  await expect(page.getByText('属性操作状态读取失败：能力服务不可用')).toBeVisible()
  await expect(page.getByText('生图服务不可用', { exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: /恢复标题|恢复属性/ })).toHaveCount(0)
  await expect(page.getByRole('link', { name: '去审核图片' })).toBeVisible()
})
