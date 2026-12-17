import { expect, test, type Page } from '@playwright/test'

const shopList = {
  intake_enabled: false,
  shops: [
    { shop_id: 'jumiao', shop_name: '巨妙', auto_receive: false, has_source: true, account_bound: true, member_id: 'member-j', is_active: true, has_feishu_app_secret: true },
    { shop_id: 'shop_two', shop_name: '二号店', auto_receive: false, has_source: true, account_bound: true, member_id: 'member-2', is_active: true, has_feishu_app_secret: true },
  ],
}

const task = (shopId: string) => ({
  task_id: `${shopId}-task`, product_name: shopId === 'jumiao' ? '巨妙商品' : '二号店商品',
  state: 'REVIEW_REQUIRED', source: 'feishu', created_at: '2026-12-14T08:00:00Z',
  session_id: null, automation_halted: false, workflows: {},
})

async function chooseShop(page: Page, name: string) {
  await page.getByRole('button', { name: '当前店铺' }).click()
  await page.getByRole('option', { name, exact: true }).click()
}

test('选中最后一家店时列表仍从按钮下方展开，Esc 关闭后可用键盘切店', async ({ page }) => {
  const shops = [['babao', '八宝'], ['binle', '彬乐'], ['jumiao', '巨妙'], ['tingbao', '汀宝'],
    ['wanwu', '顽物'], ['wudao', '物岛'], ['wumai', '物脉']]
    .map(([shop_id, shop_name]) => ({ ...shopList.shops[0], shop_id, shop_name }))
  await page.route('**/api/**', route => route.fulfill({ json: new URL(route.request().url()).pathname === '/api/v2/listing-shops'
    ? { ...shopList, shops } : { items: [], total_pages: 1 } }))
  await page.goto('/01-tasks.html?filter=manual&shop_id=wumai')
  const button = page.getByRole('button', { name: '当前店铺' })
  const menu = page.getByRole('dialog', { name: '当前店铺' })
  for (const width of [1739, 390]) {
    await page.setViewportSize({ width, height: 840 })
    await expect(button).toHaveText('物脉')
    const trigger = await button.boundingBox()
    await button.click()
    await expect(menu.getByRole('option')).toHaveCount(7)
    await expect(menu.getByRole('option', { selected: true })).toHaveText('物脉')
    const list = await menu.boundingBox()
    expect(list!.y).toBeGreaterThanOrEqual(trigger!.y + trigger!.height)
    expect(list!.x + list!.width).toBeLessThanOrEqual(width)
    await page.keyboard.press('Escape')
    await expect(menu).toBeHidden()
    await expect(page).toHaveURL(/shop_id=wumai$/)
  }
  await button.press('Enter')
  await page.keyboard.press('ArrowUp')
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL('/01-tasks.html?filter=manual&shop_id=wudao')
})

test('切店保留筛选并读取目标店铺任务，业务 API 请求都带 shop_id', async ({ page }) => {
  const requests: URL[] = []
  await page.route('**/api/**', route => {
    const url = new URL(route.request().url())
    requests.push(url)
    if (url.pathname === '/api/v2/listing-shops') return route.fulfill({ json: shopList })
    if (url.pathname === '/api/v2/tasks') {
      const id = url.searchParams.get('shop_id') ?? ''
      return route.fulfill({ json: { items: id ? [task(id)] : [], total_pages: 1 } })
    }
    return route.fulfill({ status: 404, json: { detail: '测试未配置此接口' } })
  })

  await page.goto('/01-tasks.html?filter=all')
  await expect(page.getByRole('button', { name: '当前店铺' })).toHaveText('巨妙')
  const table = page.getByRole('grid', { name: '任务列表' })
  await expect(table).toContainText('巨妙商品')

  await chooseShop(page, '二号店')
  await expect(page).toHaveURL(/\/01-tasks\.html\?filter=all&shop_id=shop_two$/)
  await expect(table).toContainText('二号店商品')
  await expect(table).not.toContainText('巨妙商品')

  const businessRequests = requests.filter(url => url.pathname.startsWith('/api/v2/') && url.pathname !== '/api/v2/listing-shops')
  expect(businessRequests.length).toBeGreaterThan(0)
  expect(businessRequests.every(url => url.searchParams.has('shop_id'))).toBe(true)
  expect(businessRequests.some(url => url.pathname === '/api/v2/tasks' && url.searchParams.get('shop_id') === 'jumiao')).toBe(true)
  expect(businessRequests.some(url => url.pathname === '/api/v2/tasks' && url.searchParams.get('shop_id') === 'shop_two')).toBe(true)
})

test('运营配置的读取、编辑、上传和下载都限定在当前店铺', async ({ page }) => {
  const requests: string[] = []
  const path = '/api/v2/operations-config'
  const config = { logistics_profiles: [{ style_code: 'A1', freight_template_name: '模板' }], pricing_rules: [] }
  await page.context().route('**/api/**', route => {
    const request = route.request()
    const url = new URL(request.url())
    if (url.pathname === '/api/v2/listing-shops') return route.fulfill({ json: shopList })
    requests.push(`${request.method()} ${url.pathname}${url.search}`)
    if (url.pathname === `${path}/freight-templates`) return route.fulfill({ json: { templates: [{ id: 10, name: '模板' }] } })
    if (url.pathname === path) return route.fulfill({ json: request.method() === 'PUT' ? request.postDataJSON() : config })
    if (url.pathname === `${path}/upload`) {
      expect(request.postDataBuffer()!.toString()).toContain('name="file"; filename="new.xlsx"')
      return route.fulfill({ json: config })
    }
    if (url.pathname === `${path}/download`) return route.fulfill({
      headers: { 'content-disposition': 'attachment; filename="operations.xlsx"' }, body: 'test',
    })
    return route.fulfill({ status: 404, json: { detail: '测试未配置此接口' } })
  })

  await page.goto('/06-operations.html?shop_id=shop_two')
  await page.getByLabel('款式编码').fill('A2')
  await page.getByRole('button', { name: '保存' }).click()
  await expect(page.getByRole('status')).toHaveText('运营配置已保存')
  await page.locator('input[type=file]').setInputFiles({ name: 'new.XLSX', mimeType: 'application/octet-stream', buffer: Buffer.from('test') })
  await expect(page.getByRole('status')).toHaveText('运营配置已上传')
  const download = page.waitForEvent('download')
  await page.getByRole('link', { name: '下载当前配置' }).click()
  expect((await download).suggestedFilename()).toBe('operations.xlsx')
  expect(requests.slice(0, 2).sort()).toEqual([
    `GET ${path}/freight-templates?shop_id=shop_two`, `GET ${path}?shop_id=shop_two`,
  ])
  expect(requests.slice(2)).toEqual([
    `PUT ${path}?shop_id=shop_two`,
    `POST ${path}/upload?shop_id=shop_two`, `GET ${path}/download?shop_id=shop_two`,
  ])
})

test('切店前会确认未保存的运营配置，取消后保留编辑内容', async ({ page }) => {
  await page.route('**/api/**', route => {
    const url = new URL(route.request().url())
    if (url.pathname === '/api/v2/listing-shops') return route.fulfill({ json: shopList })
    if (url.pathname === '/api/v2/operations-config') return route.fulfill({ json: {
      logistics_profiles: [{ style_code: '款式一', freight_template_name: '模板一' }], pricing_rules: [],
    } })
    if (url.pathname === '/api/v2/tasks') {
      const id = url.searchParams.get('shop_id') ?? ''
      return route.fulfill({ json: { items: [task(id)], total_pages: 1 } })
    }
    return route.fulfill({ status: 404, json: { detail: '测试未配置此接口' } })
  })

  await page.goto('/06-operations.html?shop_id=jumiao')
  const code = page.getByLabel('款式编码').first()
  await expect(code).toHaveValue('款式一')
  await code.fill('未保存款式')
  const decisions: string[] = []
  page.on('dialog', async dialog => {
    decisions.push(dialog.type())
    await dialog.dismiss()
  })
  await chooseShop(page, '二号店')
  await expect.poll(() => decisions).toEqual(['confirm'])
  await expect(page).toHaveURL(/shop_id=jumiao$/)
  await expect(code).toHaveValue('未保存款式')
})

test('运营页切店后复制只加入缺少的款式和整组报价，重选本店模板后才写入', async ({ page }) => {
  const writes: unknown[] = []
  const source = {
    minimum_order: 1,
    logistics_profiles: ['贝雷帽', '捏捏乐'].map(style_code => ({ style_code, freight_template_id: 11, freight_template_name: '同名模板' })),
    pricing_rules: [
      { sku_code: 'BLM-001', begin_amount: 100, unit_price: 1 },
      { sku_code: 'NNL-002', begin_amount: 1, unit_price: 3 },
      { sku_code: 'NNL-002', begin_amount: 10, unit_price: 2 },
      { style_code: '旧款式', begin_amount: 1, unit_price: 5 },
    ],
  }
  const current = {
    minimum_order: 2,
    logistics_profiles: [{ style_code: '贝雷帽', freight_template_id: 22, freight_template_name: '同名模板' }],
    pricing_rules: [{ sku_code: 'BLM-001', begin_amount: 1, unit_price: 5 }],
  }
  await page.route('**/api/**', route => {
    const req = route.request()
    const url = new URL(req.url())
    if (url.pathname === '/api/v2/listing-shops') return route.fulfill({ json: shopList })
    const shop = url.searchParams.get('shop_id')
    if (url.pathname.endsWith('/freight-templates')) return route.fulfill({ json: { templates: [
      { id: shop === 'jumiao' ? 11 : 22, name: '同名模板' },
    ] } })
    if (req.method() === 'PUT') {
      writes.push([shop, req.postDataJSON()])
      return route.fulfill({ json: req.postDataJSON() })
    }
    return route.fulfill({ json: shop === 'jumiao' ? source : current })
  })
  await page.goto('/06-operations.html?shop_id=jumiao&task_id=old')
  const freight = page.getByLabel('运费模板名称')
  await expect(freight.first()).toHaveValue('11')
  await expect(page.getByText('旧款式 · 旧款式')).toBeVisible()
  await chooseShop(page, '二号店')
  await expect(page).toHaveURL('/06-operations.html?shop_id=shop_two')
  await expect(freight.first()).toHaveValue('22')
  await page.getByLabel('单价').fill('8')
  await page.getByText('从其他店铺复制').click()
  await expect(page.getByRole('dialog')).toContainText('新增 1 个物流款式，2 条阶梯报价')
  await page.getByText('加入草稿', { exact: true }).click()
  await expect(page.getByLabel('本店默认起订量')).toHaveValue('2')
  await expect(freight).toHaveCount(2)
  await expect(freight.last()).toHaveValue('')
  await expect(freight.last().locator('option[value="11"]')).toHaveCount(0)
  await page.getByRole('button', { name: '保存' }).click()
  expect(writes).toEqual([])
  await freight.last().selectOption('22')
  await page.getByRole('button', { name: '保存' }).click()
  await expect(page.getByText('运营配置已保存')).toBeVisible()
  expect(writes).toEqual([['shop_two', {
    minimum_order: 2,
    logistics_profiles: [...current.logistics_profiles, { ...current.logistics_profiles[0], style_code: '捏捏乐' }],
    pricing_rules: [{ ...current.pricing_rules[0], unit_price: 8 }, ...source.pricing_rules.slice(1, 3)],
  }]])
})

test('授权详情只请求当前店铺的单条记录，不拉取跨店铺凭证列表', async ({ page }) => {
  const requests: URL[] = []
  await page.route('**/api/**', route => {
    const url = new URL(route.request().url())
    requests.push(url)
    if (url.pathname === '/api/v2/listing-shops') return route.fulfill({ json: shopList })
    if (url.pathname === '/api/v2/tasks/auth-task') return route.fulfill({ json: {
      ...task('jumiao'), task_id: 'auth-task', session_id: 'auth-session',
    } })
    if (url.pathname === '/api/v2/tasks/auth-task/review') return route.fulfill({ json: {
      revision: 1, confirmed_revision: null, product: { title_candidates: [] }, candidates: {},
    } })
    if (url.pathname === '/api/v2/tasks/auth-task/image-generations') return route.fulfill({ json: [] })
    if (url.pathname === '/api/v2/agent/sessions/auth-session/capabilities') return route.fulfill({ json: { capabilities: [
      { name: 'attributes', technical_status: 'FAILED', business_status: 'FAILED', last_error: 'search_category HTTP 401', available_actions: [], remaining_attempts: 0 },
    ] } })
    if (url.pathname === '/api/v2/shops/jumiao') return route.fulfill({ json: {
      shop_id: 'jumiao', shop_name: '巨妙授权', is_active: true,
      access_token_expires_at: '2026-12-21T00:00:00Z', refresh_token_expires_at: '2027-01-15T00:00:00Z',
    } })
    return route.fulfill({ status: 404, json: { detail: '测试未配置此接口' } })
  })

  await page.goto('/03-detail.html?task_id=auth-task&shop_id=jumiao')
  await page.getByRole('button', { name: '查看授权' }).click()
  await expect(page.getByRole('region', { name: '店铺授权详情' })).toContainText('巨妙授权')
  expect(requests.some(url => url.pathname === '/api/v2/shops')).toBe(false)
  const authorizationRequest = requests.find(url => url.pathname === '/api/v2/shops/jumiao')
  expect(authorizationRequest).toBeDefined()
  expect(authorizationRequest?.searchParams.has('shop_id')).toBe(false)
})

test('编辑巨妙只提交修改项，新增店铺可直接选用且默认不接收', async ({ page }) => {
  const writes: unknown[] = []
  const existing = { ...shopList.shops[0], uses_shared_app: true, feishu_app_id: 'shared', feishu_table_id: 'tbl1', feishu_ready_field: '复选框' }
  const added = { ...shopList.shops[1], shop_id: 'third', shop_name: '三号店', account_bound: false, member_id: '',
    uses_shared_app: true, feishu_app_id: 'shared', feishu_table_id: 'tbl3', feishu_ready_field: '复选框' }
  await page.route('**/api/**', route => {
    const request = route.request()
    const url = new URL(request.url())
    if (request.method() !== 'GET') writes.push([request.method(), url.pathname, request.postDataJSON()])
    if (url.pathname === '/api/v2/listing-shops') return route.fulfill({ json: request.method() === 'POST' ? added : { ...shopList, intake_enabled: true } })
    if (url.pathname === '/api/v2/listing-shops/jumiao') {
      if (request.method() === 'PATCH') Object.assign(existing, request.postDataJSON())
      return route.fulfill({ json: existing })
    }
    if (url.pathname === '/api/v2/listing-shops/third') return route.fulfill({ json: added })
    if (url.pathname === '/api/v2/tasks') return route.fulfill({ json: { items: [], total_pages: 1 } })
    return route.abort()
  })
  await page.goto('/01-tasks.html?shop_id=jumiao')
  const manage = page.getByRole('button', { name: '店铺管理' })
  await manage.click()
  const dialog = page.getByRole('dialog', { name: '店铺管理' })
  await expect(dialog.getByLabel('飞书数据表 ID')).toHaveValue('tbl1')
  await expect(dialog.getByLabel('飞书应用密钥')).toHaveValue('')
  await expect(dialog.getByLabel('飞书多维表格 Base Token')).toHaveValue('')
  await dialog.getByLabel('店铺名称').fill('巨妙一店')
  await dialog.getByLabel('自动接收商品').check()
  expect(writes).toEqual([])
  await dialog.getByRole('button', { name: '保存店铺设置' }).click()
  await expect(dialog.getByRole('status')).toContainText('店铺设置已保存')
  await dialog.getByRole('button', { name: '添加店铺' }).click()
  await dialog.getByLabel('店铺编号').fill('third')
  await dialog.getByLabel('店铺名称').fill('三号店')
  await dialog.getByLabel('飞书多维表格 Base Token').fill('base3')
  await dialog.getByLabel('飞书数据表 ID').fill('tbl3')
  await dialog.getByRole('button', { name: '确认添加' }).click()
  await expect(dialog.getByRole('status')).toContainText('已添加三号店')
  await expect(dialog.getByLabel('飞书多维表格 Base Token')).toHaveValue('')
  await dialog.getByRole('button', { name: '关闭' }).click()
  await chooseShop(page, '三号店')
  await expect(page).toHaveURL(/shop_id=third$/)
  await manage.click()
  await expect(dialog.getByLabel('飞书数据表 ID')).toHaveValue('tbl3')
  await expect(dialog.getByLabel('自动接收商品')).toBeDisabled()
  await expect(dialog.getByLabel('自动接收商品')).not.toBeChecked()
  expect(writes).toEqual([
    ['PATCH', '/api/v2/listing-shops/jumiao', { shop_name: '巨妙一店', auto_receive: true }],
    ['POST', '/api/v2/listing-shops', { shop_id: 'third', shop_name: '三号店', feishu_base_token: 'base3', feishu_table_id: 'tbl3' }],
  ])
})

test('重新打开管理读取最新授权，切换飞书应用时成对提交新凭证并能恢复共享', async ({ page }) => {
  const writes: unknown[] = []
  const current = {
    ...shopList.shops[1], account_bound: false, member_id: '', uses_shared_app: true,
    feishu_app_id: 'shared', feishu_table_id: 'tbl2', feishu_ready_field: '已接收',
  }
  await page.route('**/api/**', route => {
    const request = route.request()
    const path = new URL(request.url()).pathname
    if (path === '/api/v2/listing-shops') return route.fulfill({ json: { intake_enabled: true, shops: [current] } })
    if (path === '/api/v2/listing-shops/shop_two') {
      if (request.method() === 'PATCH') {
        const body = request.postDataJSON()
        writes.push(body)
        if ('feishu_app_id' in body) {
          current.feishu_app_id = body.feishu_app_id || 'shared'
          current.uses_shared_app = !body.feishu_app_id
        }
      }
      return route.fulfill({ json: current })
    }
    if (path === '/api/v2/tasks') return route.fulfill({ json: { items: [], total_pages: 1 } })
    return route.abort()
  })
  await page.goto('/01-tasks.html?shop_id=shop_two')
  const manage = page.getByRole('button', { name: '店铺管理' })
  const dialog = page.getByRole('dialog', { name: '店铺管理' })
  const receive = dialog.getByLabel('自动接收商品')
  const id = dialog.getByLabel('飞书应用 ID')
  const secret = dialog.getByLabel('飞书应用密钥')
  const save = dialog.getByRole('button', { name: '保存店铺设置' })
  await manage.click()
  await expect(dialog).toContainText('1688 未关联')
  await expect(receive).toBeDisabled()
  await dialog.getByRole('button', { name: '关闭' }).click()
  current.account_bound = true
  current.member_id = 'member-new'
  await manage.click()
  await expect(dialog).toContainText('1688 已关联 member-new')
  await expect(receive).toBeEnabled()
  await expect(dialog.getByLabel('已接收复选框列名')).toHaveValue('已接收')
  await expect(dialog).toContainText('新增商品时请勿勾选该列，后台创建任务后会自动勾选。')
  await expect(dialog).toContainText('当前共用本机飞书应用')
  await secret.fill('my-secret')
  await save.click()
  await expect(dialog).toContainText('当前使用本店独立配置')
  await expect(secret).toHaveValue('')
  await id.fill('other-app')
  await expect(save).toBeDisabled()
  await expect(dialog.getByRole('alert')).toContainText('请同时填写该飞书应用的新密钥')
  await secret.fill('other-secret')
  await save.click()
  await expect(secret).toHaveValue('')
  await secret.fill('rotated-secret')
  await save.click()
  await expect(secret).toHaveValue('')
  await id.fill('')
  await save.click()
  await expect(dialog).toContainText('当前共用本机飞书应用')
  await expect(id).toHaveValue('shared')
  expect(writes).toEqual([
    { feishu_app_id: 'shared', feishu_app_secret: 'my-secret' },
    { feishu_app_id: 'other-app', feishu_app_secret: 'other-secret' },
    { feishu_app_secret: 'rotated-secret' },
    { feishu_app_id: '' },
  ])
})

test('审阅确认等待期间切店，原店响应不会把工作台带回原任务', async ({ page }) => {
  let release!: () => void
  const wait = new Promise<void>(resolve => { release = resolve })
  const confirm = '/api/v2/tasks/jumiao-task/review/confirm?shop_id=jumiao'
  await page.route('**/api/**', async route => {
    const url = new URL(route.request().url())
    if (url.pathname === '/api/v2/listing-shops') return route.fulfill({ json: shopList })
    if (url.pathname === '/api/v2/tasks') return route.fulfill({ json: { items: [task('shop_two')], total_pages: 1 } })
    if (url.pathname === '/api/v2/tasks/jumiao-task') return route.fulfill({ json: task('jumiao') })
    if (url.pathname === '/api/v2/tasks/jumiao-task/review') return route.fulfill({ json: {
      task_id: 'jumiao-task', revision: 1, publish_policy: 'DRAFT_ONLY', pending_candidates: [],
      product: { selected_title: '巨妙商品', title_candidates: [], attributes: {} }, candidates: {}, issues: [], failures: {},
    } })
    if (url.pathname + url.search === confirm) {
      await wait
      return route.fulfill({ json: {} })
    }
    return route.abort()
  })
  await page.goto('/04-product-review.html?task_id=jumiao-task&filter=all&shop_id=jumiao')
  const start = page.waitForRequest(request => request.url().endsWith(confirm))
  await page.getByRole('button', { name: '确认并准备发布' }).click()
  await start
  await chooseShop(page, '二号店')
  const table = page.getByRole('grid', { name: '任务列表' })
  await expect(table).toContainText('二号店商品')
  const finish = page.waitForResponse(response => response.url().endsWith(confirm))
  release()
  await (await finish).finished()
  await page.evaluate(() => new Promise<void>(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))))
  await expect(page).toHaveURL('/01-tasks.html?filter=all&shop_id=shop_two')
  await expect(table).toContainText('二号店商品')
})

test('目录故障和无效店铺都不会读取其他店铺数据，手动选择后恢复', async ({ page }) => {
  let failed = true
  const requests: string[] = []
  await page.route('**/api/**', route => {
    const url = new URL(route.request().url())
    if (url.pathname === '/api/v2/listing-shops') return route.fulfill(failed
      ? { status: 503, json: { detail: '店铺目录暂不可用' } } : { json: shopList })
    requests.push(url.searchParams.get('shop_id') ?? '')
    return route.fulfill({ json: { items: [], total_pages: 1 } })
  })
  await page.goto('/03-detail.html?shop_id=missing&task_id=old')
  await expect(page.getByRole('alert')).toContainText('店铺目录暂不可用')
  failed = false
  await page.getByRole('button', { name: '重新读取' }).click()
  await expect(page.getByRole('heading', { name: '请选择有效店铺' })).toBeVisible()
  expect(requests).toEqual([])
  await chooseShop(page, '二号店')
  await expect(page).toHaveURL('/01-tasks.html?shop_id=shop_two')
  await expect(page.getByText('暂无待人工处理的任务')).toBeVisible()
  expect(requests).toEqual(['shop_two'])
  await page.goto('/01-tasks.html')
  await expect(page.getByRole('button', { name: '当前店铺' })).toHaveText('二号店')
})

test('停用店铺只保留管理和切换入口，恢复启用后读取本店数据，停用前保护工作台草稿', async ({ page }) => {
  const current = { ...shopList.shops[1], is_active: false, feishu_table_id: 'tbl2', feishu_ready_field: '复选框' }
  const requests: string[] = []
  await page.route('**/api/**', route => {
    const request = route.request()
    const url = new URL(request.url())
    if (url.pathname === '/api/v2/listing-shops') return route.fulfill({ json: { ...shopList, shops: [shopList.shops[0], current] } })
    if (url.pathname === '/api/v2/listing-shops/shop_two') {
      if (request.method() === 'PATCH') Object.assign(current, request.postDataJSON())
      return route.fulfill({ json: current })
    }
    requests.push(`${url.pathname}${url.search}`)
    if (url.pathname.endsWith('/freight-templates')) return route.fulfill({ json: { templates: [{ id: 22, name: '模板二' }] } })
    return route.fulfill({ json: { logistics_profiles: [{ style_code: '款式二', freight_template_name: '模板二' }], pricing_rules: [] } })
  })
  await page.goto('/06-operations.html?shop_id=shop_two')
  const inactive = page.getByRole('heading', { name: '二号店已停用' })
  await expect(inactive).toBeVisible()
  await expect(page.getByRole('button', { name: '当前店铺' })).toHaveText('二号店（已停用）')
  expect(requests).toEqual([])
  const manage = page.getByRole('button', { name: '店铺管理' })
  const active = page.getByLabel('启用店铺')
  const save = page.getByRole('button', { name: '保存店铺设置' })
  await manage.click()
  await active.check()
  await save.click()
  const code = page.getByLabel('款式编码')
  await expect(code).toHaveValue('款式二')
  expect(requests.sort()).toEqual(['/api/v2/operations-config/freight-templates?shop_id=shop_two', '/api/v2/operations-config?shop_id=shop_two'])
  await code.fill('未保存款式')
  await manage.click()
  await active.uncheck()
  const dialogs: string[] = []
  page.on('dialog', async dialog => {
    dialogs.push(dialog.message())
    if (dialogs.length === 1) await dialog.dismiss()
    else await dialog.accept()
  })
  await save.click()
  await expect.poll(() => dialogs).toEqual(['停用店铺会丢弃工作台未保存的修改，确定继续吗？'])
  await expect(code).toHaveValue('未保存款式')
  expect(current.is_active).toBe(true)
  await save.click()
  await expect(inactive).toBeVisible()
  expect(current.is_active).toBe(false)
})
