import { expect, test } from '@playwright/test'

const config = {
  logistics_profiles: [{ style_code: '款式一', freight_template_name: '模板一' }],
  pricing_rules: [{ style_code: '款式二', begin_amount: 3, unit_price: 2.5 }],
}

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
