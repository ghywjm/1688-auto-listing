import { expect, test } from '@playwright/test'

const config = {
  logistics_profiles: [{ style_code: '款式一', freight_template_name: '模板一' }],
  pricing_rules: [{ style_code: '款式二', begin_amount: 3, unit_price: 2.5 }],
}

test('空表保持表头，键盘新增后可逐格编辑、校验缺项并保存', async ({ page }) => {
  let saved: unknown
  await page.route('**/api/**', route => {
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
  const template = shipping.getByRole('textbox', { name: '运费模板名称' })
  await expect(template).toBeFocused()
  await page.keyboard.insertText('模板一')
  await page.keyboard.press('Tab')
  await expect(shipping.getByRole('button', { name: '删除' })).toBeFocused()
  await page.keyboard.press('Shift+Tab')
  await expect(template).toBeFocused()
  await page.getByRole('region', { name: '数量报价' }).getByRole('button', { name: '新增' }).press('Enter')
  await expect(pricing.getByRole('textbox', { name: '款式编码' })).toBeFocused()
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
    logistics_profiles: [{ style_code: 'AB1', freight_template_name: '模板一' }],
    pricing_rules: [{ style_code: 'AB1', begin_amount: 2, unit_price: 3.5 }],
  })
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
  await expect(page.getByText('款式一在物流配置里有', { exact: false })).toBeVisible()
  await shipping.getByRole('button', { name: '删除' }).click()
  await expect(shipping).toContainText('没有物流配置')
  await shipping.getByRole('button', { name: '新增' }).click()
  await page.getByRole('button', { name: '保存' }).click()
  await expect(page.getByRole('status')).toHaveText('请补齐款式编码和运费模板名称')
  await shipping.getByLabel('款式编码').fill('款式三')
  await shipping.getByLabel('运费模板名称').fill('新模板')
  await pricing.getByRole('button', { name: '新增' }).click()
  await pricing.getByLabel('款式编码').last().fill('款式三')
  await pricing.getByLabel('起订量').last().fill('2')
  await page.getByRole('button', { name: '保存' }).click()
  await expect(page.getByRole('status')).toHaveText('请补齐款式编码、起订量和单价')
  expect(writes).toBe(0)
  await pricing.getByLabel('单价').last().fill('18.5')
  await page.getByRole('button', { name: '保存' }).click()
  await expect(page.getByRole('status')).toHaveText('运营配置已保存')
  expect(saved).toEqual({
    logistics_profiles: [{ style_code: '款式三', freight_template_name: '新模板' }],
    pricing_rules: [...config.pricing_rules, { style_code: '款式三', begin_amount: 2, unit_price: 18.5 }],
  })
  await page.reload()
  await expect(shipping.getByLabel('运费模板名称')).toHaveValue('新模板')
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
  await page.route('**/api/v2/operations-config/download', route => route.fulfill({
    headers: { 'content-disposition': 'attachment; filename="operations.xlsx"' }, body: 'test',
  }))
  await page.goto('/06-operations.html')
  await expect(page.getByRole('status')).toHaveText('已接接口')
  const chooser = page.waitForEvent('filechooser')
  await page.getByRole('button', { name: '上传 Excel' }).click()
  await (await chooser).setFiles({ name: 'new.xlsx', mimeType: 'application/octet-stream', buffer: Buffer.from('test') })
  await expect(page.getByRole('status')).toHaveText('运营配置已上传')
  await expect(page.getByText('没有数量报价')).toBeVisible()
  const download = page.waitForEvent('download')
  await page.getByRole('button', { name: '下载当前配置' }).click()
  expect((await download).suggestedFilename()).toBe('operations.xlsx')
})

test('配置读取失败时禁止将空数据覆盖到工作簿', async ({ page }) => {
  await page.route('**/api/**', route => route.fulfill({ status: 502, json: { detail: 'backend unreachable' } }))
  await page.goto('/06-operations.html')
  await expect(page.getByRole('status')).toHaveText('接口未连通')
  await expect(page.getByText('没有读到运营配置：backend unreachable')).toBeVisible()
  await expect(page.getByRole('button', { name: '保存' })).toBeDisabled()
})
