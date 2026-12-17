import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Button, Card, Form, Input, Table } from '@heroui/react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { json } from './api'
import { shopScope } from './shopScope'
import { useShopScope } from './shops'
import { Page, tableControlProps } from './ui'
import { useUnsavedChanges } from './useUnsavedChanges'

type Template = { id: number; name: string }
type MinimumOrder = 1 | 2
type Margins = Partial<Record<MinimumOrder, (number | string)[]>>
const defaults = { 1: [25, 12.5, 10], 2: [22.5, 12.5, 10] }
function numericMargins(margins?: Margins) {
  return margins && Object.fromEntries(Object.entries(margins).map(([key, values]) => [key, values.map(Number)]))
}
function invalidRates(values: (number | string)[]) {
  return values.some((rate, i) => rate === '' || Number(rate) < 0 || Number(rate) >= 97.5 ||
    (i > 0 && Number(rate) > Number(values[i - 1])))
}
type Config = {
  profit_margins?: Margins
  minimum_order: MinimumOrder
  logistics_profiles: { style_code: string; freight_template_name: string; freight_template_id?: number | null }[]
  pricing_rules: { sku_code?: string; style_code?: string; begin_amount: number | string; unit_price: number | string }[]
}

const path = '/api/v2/operations-config'
const header = 'flex flex-wrap items-baseline justify-between gap-3 px-4 pt-[18px]'
const actions = 'text-right whitespace-nowrap'
const remove = 'btn ghost rounded-lg px-2.5 py-1.5 text-[13px]'
const cellInput = 'w-full rounded-lg border border-solid border-transparent bg-transparent px-1.5 py-1 [font:inherit] text-inherit focus:border-ink/18 focus:bg-white focus:outline-none'

function AutomaticPricing({ minimum, disabled, margins, change }: {
  minimum: MinimumOrder; disabled: boolean; margins?: Margins; change: (value: Partial<Config>) => void
}) {
  const rates = margins?.[minimum] ?? defaults[minimum]
  const invalid = invalidRates(rates)
  const { api } = useShopScope()
  const [cost, setCost] = useState('')
  const preview = useMutation({
    mutationFn: () => api<{ begin_amount: number; unit_price: string }[]>(`${path}/pricing-preview`,
      json('POST', { cost, minimum_order: minimum, profit_margins: numericMargins(margins) })),
  })
  const valid = !invalid && /^\d+(\.\d{1,4})?$/.test(cost) && Number(cost) > 0
  return <Card className="panel mt-5 p-4" role="region" aria-label="自动三档价">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <div className="flex flex-wrap items-center gap-3">
        <h2 className="m-0">自动三档价</h2>
        <select className="shop-select" aria-label="本店默认起订量" value={minimum} disabled={disabled}
          onChange={event => { preview.reset(); change({ minimum_order: Number(event.target.value) as MinimumOrder }) }}>
          <option value={1}>一件起订</option><option value={2}>两件起订</option>
        </select>
        <span className="text-[13px] text-muted">售价 = 成本 ÷（1 − 2.5% − 利润率），不含运费</span>
      </div>
      <div className="flex items-center gap-2">
        <label className="flex items-center gap-2 text-[13px] text-muted">试算成本（元）
        <Input aria-label="试算成本" placeholder="选填" inputMode="decimal" value={cost}
          className="w-28 rounded-lg border border-solid border-line bg-white px-3 py-2 font-sans text-[13px] text-ink tabular-nums focus:border-ink/40 focus:outline-none"
          onChange={event => { setCost(event.target.value.trim()); preview.reset() }}
          onKeyDown={event => {
            if (event.key !== 'Enter') return
            event.preventDefault()
            if (valid && !preview.isPending && !disabled) preview.mutate()
          }} /></label>
        <Button className="btn ghost" isDisabled={disabled || !valid || preview.isPending}
          onPress={() => preview.mutate()}>{preview.isPending ? '计算中…' : '试算'}</Button>
      </div>
    </div>
    <div className="mt-3 grid grid-cols-3 gap-2 tabular-nums max-[520px]:grid-cols-1" aria-live="polite">
      {[minimum, 500, minimum === 1 ? 2000 : 5000].map((amount, i) => {
        const price = preview.data?.find(row => row.begin_amount === amount)
        return <div key={amount} className="flex flex-wrap items-baseline gap-x-3 rounded-lg bg-soft px-3 py-2 text-[13px]">
          <strong>{amount} 件起</strong><label className="flex items-center gap-1 text-muted">
            利润率 <input type="number" min="0" step="any" required aria-label={String(amount) + ' 件起利润率'}
              className="w-[76px] rounded-md border border-solid border-line bg-white px-2 py-1 text-ink tabular-nums"
              value={rates[i]} disabled={disabled} onChange={event => {
                preview.reset()
                change({ profit_margins: { ...margins, [minimum]: rates.map((v, j) => j === i ? event.target.value : v) } })
              }} /> %
          </label>
          {price && <strong className="ml-auto text-base">¥{price.unit_price}</strong>}
        </div>
      })}
    </div>
    <div className="mt-3 flex items-center justify-between gap-2 text-[13px] text-muted">
      <span>优先使用商品编码对应的手动报价。所选规格成本相同且均未手动报价时，按本店利润率计算。</span>
      <Button className="chip shrink-0" isDisabled={disabled || !margins?.[minimum]} onPress={() => {
        const next = { ...margins }
        delete next[minimum]
        preview.reset()
        change({ profit_margins: Object.keys(next).length ? next : undefined })
      }}>恢复本组默认</Button>
    </div>
    {invalid && <p role="alert" className="text-fail">请填完整三档利润率，数值从高到低，范围为 0% 至 97.5%（不含）。</p>}
    {cost && !invalid && !valid && <p className="mt-3 mb-0 text-[13px] text-fail">请输入大于 0 的成本，最多保留四位小数。</p>}
    {preview.error && <p className="mt-3 mb-0 text-fail" role="alert">{preview.error.message}</p>}
  </Card>
}

function CopyConfig({ current, apply, close }: { current: Config; apply: (value: Config) => void; close: () => void }) {
  const { shops, shopId, shop } = useShopScope()
  const sources = shops.filter(item => item.is_active && item.shop_id !== shopId)
  const [sourceId, setSourceId] = useState(sources[0].shop_id)
  const dialog = useRef<HTMLDialogElement>(null)
  useEffect(() => { dialog.current!.showModal() }, [])
  const source = shopScope(sourceId)
  const query = useQuery({
    queryKey: source.shopQueryKey('operations-config'),
    queryFn: () => source.api<Config>(path),
  })
  const mapped = new Set(current.logistics_profiles.map(row => row.style_code.trim()))
  const priced = new Set(current.pricing_rules.map(row => row.sku_code?.trim()))
  const styles = new Set(query.data?.logistics_profiles.map(row => row.style_code.trim()))
  const additions = [...styles].filter(code => !mapped.has(code))
  const prices = query.data?.pricing_rules.filter(row => row.sku_code && !priced.has(row.sku_code.trim())) ?? []
  const empty = !additions.length && !prices.length
  return <dialog ref={dialog} className="shop-dialog panel" aria-label="跨店复制" onCancel={close}>
    <h2>复制款式和报价到{shop?.shop_name}</h2>
    <div className="shop-form">
      <label className="shop-field">来源店铺
        <select className="shop-select" value={sourceId} onChange={event => setSourceId(event.target.value)}>
          {sources.map(item => <option key={item.shop_id} value={item.shop_id}>{item.shop_name}</option>)}
        </select>
      </label>
      {query.isFetching ? <p className="m-0">正在读取来源店铺…</p>
        : query.error ? <p className="m-0 text-fail" role="alert">{query.error.message}</p>
          : empty ? <p className="m-0">没有可以新增的款式或报价。</p>
            : <div className="max-h-[36vh] overflow-y-auto rounded-lg bg-soft p-3 leading-6">
              <strong>新增 {additions.length} 个物流款式，{prices.length} 条阶梯报价</strong>
              {!!additions.length && <div>待选本店运费模板的款式有{additions.join('、')}</div>}
              {!!prices.length && <div>新增报价的商品编码有{[...new Set(prices.map(row => row.sku_code))].join('、')}</div>}
            </div>}
      <p className="shop-help">保留已有配置。新增款式需选择本店运费模板，保存后生效。</p>
      <div className="actions justify-end">
        <Button className="btn ghost" onPress={close}>取消</Button>
        <Button className="btn" isDisabled={query.isFetching || query.isError || empty} onPress={() => apply({
          ...current,
          logistics_profiles: [...current.logistics_profiles, ...additions.map(style_code => ({ style_code, freight_template_name: '' }))],
          pricing_rules: [...current.pricing_rules, ...prices.map(row => ({ ...row }))],
        })}>加入草稿</Button>
      </div>
    </div>
  </dialog>
}

export default function Operations() {
  const client = useQueryClient()
  const { api, shopQueryKey, scopedApiUrl, shops, shopId } = useShopScope()
  const queryKey = shopQueryKey('operations-config')
  const query = useQuery({ queryKey, queryFn: () => api<Config>(path) })
  const catalog = useQuery({
    queryKey: shopQueryKey('freight-templates'),
    queryFn: () => api<{ templates: Template[] }>(`${path}/freight-templates`),
  })
  const [copying, setCopying] = useState(false)
  const [draft, setDraft] = useState<Config>()
  const [flag, setFlag] = useState('')
  const upload = useRef<HTMLInputElement>(null)
  const config = draft ?? query.data
  const logistics = config?.logistics_profiles ?? []
  const templates = catalog.data?.templates ?? []
  const names = new Map<string, Template[]>()
  for (const item of templates) {
    const name = item.name.trim()
    names.set(name, [...(names.get(name) ?? []), item])
  }
  const matches = logistics.map(row => {
    if (row.freight_template_id != null) return templates.find(item => item.id === row.freight_template_id)
    const named = names.get(row.freight_template_name.trim())
    return named?.length === 1 ? named[0] : undefined
  })
  const unresolved = matches.filter(item => !item).length
  const payload = draft ? {
    ...draft,
    profit_margins: numericMargins(draft.profit_margins),
    pricing_rules: draft.pricing_rules.map(row => ({
      ...row, begin_amount: Number(row.begin_amount), unit_price: Number(row.unit_price),
    })),
  } : query.data
  const dirty = !!draft && JSON.stringify(payload) !== JSON.stringify(query.data)
  useUnsavedChanges(dirty)
  const write = useMutation({
    mutationFn: async (file?: File) => {
      if (file) {
        const body = new FormData()
        body.append('file', file, file.name.replace(/\.xlsx$/i, '.xlsx'))
        return api<Config>(`${path}/upload`, { method: 'POST', body })
      }
      return api<Config>(path, json('PUT', {
        ...payload,
        logistics_profiles: logistics.map((row, i) => ({
          style_code: row.style_code, freight_template_id: matches[i]!.id, freight_template_name: matches[i]!.name,
        })),
      }))
    },
    onSuccess: (data, file) => {
      client.setQueryData(queryKey, data)
      setDraft(undefined)
      setFlag(file ? '运营配置已上传' : '运营配置已保存')
    },
    onError: (_, file) => {
      setFlag(file ? '上传失败' : '保存失败')
    },
  })
  const disabled = !config || write.isPending
  const invalidGroup = Object.entries(config?.profit_margins ?? {}).find(([, values]) => invalidRates(values))
  const checking = logistics.length > 0 && (catalog.isFetching || catalog.isError)
  function edit(changes: Partial<Config>) {
    setDraft({ ...config!, ...changes })
    write.reset()
    setFlag('')
  }
  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const inputs = event.currentTarget.querySelectorAll<HTMLInputElement | HTMLSelectElement>('table input, table select')
    const blank = Array.from(inputs).find(input => !input.value.trim())
    if (blank) {
      setFlag(blank.closest('[data-logistics]') ? '请补齐款式编码和运费模板名称' : '请补齐商品编码、起订量和单价')
      blank.focus()
      return
    }
    if (!disabled && !checking && !unresolved && !invalidGroup) write.mutate(undefined)
  }

  const pricing = config?.pricing_rules ?? []
  const priced = new Set(pricing.map(row => row.sku_code?.trim()).filter(Boolean))
  return <Page pending={query.isPending} error={query.error} flag={flag}>
    <Form onSubmit={save}>
      <div className="hero min-[962px]:items-center">
        <h1 className="m-0">运营配置</h1>
        <div className="actions">
          {shops.some(item => item.is_active && item.shop_id !== shopId) &&
            <Button className="btn ghost" isDisabled={disabled} aria-haspopup="dialog" onPress={() => setCopying(true)}>从其他店铺复制</Button>}
          <a className="btn ghost" href={scopedApiUrl(`${path}/download`)} target="_blank" rel="noopener">下载当前配置</a>
          <Button className="btn ghost" isDisabled={write.isPending} onPress={() => upload.current?.click()}>上传 Excel</Button>
          <input type="file" accept=".xlsx" ref={upload} hidden onChange={event => {
            const file = event.target.files?.[0]
            event.target.value = ''
            if (!file) return
            if (!file.name.toLowerCase().endsWith('.xlsx')) return window.alert('只支持 .xlsx 格式的 Excel 文件')
            if (dirty && !window.confirm('上传 Excel 会覆盖未保存的运营配置，确定继续吗？')) return
            write.mutate(file)
          }} />
          <Button className="btn" type="submit" isDisabled={disabled || checking || !!invalidGroup}>保存</Button>
        </div>
      </div>
      {write.error && <p role="alert" className="action-feedback whitespace-pre-line text-fail">{write.error.message}</p>}
      {config && <AutomaticPricing key={config.minimum_order ?? 1} minimum={config.minimum_order ?? 1}
        disabled={disabled} margins={config.profit_margins} change={edit} />}
      {invalidGroup && Number(invalidGroup[0]) !== config?.minimum_order &&
        <p role="alert" className="text-fail">请先修正 {invalidGroup[0]} 件起订的利润率。</p>}
      <div className="mt-5 grid grid-cols-[0.9fr_1.1fr] items-start gap-4 max-[961px]:grid-cols-1">
        <Card className="panel min-w-0 overflow-x-auto" role="region" aria-label="物流配置" data-logistics="">
          <Card.Header className={header}>
            <div className="flex items-baseline gap-2"><h2 className="m-0">物流配置</h2>
              {catalog.isSuccess && <span className="sub">本店 {templates.length} 个模板</span>}
            </div>
            <div className="flex flex-wrap items-center gap-3">
              <Button className="chip" isDisabled={catalog.isFetching || write.isPending} onPress={() => void catalog.refetch()}>
                {catalog.isFetching ? '正在读取…' : '刷新运费模板'}
              </Button>
              <Button className="btn ghost" isDisabled={disabled} onPress={() => edit({
                logistics_profiles: [...logistics, { style_code: '', freight_template_name: '' }],
              })}>新增</Button>
            </div>
          </Card.Header>
          {catalog.error ? <p role="alert" className="mx-4 mb-0 text-[13px] text-fail">{catalog.error.message}</p>
            : catalog.isSuccess && !templates.length ? <p className="mx-4 mb-0 text-[13px] text-warn">本店暂无运费模板，请在 1688 创建后刷新。</p>
              : catalog.isSuccess && !!unresolved && <p className="mx-4 mb-0 text-[13px] text-warn">还有 {unresolved} 个款式需要选择本店运费模板。</p>}
          <Table>
            <Table.Content className="mb-3 min-w-[420px] table-fixed" aria-label="物流配置" aria-busy={query.isPending}>
              <Table.Header>
                <Table.Column className="w-[34%]" isRowHeader>款式编码</Table.Column>
                <Table.Column>运费模板名称</Table.Column>
                <Table.Column className={`${actions} w-[88px]`}>操作</Table.Column>
              </Table.Header>
              <Table.Body renderEmptyState={() => query.error ? `没有读到运营配置：${query.error.message}`
                : query.isPending ? '正在读取物流配置…' : '没有物流配置'}>
                {logistics.map((row, index) => <Table.Row key={index} id={index} textValue={row.style_code || '新增物流配置'}>
                  <Table.Cell focusMode="child"><Input className={cellInput} {...tableControlProps}
                      aria-label="款式编码" placeholder="输入款式编码" disabled={disabled} value={row.style_code}
                      autoFocus={!row.style_code}
                      onChange={event => edit({ logistics_profiles: logistics.map(item => item === row
                        ? { ...row, style_code: event.target.value } : item) })} /></Table.Cell>
                  <Table.Cell focusMode="child">
                    <select {...tableControlProps} aria-label="运费模板名称" value={matches[index]?.id ?? ''}
                      className="w-full min-w-0 rounded-lg border border-solid border-line bg-white px-2 py-2 font-sans text-[13px] text-ink enabled:cursor-pointer enabled:hover:border-hovered disabled:bg-soft aria-invalid:border-warn"
                      disabled={disabled || !templates.length || catalog.isError || catalog.isFetching}
                      aria-invalid={catalog.isSuccess && !matches[index]}
                      title={matches[index] ? `${matches[index].name} (ID ${matches[index].id})` : row.freight_template_name}
                      onKeyDown={event => event.stopPropagation()}
                      onChange={event => {
                        const selected = templates.find(item => item.id === Number(event.target.value))!
                        edit({ logistics_profiles: logistics.map(item => item === row ? {
                          ...row, freight_template_id: selected.id, freight_template_name: selected.name,
                        } : item) })
                      }}>
                      <option disabled value="">{catalog.isSuccess ? '请选择运费模板' : row.freight_template_name || '等待读取模板'}</option>
                      {templates.map(item => <option key={item.id} value={item.id}>
                        {item.name}{names.get(item.name.trim())!.length > 1 ? ` (ID ${item.id})` : ''}
                      </option>)}
                    </select>
                    {catalog.isSuccess && !matches[index] && row.freight_template_name &&
                      <p className="m-0 mt-1 break-normal text-[12px] text-warn">原模板「{row.freight_template_name}」{row.freight_template_id != null
                        ? `（ID ${row.freight_template_id}）已不可用`
                        : names.has(row.freight_template_name.trim()) ? '有重名，请按 ID 选择' : '在本店未找到'}</p>}
                  </Table.Cell>
                  <Table.Cell className={actions} focusMode="child"><span {...tableControlProps}>
                    <Button className={remove} isDisabled={disabled}
                      onPress={() => edit({ logistics_profiles: logistics.filter(item => item !== row) })}>删除</Button>
                  </span></Table.Cell>
                </Table.Row>)}
              </Table.Body>
            </Table.Content>
          </Table>
        </Card>
        <Card className="panel min-w-0 overflow-x-auto" role="region" aria-label="数量报价">
          <Card.Header className={header}>
            <h2 className="m-0">手动报价（可选）</h2>
            <div className="flex flex-wrap items-center gap-3"><span className="sub">已设置 {priced.size} 个商品编码</span>
              <Button className="btn ghost" isDisabled={disabled} onPress={() => edit({
                pricing_rules: [...pricing, { sku_code: '', begin_amount: '', unit_price: '' }],
              })}>新增</Button>
            </div>
          </Card.Header>
          <p className="mx-4 mb-2 text-[13px] text-muted">填写聚水潭商品编码。各规格可分别填一件起单价。使用阶梯价时，所选编码需填写相同的整组阶梯。</p>
          {pricing.some(row => row.style_code) && <p className="mx-4 mb-2 text-[13px] text-warn">旧款式报价仅供历史任务使用。新任务请按商品编码新增报价。</p>}
          <Table>
            <Table.Content className="mb-3 min-w-[420px]" aria-label="数量报价" aria-busy={query.isPending}>
              <Table.Header>
                <Table.Column isRowHeader>商品编码</Table.Column>
                <Table.Column>起订量</Table.Column>
                <Table.Column>单价</Table.Column>
                <Table.Column className={actions}>操作</Table.Column>
              </Table.Header>
              <Table.Body renderEmptyState={() => query.error ? '没有读到运营配置'
                : query.isPending ? '正在读取数量报价…' : '没有数量报价'}>
                {pricing.map((row, index) => <Table.Row key={index} id={index} textValue={row.sku_code || row.style_code || '新增数量报价'}>
                  {(['sku_code', 'begin_amount', 'unit_price'] as const).map(field => {
                    if (row.style_code && field === 'sku_code') return <Table.Cell key={field}>旧款式 · {row.style_code}</Table.Cell>
                    const label = { sku_code: '商品编码', begin_amount: '起订量', unit_price: '单价' }[field]
                    const step = { sku_code: undefined, begin_amount: 1, unit_price: 0.0001 }[field]
                    return <Table.Cell key={field} focusMode="child"><Input className={cellInput} {...tableControlProps}
                      aria-label={label} placeholder={`输入${label}`} type={field === 'sku_code' ? 'text' : 'number'}
                      min={step} step={step}
                      disabled={disabled || !!row.style_code} value={row[field]} autoFocus={!row.sku_code && field === 'sku_code'}
                      onChange={event => edit({ pricing_rules: pricing.map(item => item === row
                        ? { ...row, [field]: event.target.value } : item) })} /></Table.Cell>
                  })}
                  <Table.Cell className={actions} focusMode="child"><span {...tableControlProps}>
                    <Button className={remove} isDisabled={disabled}
                      onPress={() => edit({ pricing_rules: pricing.filter(item => item !== row) })}>删除</Button>
                  </span></Table.Cell>
                </Table.Row>)}
              </Table.Body>
            </Table.Content>
          </Table>
        </Card>
      </div>
    </Form>
    {copying && config && <CopyConfig current={config} close={() => setCopying(false)} apply={value => {
      edit(value)
      setFlag('已加入草稿，尚未保存')
      setCopying(false)
    }} />}
  </Page>
}
