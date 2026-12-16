import { createContext, useContext, useEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { Button, ListBox, Select } from '@heroui/react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useLocation, useNavigate } from 'react-router'
import { api, ApiError, json } from './api'
import { shopScope } from './shopScope'
import { UnsavedForms, useUnsavedChanges } from './useUnsavedChanges'

type ListingShop = {
  shop_id: string
  shop_name: string
  auto_receive: boolean
  has_source: boolean
  account_bound: boolean
  member_id: string
  is_active: boolean
  has_feishu_app_secret: boolean
}

type ShopDetail = ListingShop & {
  uses_shared_app: boolean
  feishu_app_id: string
  feishu_table_id: string
  feishu_ready_field: string
}
type Directory = { shops: ListingShop[]; intake_enabled: boolean; legacy?: boolean }
type ShopScope = ReturnType<typeof shopScope> & {
  shops: ListingShop[]
  intakeEnabled: boolean
  shop?: ListingShop
  shopId: string
  legacy: boolean
  switchShop: (shopId: string) => void
}

const Context = createContext<ShopScope | null>(null)
const STORAGE_KEY = '1688:listing-shop'
const directoryPath = '/api/v2/listing-shops'
const legacyShop: ListingShop = {
  shop_id: 'jumiao', shop_name: '巨妙', auto_receive: false, has_source: false,
  account_bound: false, member_id: '', is_active: true, has_feishu_app_secret: false,
}

export function useShopScope() {
  const value = useContext(Context)
  if (!value) throw new Error('店铺上下文尚未初始化')
  return value
}

export function ListingShopProvider({ children }: { children: ReactNode }) {
  const location = useLocation()
  const navigate = useNavigate()
  const client = useQueryClient()
  const query = useQuery<Directory>({
    queryKey: ['listing-shops'],
    queryFn: async () => {
      try {
        return await api<Directory>(directoryPath)
      } catch (error) {
        if (error instanceof ApiError && error.status === 404) {
          return { shops: [legacyShop], intake_enabled: false, legacy: true }
        }
        throw error
      }
    },
  })
  const shops = query.data?.shops ?? []
  const params = new URLSearchParams(location.search)
  const explicit = params.get('shop_id')
  const remembered = localStorage.getItem(STORAGE_KEY)
  const defaultShop = shops.find(item => item.shop_id === remembered) ?? shops.find(item => item.shop_id === 'jumiao') ?? shops[0]
  const shopId = explicit ?? defaultShop?.shop_id ?? ''
  const shop = shops.find(item => item.shop_id === shopId)
  const legacy = query.data?.legacy ?? false
  const requests = useMemo(() => shopScope(legacy ? '' : shopId), [legacy, shopId])

  useEffect(() => {
    if (!shop || legacy) return
    localStorage.setItem(STORAGE_KEY, shopId)
    if (!explicit) {
      const next = new URLSearchParams(location.search)
      next.set('shop_id', shopId)
      void navigate(`${location.pathname}?${next}`, { replace: true })
    }
  }, [explicit, legacy, location.pathname, location.search, navigate, shop, shopId])

  useEffect(() => () => client.removeQueries({ queryKey: requests.shopQueryKey() }), [client, requests])

  function switchShop(nextShopId: string) {
    const next = new URLSearchParams()
    const filter = params.get('filter')
    if (filter) next.set('filter', filter)
    if (!legacy) next.set('shop_id', nextShopId)
    const target = location.pathname === '/06-operations.html' ? location.pathname : '/01-tasks.html'
    void navigate(`${target}${next.size ? `?${next}` : ''}`)
  }

  if (query.isPending) return <section className="shop-message" role="status">正在读取店铺清单…</section>
  if (query.error) return <section className="shop-message text-fail" role="alert">
    店铺清单读取失败：{query.error.message}
    <Button className="btn ghost ml-3" onPress={() => void query.refetch()}>重新读取</Button>
  </section>
  const value = { ...requests, shops, intakeEnabled: query.data.intake_enabled, shop, shopId, legacy, switchShop }
  return <Context.Provider key={shopId} value={value}>
    {shop?.is_active ? children : <section className="shop-message">
      <h1>{shop ? `${shop.shop_name}已停用` : shops.length ? '请选择有效店铺' : '请先添加店铺'}</h1>
      <p className="lead mb-4">{shop ? '请切换店铺，或在店铺管理中重新启用。' : '添加或选择上架店铺后再查看业务数据。'}</p>
      {legacy ? <Button className="btn" onPress={() => switchShop(legacyShop.shop_id)}>返回巨妙</Button> : <ListingShopControl />}
    </section>}
  </Context.Provider>
}

type Draft = Partial<ShopDetail & { feishu_app_secret: string; feishu_base_token: string }>

function ShopSettings({ close }: { close: () => void }) {
  const { shop, shops, intakeEnabled } = useShopScope()
  const forms = useContext(UnsavedForms)
  const client = useQueryClient()
  const dialog = useRef<HTMLDialogElement>(null)
  const [adding, setAdding] = useState(!shop)
  const [changes, setChanges] = useState<Draft>({})
  const [feedback, setFeedback] = useState('')
  const detail = useQuery({
    queryKey: ['listing-shops', shop?.shop_id], enabled: !adding,
    refetchOnWindowFocus: true,
    queryFn: () => api<ShopDetail>(`${directoryPath}/${shop!.shop_id}`),
  })
  const original: Draft = adding ? {} : detail.data ?? {}
  const draft = { ...original, ...changes }
  const dirty = Object.keys(changes).length > 0
  useUnsavedChanges(dirty)
  useEffect(() => { dialog.current!.showModal() }, [])

  const save = useMutation({
    mutationFn: (body: Draft) => adding
      ? api<ShopDetail>(directoryPath, json('POST', body))
      : api<ShopDetail>(`${directoryPath}/${shop!.shop_id}`, json('PATCH', body)),
    onSuccess: saved => {
      client.setQueryData(['listing-shops', saved.shop_id], saved)
      client.setQueryData<Directory>(['listing-shops'], previous => previous && ({
        ...previous,
        shops: adding ? [...previous.shops, saved] : previous.shops.map(item => item.shop_id === saved.shop_id ? saved : item),
      }))
      setChanges({})
      setFeedback(adding ? `已添加${saved.shop_name}，自动接收默认暂停。` : '店铺设置已保存')
    },
  })

  const busy = save.isPending || (!adding && (!detail.data || detail.isError || detail.isFetching))
  const id = draft.shop_id?.trim() ?? ''
  const duplicate = adding && shops.some(item => item.shop_id === id)
  const appId = draft.feishu_app_id?.trim() ?? ''
  const newSecret = draft.feishu_app_secret?.trim()
  const appError = !appId && newSecret ? '填写密钥时，请同时填写飞书应用 ID。'
    : appId && appId !== original.feishu_app_id && !newSecret ? '请同时填写该飞书应用的新密钥。' : ''
  const valid = !!draft.shop_name?.trim() && !appError && (!adding || (
    /^[a-z][a-z0-9_-]{0,47}$/.test(id) && !duplicate && draft.feishu_base_token?.trim() && draft.feishu_table_id?.trim()
  ))

  function edit(key: keyof Draft, value: string | boolean) {
    const normalized = key === 'feishu_app_id' && typeof value === 'string' ? value.trim() : value
    const next = { ...changes, [key]: normalized }
    if (normalized === (original[key] ?? '')) delete next[key]
    setChanges(next)
    setFeedback('')
    save.reset()
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy || !dirty || !valid) return
    if (changes.is_active === false && forms.size > 1 && !window.confirm('停用店铺会丢弃工作台未保存的修改，确定继续吗？')) return
    const entries = Object.entries(changes).map(([key, value]) => [key, typeof value === 'string' ? value.trim() : value])
    const body: Draft = Object.fromEntries(entries.filter(([key, value]) => value !== '' || key === 'feishu_app_id'))
    if (original.uses_shared_app && newSecret) body.feishu_app_id = appId
    save.mutate(body)
  }

  function discard() {
    return !save.isPending && (!dirty || window.confirm('还没有保存店铺设置，确定放弃修改吗？'))
  }

  return <dialog ref={dialog} className="shop-dialog panel" aria-label="店铺管理"
    onCancel={event => { event.preventDefault(); if (discard()) close() }}>
    <div className="flex items-center justify-between gap-2">
      <h2 className="m-0">店铺管理</h2>
      <Button className="chip" isDisabled={save.isPending} onPress={() => { if (discard()) close() }}>关闭</Button>
    </div>
    {shop && <div className="my-4 flex gap-2">
      {[false, true].map(create => <button key={String(create)} className="chip" aria-pressed={adding === create}
        disabled={save.isPending} onClick={() => {
          if (adding === create || !discard()) return
          setAdding(create); setChanges({}); setFeedback(''); save.reset()
        }}>{create ? '添加店铺' : '当前店铺'}</button>)}
    </div>}
    <form className="shop-form" aria-label={adding ? '添加店铺' : '编辑店铺'} onSubmit={submit}>
      {!adding && detail.error && <p role="alert" className="text-fail">店铺设置读取失败：{detail.error.message}</p>}
      {adding ? <label className="shop-field">店铺编号
        <input value={id} maxLength={48} disabled={busy} onChange={event => edit('shop_id', event.target.value)} placeholder="例如 shop_two" />
        <span className="shop-help">{duplicate ? '该编号已被使用。' : '以小写字母开头，可使用小写字母、数字、下划线和短横线，保存后不可修改。'}</span>
      </label> : detail.isFetching ? <p className="shop-help">正在读取店铺设置…</p>
        : detail.data && <p className="shop-help">编号 {detail.data.shop_id} · 飞书{detail.data.has_source ? '已配置' : '未配置完整'} · 1688 {detail.data.account_bound ? `已关联 ${detail.data.member_id}` : '未关联'}</p>}
      <label className="shop-field">店铺名称
        <input value={draft.shop_name ?? ''} maxLength={80} disabled={busy} onChange={event => edit('shop_name', event.target.value)} />
      </label>
      <div className="shop-fields">
        <label className="shop-field">飞书多维表格 Base Token
          <input type="password" value={draft.feishu_base_token ?? ''} disabled={busy} autoComplete="new-password"
            placeholder={adding ? '必填' : '留空保持不变'} onChange={event => edit('feishu_base_token', event.target.value)} />
        </label>
        <label className="shop-field">飞书数据表 ID
          <input value={draft.feishu_table_id ?? ''} disabled={busy} autoComplete="off" placeholder="例如 tbl…"
            onChange={event => edit('feishu_table_id', event.target.value)} />
        </label>
      </div>
      <label className="shop-field">已接收复选框列名
        <input value={draft.feishu_ready_field ?? ''} disabled={busy} placeholder="复选框" onChange={event => edit('feishu_ready_field', event.target.value)} />
        <span className="shop-help">新增商品时请勿勾选该列，后台创建任务后会自动勾选。</span>
      </label>
      <div className="shop-fields">
        <label className="shop-field">飞书应用 ID
          <input value={draft.feishu_app_id ?? ''} disabled={busy} autoComplete="off" onChange={event => edit('feishu_app_id', event.target.value)} />
        </label>
        <label className="shop-field">飞书应用密钥
          <input type="password" value={draft.feishu_app_secret ?? ''} disabled={busy} autoComplete="new-password"
            placeholder={adding ? '' : '留空保持不变'} onChange={event => edit('feishu_app_secret', event.target.value)} />
        </label>
      </div>
      {appError && <p role="alert" className="m-0 text-fail">{appError}</p>}
      <p className="shop-help">{adding ? '共用本机飞书应用时，应用 ID 和密钥都留空。使用独立应用时请同时填写两项。新店默认暂停自动接收。'
        : detail.data && (original.uses_shared_app ? '当前共用本机飞书应用。填写密钥后将改为本店独立配置。'
          : '当前使用本店独立配置。清空应用 ID 并留空密钥，可恢复共用本机飞书应用。')}</p>
      {!adding && <>
        <div className="flex flex-wrap gap-5">
          <label className="shop-toggle"><input type="checkbox" checked={!!draft.is_active} disabled={busy}
            onChange={event => edit('is_active', event.target.checked)} />启用店铺</label>
          <label className="shop-toggle"><input type="checkbox" checked={!!draft.auto_receive}
            disabled={busy || (!draft.auto_receive && (!draft.is_active || !intakeEnabled || !original.has_source || !original.account_bound))}
            onChange={event => edit('auto_receive', event.target.checked)} />自动接收商品</label>
        </div>
        {!intakeEnabled ? <p className="shop-help">本机飞书接收服务已暂停，所有店铺都不会自动接收。</p>
          : !draft.is_active ? <p className="shop-help">停用期间不会自动接收商品。</p>
          : (!original.has_source || !original.account_bound) && <p className="shop-help">请先保存完整飞书配置并关联 1688 账号，再开启自动接收。</p>}
      </>}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <span className={`min-w-0 flex-1 ${save.error ? 'text-fail' : 'text-ok'}`} role="status">{save.error?.message ?? feedback}</span>
        <Button className="btn" type="submit" isDisabled={busy || !dirty || !valid}>
          {save.isPending ? '正在保存…' : adding ? '确认添加' : '保存店铺设置'}
        </Button>
      </div>
    </form>
  </dialog>
}

export function ListingShopControl() {
  const { shops, shop, shopId, legacy, switchShop } = useShopScope()
  const [open, setOpen] = useState(false)
  if (legacy) return <span className="text-[13px] text-muted">{legacyShop.shop_name}</span>
  return <div className="flex items-center gap-2">
    <Select aria-label="当前店铺" placeholder="选择店铺" value={shop ? shopId : null} isDisabled={!shops.length}
      onChange={key => { if (key != null) switchShop(String(key)) }}>
      <Select.Trigger className="shop-select flex items-center gap-2">
        <Select.Value className="truncate">{({ selectedText, defaultChildren }) => selectedText || defaultChildren}</Select.Value>
        <Select.Indicator className="size-3.5 shrink-0" />
      </Select.Trigger>
      <Select.Popover placement="bottom start" shouldFlip={false} offset={6}
        className="min-w-[max(112px,var(--trigger-width))] max-w-[min(280px,calc(100vw-24px))] overflow-auto rounded-[10px] border border-solid border-line bg-white p-1 shadow-panel">
        <ListBox className="outline-none">
          {shops.map(item => {
            const name = item.is_active ? item.shop_name : `${item.shop_name}（已停用）`
            return <ListBox.Item key={item.shop_id} id={item.shop_id} textValue={name}
              className="flex cursor-pointer items-center justify-between gap-3 rounded-md px-2.5 py-2 text-[13px] text-ink outline-none data-hovered:bg-soft data-focused:bg-canvas data-selected:font-semibold">
              <span className="break-normal wrap-anywhere">{name}</span>
              <ListBox.ItemIndicator className="size-3.5 shrink-0" />
            </ListBox.Item>
          })}
        </ListBox>
      </Select.Popover>
    </Select>
    <Button className="chip shrink-0" aria-haspopup="dialog" onPress={() => setOpen(true)}>店铺管理</Button>
    {open && <ShopSettings close={() => setOpen(false)} />}
  </div>
}
