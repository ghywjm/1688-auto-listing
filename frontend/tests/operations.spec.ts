import { expect, test } from '@playwright/test'

test.beforeEach(async ({ page }) => {
  await page.route('**/api/v2/listing-shops', route => route.fulfill({ status: 404 }))
  await page.route('**/api/v2/operations-config/freight-templates', route => route.fulfill({ json: {
    templates: [{ id: 10, name: '模板一' }, { id: 20, name: '新模板' }, { id: 30, name: '未保存模板' }, { id: 38, name: '3.8运费模板' }],
  } }))
})

const config = {
  minimum_order: 1,
  logistics_profiles: [{ style_code: '款式一', freight_template_name: '模板一' }],
  pricing_rules: [{ sku_code: 'SKU-002', begin_amount: 3, unit_price: 2.5 }],
}

test('默认一件起订，试算不保存，切换两件后只选模板就能保存和读回', async ({ page }) => {
  let saved = { minimum_order: 1, logistics_profiles: [] as unknown[], pricing_rules: [] }
  let writes = 0
  await page.route('**/api/v2/operations-config', route => {
    if (route.request().method() === 'PUT') {
      writes++
      saved = route.request().postDataJSON()
    }
    return route.fulfill({ json: saved })
  })
  await page.route('**/api/v2/operations-config/pricing-preview', route => {
    const { cost, minimum_order } = route.request().postDataJSON()
    expect(cost).toBe(minimum_order === 1 ? '2.10' : '2.30')
    const values = minimum_order === 1 ? [[1, '2.90'], [500, '2.47'], [2000, '2.40']]
      : [[2, '3.07'], [500, '2.71'], [5000, '2.63']]
    return route.fulfill({ json: values.map(([begin_amount, unit_price]) => ({ begin_amount, unit_price })) })
  })
  await page.goto('/06-operations.html')
  const plan = page.getByLabel('本店默认起订量')
  const cost = page.getByLabel('试算成本')
  const panel = page.getByRole('region', { name: '自动三档价' })
  await expect(plan).toHaveValue('1')
  await expect(panel.getByLabel('1 件起利润率', { exact: true })).toHaveValue('25')
  await cost.fill('2.10')
  await cost.press('Enter')
  for (const price of ['2.90', '2.47', '2.40']) await expect(panel).toContainText(`¥${price}`)
  await plan.selectOption('2')
  await expect(panel).not.toContainText('¥')
  await expect(panel.getByLabel('2 件起利润率', { exact: true })).toHaveValue('22.5')
  await expect(panel).toContainText('5000 件起')
  await cost.fill('2.30')
  await page.getByRole('button', { name: '试算' }).click()
  for (const price of ['3.07', '2.71', '2.63']) await expect(panel).toContainText(`¥${price}`)
  expect(writes).toBe(0)
  const shipping = page.getByRole('region', { name: '物流配置' })
  await shipping.getByRole('button', { name: '新增' }).click()
  await shipping.getByLabel('款式编码').fill('新品')
  await shipping.getByLabel('运费模板名称').selectOption('10')
  await page.getByRole('button', { name: '保存' }).click()
  await expect(page.getByText('运营配置已保存')).toBeVisible()
  expect(saved).toEqual({ minimum_order: 2, pricing_rules: [], logistics_profiles: [
    { style_code: '新品', freight_template_id: 10, freight_template_name: '模板一' },
  ] })
  await page.reload()
  await expect(plan).toHaveValue('2')
  await expect(cost).toHaveValue('')
})

test('空表保持表头，键盘新增后可逐格编辑、校验缺项并保存', async ({ page }) => {
  let saved: unknown
  await page.route('**/api/v2/operations-config', route => {
    if (route.request().method() === 'PUT') saved = route.request().postDataJSON()
    return route.fulfill({ json: saved ?? { logistics_profiles: [], pricing_rules: [] } })
  })
  await page.goto('/06-operations.html')
  const shipping = page.getByRole('grid', { name: '物流配置' })
  const pricing = page.getByRole('grid', { name: '数量报价' })
  await expect(shipping.getByRole('columnheader')).toHaveCount(3)
  await expect(pricing.getByRole('columnheader')).toHaveCount(4)
  await expect(shipping.getByText('没有物流配置')).toBeVisible()
  await expect(pricing.getByText('没有数量报价')).toBeVisible()
  await page.getByRole('region', { name: '物流配置' }).getByRole('button', { name: '新增' }).press('Enter')
  const code = shipping.getByRole('textbox', { name: '款式编码' })
  await expect(code).toBeFocused()
  await page.keyboard.type('A1')
  await page.keyboard.press('ArrowLeft')
  await page.keyboard.type('B')
  await expect(code).toHaveValue('AB1')
  await page.keyboard.press('Tab')
  const template = shipping.getByRole('combobox', { name: '运费模板名称' })
  await expect(template).toBeFocused()
  await page.keyboard.type('3')
  await expect(template).toHaveValue('38')
  await page.keyboard.press('Tab')
  await expect(shipping.getByRole('button', { name: '删除' })).toBeFocused()
  await page.keyboard.press('Shift+Tab')
  await expect(template).toBeFocused()
  await page.getByRole('region', { name: '数量报价' }).getByRole('button', { name: '新增' }).press('Enter')
  await expect(pricing.getByRole('textbox', { name: '商品编码' })).toBeFocused()
  await page.keyboard.type('AB1')
  await page.keyboard.press('Tab')
  await expect(pricing.getByRole('spinbutton', { name: '起订量' })).toBeFocused()
  await page.keyboard.type('1')
  await page.keyboard.press('ArrowUp')
  await page.getByRole('button', { name: '保存' }).press('Enter')
  await expect(pricing.getByRole('spinbutton', { name: '单价' })).toBeFocused()
  expect(saved).toBeUndefined()
  await page.keyboard.type('3.5')
  const amount = pricing.getByRole('spinbutton', { name: '起订量' })
  await amount.fill('0')
  await page.getByRole('button', { name: '保存' }).click()
  await expect(amount).toBeFocused()
  expect(saved).toBeUndefined()
  await amount.fill('2')
  await page.keyboard.press('Enter')
  await expect(page.getByText('运营配置已保存')).toBeVisible()
  expect(saved).toEqual({
    logistics_profiles: [{ style_code: 'AB1', freight_template_name: '3.8运费模板', freight_template_id: 38 }],
    pricing_rules: [{ sku_code: 'AB1', begin_amount: 2, unit_price: 3.5 }],
  })
})

test('单价须为正数且最多四位小数，修正前不会提交', async ({ page }) => {
  const prices: number[] = []
  await page.route('**/api/v2/operations-config', route => {
    if (route.request().method() === 'PUT') prices.push(route.request().postDataJSON().pricing_rules[0].unit_price)
    return route.fulfill({ json: config })
  })
  await page.goto('/06-operations.html')
  const price = page.getByLabel('单价')
  const save = page.getByRole('button', { name: '保存' })
  for (const invalid of ['0', '-1', '1.00001']) {
    await price.fill(invalid)
    await save.click()
    await expect(price).toBeFocused()
    expect(prices).toEqual([])
  }
  await price.fill('0.0001')
  await save.click()
  await expect(page.getByRole('status')).toHaveText('运营配置已保存')
  expect(prices).toEqual([0.0001])
})

test('运营草稿在后退、刷新、上传覆盖时受保护，确认离开才丢弃', async ({ page }) => {
  const writes: string[] = []
  await page.route('**/api/v2/{tasks*,operations-config}', route => {
    if (route.request().method() !== 'GET') writes.push(route.request().method())
    const data = route.request().url().endsWith('operations-config') ? config : { items: [], total_pages: 1 }
    return route.fulfill({ json: data })
  })
  await page.goto('/01-tasks.html')
  await page.getByRole('link', { name: '运营配置' }).click()
  const price = page.getByLabel('单价')
  const dialogs: string[] = []
  page.on('dialog', async dialog => {
    dialogs.push(dialog.type())
    if (dialogs.length === 4) await dialog.accept()
    else await dialog.dismiss()
  })
  await price.fill('5')
  await page.goBack()
  await expect.poll(() => dialogs).toEqual(['confirm'])
  await expect(page).toHaveURL('/06-operations.html')
  await expect(price).toHaveValue('5')
  await page.evaluate(() => location.reload())
  await expect.poll(() => dialogs.length).toBe(2)
  await expect(price).toHaveValue('5')
  await page.locator('input[type=file]').setInputFiles({ name: 'new.xlsx', mimeType: 'application/octet-stream', buffer: Buffer.from('test') })
  await expect.poll(() => dialogs.length).toBe(3)
  await expect(price).toHaveValue('5')
  await page.getByRole('link', { name: '任务', exact: true }).click()
  await expect(page).toHaveURL('/01-tasks.html')
  await page.getByRole('link', { name: '运营配置' }).click()
  await expect(price).toHaveValue('2.5')
  await price.fill('6')
  await price.fill('2.50')
  await page.getByRole('link', { name: '任务', exact: true }).click()
  await expect(page).toHaveURL('/01-tasks.html')
  expect(dialogs).toEqual(['confirm', 'beforeunload', 'confirm', 'confirm'])
  expect(writes).toEqual([])
})

test('两张表独立增删，提示缺失字段，按接口约定保存并读回', async ({ page }) => {
  let saved = config
  let writes = 0
  await page.route('**/api/v2/operations-config', route => {
    if (route.request().method() === 'PUT') {
      writes++
      saved = route.request().postDataJSON()
    }
    return route.fulfill({ json: saved })
  })
  await page.goto('/06-operations.html?task_id=one')
  const shipping = page.getByRole('region', { name: '物流配置' })
  const pricing = page.getByRole('region', { name: '数量报价' })
  await expect(page.getByLabel('试算成本')).toHaveAttribute('placeholder', '选填')
  await expect(page.getByRole('main')).not.toContainText(/巨妙|的款式选择运费模板|同款 SKU 成本|同成本商品优先/)
  await shipping.getByRole('button', { name: '删除' }).click()
  await expect(shipping).toContainText('没有物流配置')
  await shipping.getByRole('button', { name: '新增' }).click()
  await page.getByRole('button', { name: '保存' }).click()
  await expect(page.getByRole('status')).toHaveText('请补齐款式编码和运费模板名称')
  await shipping.getByLabel('款式编码').fill('款式三')
  await shipping.getByLabel('运费模板名称').selectOption('20')
  await pricing.getByRole('button', { name: '新增' }).click()
  await pricing.getByLabel('商品编码').last().fill('SKU-003')
  await pricing.getByLabel('起订量').last().fill('2')
  await page.getByRole('button', { name: '保存' }).click()
  await expect(page.getByRole('status')).toHaveText('请补齐商品编码、起订量和单价')
  expect(writes).toBe(0)
  await pricing.getByLabel('单价').last().fill('18.5')
  await page.getByRole('button', { name: '保存' }).click()
  await expect(page.getByRole('status')).toHaveText('运营配置已保存')
  expect(saved).toEqual({
    minimum_order: 1,
    logistics_profiles: [{ style_code: '款式三', freight_template_name: '新模板', freight_template_id: 20 }],
    pricing_rules: [...config.pricing_rules, { sku_code: 'SKU-003', begin_amount: 2, unit_price: 18.5 }],
  })
  await page.reload()
  await expect(shipping.getByLabel('运费模板名称')).toHaveValue('20')
  await expect(pricing.getByLabel('单价').last()).toHaveValue('18.5')
  await expect(page.getByRole('link', { name: '任务详情' })).toHaveAttribute('href', '/03-detail.html?task_id=one')
})

test('上传 Excel 后刷新两张表，下载从同源接口读取', async ({ page }) => {
  await page.route('**/api/v2/operations-config', route => route.fulfill({ json: config }))
  await page.route('**/api/v2/operations-config/upload', route => {
    expect(route.request().method()).toBe('POST')
    expect(route.request().postData()).toContain('name="file"; filename="new.xlsx"')
    return route.fulfill({ json: { logistics_profiles: [], pricing_rules: [] } })
  })
  await page.context().route('**/api/v2/operations-config/download', route => route.fulfill({
    headers: { 'content-disposition': 'attachment; filename="operations.xlsx"' }, body: 'test',
  }))
  await page.goto('/06-operations.html')
  await expect(page.getByRole('button', { name: '保存' })).toBeEnabled()
  await expect(page.getByRole('banner').getByRole('status')).toHaveCount(0)
  const chooser = page.waitForEvent('filechooser')
  await page.getByRole('button', { name: '上传 Excel' }).click()
  await (await chooser).setFiles({ name: 'new.xlsx', mimeType: 'application/octet-stream', buffer: Buffer.from('test') })
  await expect(page.getByRole('status')).toHaveText('运营配置已上传')
  await expect(page.getByText('没有数量报价')).toBeVisible()
  await page.getByRole('region', { name: '物流配置' }).getByRole('button', { name: '新增' }).click()
  await page.getByLabel('运费模板名称').selectOption('30')
  const download = page.waitForEvent('download')
  await page.getByRole('link', { name: '下载当前配置' }).click()
  expect((await download).suggestedFilename()).toBe('operations.xlsx')
  await expect(page.getByLabel('运费模板名称')).toHaveValue('30')
})

test('配置读取失败时禁止将空数据覆盖到工作簿', async ({ page }) => {
  await page.route('**/api/v2/operations-config', route => route.fulfill({ status: 502, json: { detail: 'backend unreachable' } }))
  await page.goto('/06-operations.html')
  await expect(page.getByRole('status')).toHaveText('接口未连通')
  await expect(page.getByText('没有读到运营配置：backend unreachable')).toBeVisible()
  await expect(page.getByRole('button', { name: '保存' })).toBeDisabled()
})

test('重名和失效 ID 必须重选，刷新失败保留草稿，恢复后按 ID 保存', async ({ page }) => {
  let failed = false
  let saved: unknown
  const original = { logistics_profiles: [
    { style_code: '旧版', freight_template_name: '同名' },
    { style_code: '失效', freight_template_name: '同名', freight_template_id: 123 },
  ], pricing_rules: [] }
  await page.route('**/api/v2/operations-config', route => {
    if (route.request().method() === 'PUT') saved = route.request().postDataJSON()
    return route.fulfill({ json: saved ?? original })
  })
  await page.route('**/api/v2/operations-config/freight-templates', route => route.fulfill(failed
    ? { status: 502, json: { detail: '模板暂时不可用' } }
    : { json: { templates: [{ id: 11, name: '同名' }, { id: 22, name: '同名' }] } }))
  await page.goto('/06-operations.html')
  await expect(page.getByText('原模板「同名」有重名，请按 ID 选择')).toBeVisible()
  await expect(page.getByText('原模板「同名」（ID 123）已不可用')).toBeVisible()
  const save = page.getByRole('button', { name: '保存' })
  await save.click()
  const fields = page.getByLabel('运费模板名称')
  await expect(fields.first()).toBeFocused()
  expect(saved).toBeUndefined()
  await fields.first().selectOption('22')
  failed = true
  await page.getByText('刷新运费模板').click()
  await expect(page.getByRole('alert')).toContainText('模板暂时不可用')
  await expect(save).toBeDisabled()
  failed = false
  await page.getByText('刷新运费模板').click()
  await expect(fields.first()).toHaveValue('22')
  await fields.last().selectOption('11')
  await save.click()
  await expect(page.getByText('运营配置已保存')).toBeVisible()
  expect(saved).toEqual({ logistics_profiles: [
    { style_code: '旧版', freight_template_name: '同名', freight_template_id: 22 },
    { style_code: '失效', freight_template_name: '同名', freight_template_id: 11 },
  ], pricing_rules: [] })
})

test('修改利润率后试算和保存一致，两组独立保存，非法值阻止保存', async ({ page }) => {
  let saved: object = { minimum_order: 1, logistics_profiles: [], pricing_rules: [] }
  let writes = 0
  await page.route('**/api/v2/operations-config', route => {
    if (route.request().method() === 'PUT') { saved = route.request().postDataJSON(); writes++ }
    return route.fulfill({ json: saved })
  })
  await page.route('**/api/v2/operations-config/pricing-preview', route => {
    expect(route.request().postDataJSON()).toEqual({
      cost: '2.10', minimum_order: 1, profit_margins: { 1: [20, 12.5, 10] },
    })
    return route.fulfill({ json: [{ begin_amount: 1, unit_price: '2.71' }] })
  })
  await page.goto('/06-operations.html')
  const panel = page.getByRole('region', { name: '自动三档价' })
  await panel.getByLabel('1 件起利润率', { exact: true }).fill('20')
  await page.getByLabel('试算成本').fill('2.10')
  await page.getByRole('button', { name: '试算', exact: true }).click()
  await expect(panel).toContainText('¥2.71')
  await page.getByLabel('本店默认起订量').selectOption('2')
  await panel.getByLabel('2 件起利润率', { exact: true }).fill('18')
  await page.getByRole('button', { name: '保存', exact: true }).click()
  await expect(page.getByRole('status')).toHaveText('运营配置已保存')
  expect(saved).toEqual({
    minimum_order: 2, logistics_profiles: [], pricing_rules: [],
    profit_margins: { 1: [20, 12.5, 10], 2: [18, 12.5, 10] },
  })
  await page.reload()
  await expect(panel.getByLabel('2 件起利润率', { exact: true })).toHaveValue('18')
  await panel.getByLabel('500 件起利润率', { exact: true }).fill('19')
  await expect(page.getByRole('button', { name: '保存', exact: true })).toBeDisabled()
  expect(writes).toBe(1)
})
