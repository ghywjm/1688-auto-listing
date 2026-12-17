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
      if (path === `${taskPath}/image-generations`) return route.fulfill({ json: [] })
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
      if (method === 'POST' && path === `${reviewPath}/candidates/attributes/keep`) {
        review = { ...review, revision: review.revision + 1, pending_candidates: [] }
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

test('新类目待选择时阻止确认，保留原资料后可以继续编辑', async ({ page }) => {
  const writes = await openReview(page, {
    product: { ...product, category: { category_id: 3, name: '收纳箱', scene: 'popular' } },
    candidates: { attributes: { replacement_category: { previous_id: 3, category_id: 4, category_name: '收纳袋' } } },
  })
  await expect(page.getByText('待采用 · 收纳袋（4）')).toBeVisible()
  await expect(page.locator('[data-confirm]')).toBeDisabled()
  await page.getByRole('button', { name: '保留原资料' }).click()
  await expect(page.getByLabel('容量')).toHaveValue('30L')
  await expect(page.locator('[data-confirm]')).toBeEnabled()
  expect(writes).toEqual([{ method: 'POST', path: `${reviewPath}/candidates/attributes/keep`, body: { expected_revision: 7 } }])
})

test('计量单位缺失时允许单独补填，保留其他交易字段并在刷新后回显', async ({ page }) => {
  const trade = { quotationType: { value: 2, text: '按数量报价' } }
  const writes = await openReview(page, {
    pending_candidates: [], failures: { attributes: '动态 Schema 未收敛或仍有缺失字段' },
    candidates: { attributes: { unresolved_fields: ['cbuUnit'], partial_artifacts: {
      current_schema: { data: { cbuUnit: { fields: { required: true } } } },
    } } },
    product: { ...product, attributes: {}, trade },
  })
  const unit = page.getByLabel(/计量单位/)
  await expect(unit).toHaveValue('')
  await expect(page.locator('[data-confirm]')).toBeDisabled()
  await unit.fill('   ')
  const save = page.getByRole('button', { name: '保存属性' })
  await expect(save).toBeDisabled()
  await unit.fill(' 个 ')
  await save.click()
  await expect(page.getByText('属性已保存')).toBeVisible()
  expect(writes).toEqual([{ method: 'PATCH', path: reviewPath, body: {
    expected_revision: 7, changes: { trade: { ...trade, cbuUnit: { unit: '个' } } },
  } }])
  await page.reload()
  await expect(unit).toHaveValue('个')
  await expect(page.locator('[data-confirm]')).toBeEnabled()
  await expect(page.locator('[data-attrs]')).not.toContainText('动态 Schema')
})

test('有单位选项的商品回显默认值并能与普通属性一起保存', async ({ page }) => {
  const writes = await openReview(page, {
    pending_candidates: [], product: { ...product, trade: { cbuUnit: { unit: '顶' } } },
    candidates: { attributes: { partial_artifacts: {
      current_schema: { data: { cbuUnit: { fields: { required: true, unitOptions: ['顶', '箱'] } } } },
    } } },
  })
  const select = page.getByRole('combobox', { name: /计量单位/ })
  await expect(select).toHaveValue('顶')
  await select.selectOption('箱')
  await page.getByLabel('容量').fill('40L')
  await page.getByRole('button', { name: '保存属性' }).click()
  await expect(page.getByText('属性已保存')).toBeVisible()
  expect(writes[0].body).toMatchObject({ changes: {
    trade: { cbuUnit: { unit: '箱' } }, attributes: { size: { value: '40L' } },
  } })
})

test('审阅页展示任务实际阶梯价，人工修改后不再标记为自动报价', async ({ page }) => {
  const pricing = { mode: 'quantity' as const, matched_rule_id: 'AUTO-COST-1', quantity_ranges: [
    { begin_amount: 1, unit_price: '2.90' }, { begin_amount: 500, unit_price: '2.47' },
    { begin_amount: 2000, unit_price: '2.40' },
  ] }
  const writes = await openReview(page, { product: { ...product, pricing } })
  const prices = page.getByRole('region', { name: '当前数量报价' })
  await expect(prices).toContainText('自动三档价')
  await expect(prices).toContainText('500 件起 ¥2.47')
  expect(writes).toEqual([])
  await openReview(page, { sources: { pricing: 'manual' }, product: { ...product, pricing } })
  await expect(prices).toContainText('人工改价')
})

test('图片等待采用时在图片区说明状态，不在属性区误报缺少主图', async ({ page }) => {
  await openReview(page, {
    image_generation: { generation_revision: 2, status: 'awaiting_adoption' },
    issues: [{ field: 'images.main_images', message: '请添加商品主图', severity: 'error' }],
  })
  await expect(page.locator('[data-attrs]')).not.toContainText('请添加商品主图')
  await expect(page.locator('[data-product-images]')).toContainText('图片生成与审核已完成')
  await expect(page.getByRole('button', { name: '采用图片成品' })).toBeVisible()
  await expect(page.getByText('请添加商品主图', { exact: true })).toHaveCount(0)
})

test('空白必填属性可修改，保存选项ID和多选值后才能重新确认', async ({ page }) => {
  const attributes = {
    fabric: { label: '主面料成分', required: true, ui_type: 'select', value: null, text: null,
      options: [{ value: 10, text: '涤纶' }, { value: 20, text: '棉' }] },
    style: { label: '风格', required: true, ui_type: 'checkbox', value: null, text: null,
      options: [{ value: 30, text: '复古' }, { value: 40, text: '休闲' }] },
    code: { label: '货号', ui_type: 'input', value: '帽子001', text: '帽子001' },
  }
  const writes = await openReview(page, { pending_candidates: [], product: { ...product, attributes } })
  await expect(page.locator('[data-attribute-editor]').getByText('尚未填写')).toHaveCount(2)
  await page.getByLabel('主面料成分', { exact: false }).selectOption('1')
  await page.getByRole('checkbox', { name: '复古', exact: true }).check()
  await expect(page.getByRole('button', { name: '确认并准备发布' })).toBeDisabled()
  await page.getByRole('button', { name: '保存属性', exact: true }).click()
  await expect(page.locator('[data-attribute-edit-status]')).toContainText('属性已保存')
  await expect(page.getByRole('button', { name: '确认并准备发布' })).toBeEnabled()
  expect(writes).toEqual([{ method: 'PATCH', path: reviewPath, body: {
    expected_revision: 7, changes: { attributes: {
      ...attributes, fabric: { ...attributes.fabric, value: 20, text: '棉' },
      style: { ...attributes.style, value: [30], text: '复古' },
    } },
  } }])
})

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

test('实测两图绑定同一规格，保存后才能确认，切规格须重新上传', async ({ page }) => {
  const writes = await openReview(page, {
    pending_candidates: [], product: { ...product,
      trade: { officialLogistics: { measuredImageVerify: true } },
      skus: [{ combination_key: 'A', sku_code: '香蕉-A' }, { combination_key: 'B', sku_code: '香蕉-B' }],
    },
  })
  let count = 0
  await page.route('**/review/media', route => route.fulfill({ json: {
    preview_url: reviewPath + '/media/' + (++count === 1 ? 'a' : 'b').repeat(64) + '.jpg',
  } }))
  const panel = page.getByRole('region', { name: '实测图验真' })
  const confirm = page.locator('[data-confirm]')
  await expect(confirm).toBeDisabled()
  const image = { name: 'actual.jpg', mimeType: 'image/jpeg', buffer: Buffer.from('isolated upload fixture') }
  await panel.getByLabel('重量实测图', { exact: true }).setInputFiles(image)
  await expect(panel.getByRole('img', { name: '重量实测图' })).toBeVisible()
  await expect(panel.getByRole('button', { name: '保存实测图' })).toBeDisabled()
  await panel.getByLabel('长宽高实测图', { exact: true }).setInputFiles(image)
  await expect(panel.getByRole('button', { name: '保存实测图' })).toBeEnabled()
  await panel.getByRole('button', { name: '保存实测图' }).click()
  await expect(confirm).toBeEnabled()
  expect(writes.at(-1)).toEqual({
    method: 'PATCH', path: reviewPath, body: { expected_revision: 7, changes: { measurement: {
      sku_key: 'A', weight: 'a'.repeat(64) + '.jpg', dimensions: 'b'.repeat(64) + '.jpg',
    } } },
  })
  await panel.getByLabel('实测规格').selectOption('B')
  await expect(panel.getByRole('img')).toHaveCount(0)
  await expect(confirm).toBeDisabled()
  await panel.getByRole('button', { name: '取消修改' }).click()
  await expect(panel.getByLabel('实测规格')).toHaveValue('A')
  await expect(confirm).toBeEnabled()
})

test('自定义产品属性为空时不填词，人工补齐后与资料一起保存', async ({ page }) => {
  const writes = await openReview(page, { pending_candidates: [] })
  const section = page.getByRole('region', { name: '自定义产品属性' })
  await section.getByRole('button', { name: '添加自定义属性' }).click()
  const save = page.getByRole('button', { name: '保存属性', exact: true })
  await expect(save).toBeDisabled()
  await section.getByLabel('自定义属性名称1').fill('测试属性')
  await section.getByLabel('自定义属性值1').fill('人工填写值')
  await save.click()
  await expect(page.locator('[data-attribute-edit-status]')).toContainText('属性已保存')
  expect(writes.at(-1)).toEqual({
    method: 'PATCH', path: reviewPath, body: { expected_revision: 7,
      changes: { custom_attributes: [{ propName: '测试属性', text: '人工填写值' }] } },
  })
})

test('定制项显示本店可用服务，选择即保存，无候选时明确显示', async ({ page }) => {
  const writes = await openReview(page, { product: { ...product, category: { category_id: 1, scene: 'popular' }, trade: { lightCustom: { value: 2490754 } } } })
  let empty = false
  await page.route('**/review/customization', route => route.fulfill({ json: {
    snapshot_id: 'snapshot-1', services: empty ? [] : [
      { prop_id: 3, name: '包装定制', values: [{ value_id: 31, name: '盒装' }] },
    ],
  } }))
  const panel = page.getByRole('region', { name: '定制项', exact: true })
  await panel.getByRole('button', { name: '刷新可用定制项' }).click()
  await panel.getByLabel('盒装').check()
  await expect(panel.getByLabel('盒装')).toBeChecked()
  await expect(panel.getByLabel('盒装')).toBeEnabled()
  expect(writes.at(-1)).toEqual({
    method: 'PATCH', path: reviewPath, body: { expected_revision: 7, changes: {
      customization: { enabled: true, snapshot_id: 'snapshot-1', selections: [{ prop_id: 3, value_ids: [31] }] },
    } },
  })
  empty = true
  await panel.getByRole('button', { name: '刷新可用定制项' }).click()
  await expect(panel).toContainText('当前开放接口没有返回本店、本类目的可选定制项')
})

test('自动提取的核心卖点在属性中回显，并允许运营修改保存', async ({ page }) => {
  const writes = await openReview(page, { pending_candidates: [],
    product: { ...product, custom_attributes: [{ propName: '核心卖点', text: '柔软回弹、趣味互动' }] },
  })
  const section = page.getByRole('region', { name: '自定义产品属性' })
  await expect(section.getByLabel('自定义属性名称1')).toHaveValue('核心卖点')
  await expect(section.getByLabel('自定义属性值1')).toHaveValue('柔软回弹、趣味互动')
  await section.getByLabel('自定义属性值1').fill('运营确认的卖点')
  await page.getByRole('button', { name: '保存属性', exact: true }).click()
  await expect(page.locator('[data-attribute-edit-status]')).toContainText('属性已保存')
  expect(writes.at(-1)).toEqual({
    method: 'PATCH', path: reviewPath, body: { expected_revision: 7,
      changes: { custom_attributes: [{ propName: '核心卖点', text: '运营确认的卖点' }] } },
  })
})

test('定制项支持四项，按组保存，切换单选和清空不改变供货方式', async ({ page }) => {
  const writes = await openReview(page, { product: { ...product, category: { category_id: 1, scene: 'popular' },
    trade: { lightCustom: { value: 2490754 }, supplyType: [1, 2] },
    customization: { enabled: true, snapshot_id: 'before', selections: [
      { prop_id: 1, value_ids: [11, 12] }, { prop_id: -2, value_ids: [21] },
    ] },
  } })
  await page.route('**/review/customization', route => route.fulfill({ json: {
    snapshot_id: 'new', services: [
      { prop_id: 1, name: '包装定制', type: 'text', values: [
        { value_id: 11, name: '贴标签' }, { value_id: 12, name: 'opp袋' },
        { value_id: 13, name: '礼盒' }, { value_id: 14, name: '气泡袋' },
      ] },
      { prop_id: -2, name: '标签类型', type: 'radio', values: [
        { value_id: 21, name: '中文标' }, { value_id: 22, name: '合格证' },
      ] },
    ],
  } }))
  const panel = page.getByRole('region', { name: '定制项', exact: true })
  await panel.getByRole('button', { name: '刷新可用定制项' }).click()
  await expect(panel.getByLabel('贴标签')).toBeChecked()
  await expect(panel.getByLabel('opp袋')).toBeChecked()
  await panel.getByLabel('礼盒').check()
  await expect(panel.getByLabel('气泡袋')).toBeDisabled()
  await panel.getByLabel('合格证').check()
  await expect(panel.getByLabel('中文标')).not.toBeChecked()
  await expect(panel.getByLabel('中文标')).toBeEnabled()
  expect(writes.at(-1)?.body).toMatchObject({ changes: { customization: {
    enabled: true, selections: [{ prop_id: 1, value_ids: [11, 12, 13] }, { prop_id: -2, value_ids: [22] }],
  } } })
  await page.reload()
  await expect(panel.getByLabel('礼盒')).toBeChecked()
  await panel.getByLabel('礼盒').uncheck()
  await expect(panel.getByLabel('气泡袋')).toBeEnabled()
  await panel.getByRole('button', { name: '清空选择' }).click()
  await expect(panel.getByRole('checkbox', { checked: true })).toHaveCount(0)
  await expect(panel.getByLabel('气泡袋')).toBeEnabled()
  expect(writes.at(-1)?.body).toMatchObject({ changes: { customization: { enabled: false, selections: [] } } })
})

test('定制供货可独立显示，定制项保存失败时恢复已保存的选择', async ({ page }) => {
  await openReview(page, { product: { ...product, category: { category_id: 1, scene: 'popular' },
    trade: { supplyType: [1, 2] },
    customization: { enabled: true, snapshot_id: 'saved', selections: [{ prop_id: 1, value_ids: [11] }] },
  } })
  await page.route('**/review/customization', route => route.fulfill({ json: {
    snapshot_id: 'new', services: [{ prop_id: 1, name: '包装', type: 'text', values: [
      { value_id: 11, name: '贴标签' }, { value_id: 12, name: '礼盒' },
    ] }],
  } }))
  await page.route('**/tasks/review-1/review', route => route.request().method() === 'PATCH'
    ? route.fulfill({ status: 400, json: { detail: '定制项保存失败' } }) : route.fallback())
  const panel = page.getByRole('region', { name: '定制项', exact: true })
  await panel.getByRole('button', { name: '刷新可用定制项' }).click()
  await panel.getByLabel('礼盒').click()
  await expect(panel.getByRole('alert')).toBeVisible()
  await expect(panel.getByLabel('贴标签')).toBeChecked()
  await expect(panel.getByLabel('礼盒')).not.toBeChecked()
})

test('飞书实测图未唯一匹配时先选规格，复用原图保存，不默认第一项', async ({ page }) => {
  const pair = { weight: 'a'.repeat(64) + '.jpg', dimensions: 'b'.repeat(64) + '.png' }
  const writes = await openReview(page, {
    pending_candidates: [], pending_measurement: pair, sources: { measurement: 'input' },
    product: { ...product, trade: { officialLogistics: { measuredImageVerify: true } },
      skus: [{ combination_key: 'A', sku_code: 'NNL-001' }, { combination_key: 'B', sku_code: 'NNL-002' }] },
  })
  const panel = page.getByRole('region', { name: '实测图验真' })
  const select = panel.getByLabel('实测规格')
  await expect(select).toHaveValue('')
  await expect(panel).toContainText('未能匹配唯一规格')
  await expect(panel.getByRole('img')).toHaveCount(2)
  await expect(page.locator('[data-confirm]')).toBeDisabled()
  await select.selectOption('A')
  await select.selectOption('B')
  await expect(panel.getByRole('img')).toHaveCount(2)
  await panel.getByRole('button', { name: '保存实测图' }).click()
  await expect(page.locator('[data-confirm]')).toBeEnabled()
  expect(writes).toEqual([{ method: 'PATCH', path: reviewPath, body: {
    expected_revision: 7, changes: { measurement: { ...pair, sku_key: 'B' } },
  } }])
  await page.reload()
  await expect(select).toHaveValue('B')
  await expect(panel.getByRole('img')).toHaveCount(2)
})

test('飞书实测图自动绑定后显示匹配结果并允许直接确认', async ({ page }) => {
  const writes = await openReview(page, {
    pending_candidates: [], sources: { measurement: 'input' },
    product: { ...product, trade: { officialLogistics: { measuredImageVerify: true } },
      skus: [{ combination_key: 'A', sku_code: 'NNL-001' }],
      measurement: { sku_key: 'A', weight: 'a'.repeat(64) + '.jpg', dimensions: 'b'.repeat(64) + '.jpg' } },
  })
  const panel = page.getByRole('region', { name: '实测图验真' })
  await expect(panel).toContainText('已从飞书匹配两张实测图')
  await expect(panel.getByLabel('实测规格')).toHaveValue('A')
  await expect(page.locator('[data-confirm]')).toBeEnabled()
  expect(writes).toEqual([])
})

test('多规格实测照片手选后保留其他组，可逐组切换、取消和刷新', async ({ page }) => {
  const choices = {
    weight: ['A_重量', 'B_重量', 'B_第二张'].map((name, i) => ({ name, file: String(i + 1).repeat(64) + '.jpg' })),
    dimensions: ['B_尺寸', 'A_尺寸'].map((name, i) => ({ name, file: String(i + 4).repeat(64) + '.jpg' })),
  }
  const first = { sku_key: 'A', weight: choices.weight[0].file, dimensions: choices.dimensions[1].file }
  const second = { sku_key: 'B', weight: choices.weight[2].file, dimensions: choices.dimensions[0].file }
  const writes = await openReview(page, {
    pending_candidates: [], measurement_choices: choices, measurement_suggestions: [first],
    product: { ...product, trade: { officialLogistics: { measuredImageVerify: true } },
      skus: [{ combination_key: 'A', sku_code: 'A' }, { combination_key: 'B', sku_code: 'B' }] },
  })
  const panel = page.getByRole('region', { name: '实测图验真' })
  const select = panel.getByLabel('实测规格')
  const confirm = page.locator('[data-confirm]')
  await expect(panel).toContainText('有照片未能唯一匹配')
  await expect(confirm).toBeDisabled()
  await expect(select).toHaveValue('A')
  await panel.getByRole('button', { name: '添加实测规格' }).click()
  await expect(select).toHaveValue('')
  await expect(select.locator('option[value="A"]')).toBeDisabled()
  await select.selectOption('B')
  await panel.getByRole('button', { name: 'B_第二张' }).click()
  const save = panel.getByRole('button', { name: '保存实测图' })
  await expect(save).toBeDisabled()
  await panel.getByRole('button', { name: 'B_尺寸' }).click()
  await save.click()
  await expect(confirm).toBeEnabled()
  expect(writes.at(-1)?.body).toMatchObject({ changes: { measurement: [first, second] } })
  await page.reload()
  await expect(panel).toContainText('已保存 2 组实测图')
  await panel.getByRole('button', { name: /第 2 组/ }).click()
  await expect(panel.getByRole('button', { name: 'B_第二张' })).toHaveAttribute('aria-pressed', 'true')
  await panel.getByRole('button', { name: '移除本组' }).click()
  await expect(confirm).toBeDisabled()
  await panel.getByRole('button', { name: '取消修改' }).click()
  await expect(panel.getByRole('button', { name: /第 2 组/ })).toBeVisible()
})

test('同规格实测图多选一时两列独立展示，未保存前不能确认', async ({ page }) => {
  const writes = await openReview(page, {
    pending_candidates: [], measurement_choices: {
      weight: [{ name: '重量1', file: '1.jpg' }, { name: '重量2', file: '2.jpg' }],
      dimensions: [{ name: '尺寸照', file: '3.png' }],
    },
    product: { ...product, skus: [{ combination_key: 'A', sku_code: 'A' }] },
  })
  const panel = page.getByRole('region', { name: '实测图验真' })
  await expect(page.locator('[data-confirm]')).toBeDisabled()
  await panel.getByRole('button', { name: '重量2' }).click()
  await panel.getByRole('button', { name: '尺寸照' }).click()
  await panel.getByRole('button', { name: '保存实测图' }).click()
  await expect(page.locator('[data-confirm]')).toBeEnabled()
  expect(writes.at(-1)?.body).toMatchObject({ changes: { measurement: { sku_key: 'A', weight: '2.jpg', dimensions: '3.png' } } })
})
