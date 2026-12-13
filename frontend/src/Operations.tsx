import { useRef, useState, type FormEvent } from 'react'
import { Button, Card, Form, Input, Table } from '@heroui/react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, json } from './api'
import { Page, tableControlProps } from './ui'
import { useUnsavedChanges } from './useUnsavedChanges'

type Config = {
  logistics_profiles: { style_code: string; freight_template_name: string }[]
  pricing_rules: { style_code: string; begin_amount: number | string; unit_price: number | string }[]
}

const path = '/api/v2/operations-config'
const queryKey = ['operations-config']
const header = 'flex flex-wrap items-baseline justify-between gap-3 px-4 pt-[18px]'
const actions = 'text-right whitespace-nowrap'
const remove = 'btn ghost rounded-lg px-2.5 py-1.5 text-[13px]'
const cellInput = 'w-full rounded-lg border border-solid border-transparent bg-transparent px-1.5 py-1 [font:inherit] text-inherit focus:border-ink/18 focus:bg-white focus:outline-none'

export default function Operations() {
  const client = useQueryClient()
  const query = useQuery({ queryKey, queryFn: () => api<Config>(path) })
  const [draft, setDraft] = useState<Config>()
  const [flag, setFlag] = useState('')
  const upload = useRef<HTMLInputElement>(null)
  const config = draft ?? query.data
  const payload = draft ? {
    ...draft,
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
        body.append('file', file)
        return api<Config>(`${path}/upload`, { method: 'POST', body })
      }
      return api<Config>(path, json('PUT', payload))
    },
    onSuccess: (data, file) => {
      client.setQueryData(queryKey, data)
      setDraft(undefined)
      setFlag(file ? '运营配置已上传' : '运营配置已保存')
    },
    onError: (error, file) => {
      const action = file ? '上传' : '保存'
      setFlag(`${action}失败`)
      window.alert(`${action}没有成功：${error.message}`)
    },
  })
  const disabled = !config || write.isPending
  function edit(changes: Partial<Config>) {
    setDraft({ ...config!, ...changes })
    setFlag('')
  }
  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const inputs = event.currentTarget.querySelectorAll<HTMLInputElement>('table input')
    const blank = Array.from(inputs).find(input => !input.value.trim())
    if (blank) {
      setFlag(blank.closest('[data-logistics]') ? '请补齐款式编码和运费模板名称' : '请补齐款式编码、起订量和单价')
      blank.focus()
      return
    }
    write.mutate(undefined)
  }

  const logistics = config?.logistics_profiles ?? []
  const pricing = config?.pricing_rules ?? []
  const priced = new Set(pricing.map(row => row.style_code))
  const missing = logistics.map(row => row.style_code).filter(code => code && !priced.has(code))
  return <Page pending={query.isPending} error={query.error} flag={flag}>
    <p className="kicker">运营模板</p>
    <Form onSubmit={save}>
      <div className="hero">
        <div><h1>运营配置</h1><p className="lead">物流配置和数量报价来自当前 operations.xlsx。可以在线改，也可以上传或下载这份表。</p></div>
        <div className="actions">
          <a className="btn ghost" href={`${path}/download`} target="_blank" rel="noopener">下载当前配置</a>
          <Button className="btn ghost" isDisabled={write.isPending} onPress={() => upload.current?.click()}>上传 Excel</Button>
          <input type="file" accept=".xlsx" ref={upload} hidden onChange={event => {
            const file = event.target.files?.[0]
            event.target.value = ''
            if (!file) return
            if (!file.name.toLowerCase().endsWith('.xlsx')) return window.alert('只支持 .xlsx 格式的 Excel 文件')
            if (dirty && !window.confirm('上传 Excel 会覆盖未保存的运营配置，确定继续吗？')) return
            write.mutate(file)
          }} />
          <Button className="btn" type="submit" isDisabled={disabled}>保存</Button>
        </div>
      </div>
      <div className="mt-5 grid grid-cols-[0.9fr_1.1fr] items-start gap-4 max-[961px]:grid-cols-1">
        <Card className="panel min-w-0 overflow-x-auto" role="region" aria-label="物流配置" data-logistics="">
          <Card.Header className={header}>
            <h2 className="m-0">物流配置</h2>
            <div className="flex flex-wrap items-center gap-3"><span className="sub">款式编码 · 运费模板名称</span>
              <Button className="btn ghost" isDisabled={disabled} onPress={() => edit({
                logistics_profiles: [...logistics, { style_code: '', freight_template_name: '' }],
              })}>新增</Button>
            </div>
          </Card.Header>
          <Table>
            <Table.Content className="mb-3 min-w-[420px]" aria-label="物流配置" aria-busy={query.isPending}>
              <Table.Header>
                <Table.Column isRowHeader>款式编码</Table.Column>
                <Table.Column>运费模板名称</Table.Column>
                <Table.Column className={actions}>操作</Table.Column>
              </Table.Header>
              <Table.Body renderEmptyState={() => query.error ? `没有读到运营配置：${query.error.message}`
                : query.isPending ? '正在读取物流配置…' : '没有物流配置'}>
                {logistics.map((row, index) => <Table.Row key={index} id={index} textValue={row.style_code || '新增物流配置'}>
                  {(['style_code', 'freight_template_name'] as const).map(field => {
                    const label = field === 'style_code' ? '款式编码' : '运费模板名称'
                    return <Table.Cell key={field} focusMode="child"><Input className={cellInput} {...tableControlProps}
                      aria-label={label} placeholder={`输入${label}`} disabled={disabled} value={row[field]}
                      autoFocus={!row.style_code && field === 'style_code'}
                      onChange={event => edit({ logistics_profiles: logistics.map(item => item === row
                        ? { ...row, [field]: event.target.value } : item) })} /></Table.Cell>
                  })}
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
            <h2 className="m-0">数量报价</h2>
            <div className="flex flex-wrap items-center gap-3"><span className="sub">款式编码 · 起订量 · 单价</span>
              <Button className="btn ghost" isDisabled={disabled} onPress={() => edit({
                pricing_rules: [...pricing, { style_code: '', begin_amount: '', unit_price: '' }],
              })}>新增</Button>
            </div>
          </Card.Header>
          <Table>
            <Table.Content className="mb-3 min-w-[420px]" aria-label="数量报价" aria-busy={query.isPending}>
              <Table.Header>
                <Table.Column isRowHeader>款式编码</Table.Column>
                <Table.Column>起订量</Table.Column>
                <Table.Column>单价</Table.Column>
                <Table.Column className={actions}>操作</Table.Column>
              </Table.Header>
              <Table.Body renderEmptyState={() => query.error ? '没有读到运营配置'
                : query.isPending ? '正在读取数量报价…' : '没有数量报价'}>
                {pricing.map((row, index) => <Table.Row key={index} id={index} textValue={row.style_code || '新增数量报价'}>
                  {(['style_code', 'begin_amount', 'unit_price'] as const).map(field => {
                    const label = { style_code: '款式编码', begin_amount: '起订量', unit_price: '单价' }[field]
                    const step = { style_code: undefined, begin_amount: 1, unit_price: 0.0001 }[field]
                    return <Table.Cell key={field} focusMode="child"><Input className={cellInput} {...tableControlProps}
                      aria-label={label} placeholder={`输入${label}`} type={field === 'style_code' ? 'text' : 'number'}
                      min={step} step={step}
                      disabled={disabled} value={row[field]} autoFocus={!row.style_code && field === 'style_code'}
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
      {!!missing.length && <p className="note">{missing.join('、')}在物流配置里有，数量报价里没有对应行。页面按接口返回的原样列出，不补单价。</p>}
    </Form>
  </Page>
}
