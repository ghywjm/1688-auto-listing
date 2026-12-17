import { useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { json, reviewUnit, taskPath, type Review } from '../api'
import AttributeEditor from '../review/AttributeEditor'
import { useShopScope } from '../shops'

type Peer = {
  rank: number; title: string; url: string | null; sales: string | null
  category: string | null; path: string | null; reason: string | null
}
type Leaf = { category_id: number; name: string; is_leaf: boolean }

export default function AttributeRecovery({ taskId, initial, reason, remaining, busy, error, onClose, onSubmit }: {
  taskId: string; initial: Review; reason: string; remaining: number; busy: boolean; error: Error | null
  onClose: () => void; onSubmit: (choice?: { category_id: number; expected_revision: number }) => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const { api, shopQueryKey } = useShopScope()
  const client = useQueryClient()
  const path = `${taskPath(taskId)}/review`
  const [review, setReview] = useState(initial)
  const [mode, setMode] = useState(remaining ? 'retry' : 'manual')
  const [keyword, setKeyword] = useState('')
  const [leaf, setLeaf] = useState<Leaf>()
  const [dirty, setDirty] = useState(false)
  const category = review.product.category
  const id = category?.category_id ?? review.input_context?.category_id
  const peerId = review.candidates.attributes?.peer_task_id
  const peers = useQuery({
    queryKey: shopQueryKey('review-peers', taskId, peerId),
    queryFn: () => api<Peer[]>(`${path}/peers`), enabled: !!peerId, retry: false,
  })
  const counts = new Map<string, number>()
  for (const row of peers.data ?? []) {
    const name = row.category || '类目未记录'
    counts.set(name, (counts.get(name) ?? 0) + 1)
  }
  const search = useMutation({
    mutationFn: (query: string) => api<Leaf[]>(`${path}/categories?keyword=${encodeURIComponent(query)}`),
  })
  function saved(updated: Review) {
    setReview(updated)
    client.setQueryData(shopQueryKey('review', taskId), updated)
  }
  const form = useMutation({
    mutationFn: (categoryId?: number) => api<Review>(`${path}/${categoryId ? 'category' : 'input-category'}`,
      json('POST', { expected_revision: review.revision, category_id: categoryId })),
    onSuccess: updated => {
      saved(updated)
      setMode('manual')
      setLeaf(undefined)
    },
  })
  const locked = busy || form.isPending
  function close() {
    if (!locked && (!dirty || window.confirm('属性尚未保存，确认放弃修改？'))) onClose()
  }
  useEffect(() => {
    const node = dialog.current!
    node.showModal()
    return () => node.close()
  }, [])
  return <dialog ref={dialog} aria-labelledby="recovery-title" onCancel={event => { event.preventDefault(); close() }}
    className="m-auto max-h-[88dvh] w-[min(680px,94vw)] overflow-y-auto rounded-2xl border-0 bg-white p-0 text-[14px] leading-relaxed text-ink shadow-xl backdrop:bg-black/35">
    <header className="sticky top-0 z-10 flex items-center justify-between border-0 border-b border-solid border-line bg-white px-5 py-3">
      <h2 id="recovery-title" className="text-lg font-semibold">恢复属性</h2>
      <button className="btn ghost" disabled={locked} onClick={close}>关闭</button>
    </header>
    <div className="grid gap-4 p-5">
      <div><b>当前类目 · {category?.name || review.input_context?.category_intent || '尚未确定'}{id && `（${id}）`}</b>
        {reason && <p className="mt-1 wrap-anywhere text-amber-800">{reason}</p>}
      </div>
      {peerId && <section aria-label="本次同行记录" className="rounded-xl border border-solid border-line p-3">
        <b>本次图搜{peers.data && ` · ${peers.data.length} 条`}</b>
        {peers.isPending ? <p className="hint">正在读取同行记录…</p> : peers.error ?
          <p className="hint">{peers.error.message}，仍可继续处理属性。</p> : !peers.data.length ?
          <p className="hint">本次没有可展示的同行记录。</p> : <>
          <div className="my-2 flex flex-wrap gap-2">{[...counts].sort((a, b) => b[1] - a[1]).map(([name, count]) =>
            <span className="rounded-lg bg-slate-100 px-2 py-1 text-xs" key={name}>{name} · {count}</span>)}</div>
          <details><summary className="cursor-pointer text-[13px]">查看商品链接和销量</summary>
            <ol className="m-0 max-h-56 list-none overflow-auto p-0">{peers.data.map(row =>
              <li key={row.rank} className="mt-2 text-[13px]">
                {row.rank}. {row.url ? <a href={row.url} target="_blank" rel="noreferrer" className="underline">{row.title}</a> : row.title}
                <div className="text-muted">{row.path || row.category || '类目未记录'} · {row.sales || '销量未记录'}</div>
              </li>)}</ol>
          </details>
        </>}
      </section>}
      <div><div className="actions" role="group" aria-label="恢复方式">
        {Object.entries({ retry: '原类目恢复', replace: '更换类目', manual: '手动填写' }).map(([key, label]) =>
          <button key={key} aria-pressed={mode === key} className={mode === key ? 'btn' : 'btn ghost'}
            disabled={locked || dirty || (!remaining && key === 'retry')} onClick={() => { form.reset(); setMode(key) }}>{label}</button>)}
      </div><p className="hint mt-2">人工重试剩余 {remaining} 次。手动填写不消耗次数。</p></div>
      {mode === 'manual' ? <section>
        <b>当前类目的官方表单</b>
        {Object.keys(review.product.attributes ?? {}).length || Object.keys(review.product.sale_properties ?? {}).length || reviewUnit(review) || review.category_resolution?.status === 'ready' ?
          <AttributeEditor key={id} review={review} path={path} api={api} disabled={locked} onSaved={saved} onDirty={setDirty} /> :
          <div className="mt-2"><button className="btn ghost" disabled={locked} onClick={() => form.mutate(undefined)}>
            {form.isPending ? '正在读取…' : '读取官方表单'}</button>
            {form.error && <p role="alert">{form.error.message}</p>}
            {review.category_resolution?.status === 'error' && <p role="alert">{review.category_resolution.message}</p>}
          </div>}
      </section> : <>
        {mode === 'replace' && <form onSubmit={event => {
          event.preventDefault()
          if (keyword.trim()) { setLeaf(undefined); search.mutate(keyword.trim()) }
        }}>
          <label htmlFor="category-query" className="font-semibold">搜索 1688 叶子类目</label>
          <div className="mt-2 flex gap-2"><input id="category-query" placeholder="输入类目关键词" value={keyword}
            className="min-w-0 flex-1 rounded-xl border border-solid border-line px-3" disabled={locked || search.isPending}
            onChange={event => { setKeyword(event.target.value); setLeaf(undefined); search.reset() }} />
            <button className="btn ghost" type="submit" disabled={locked || !keyword.trim() || search.isPending}>{search.isPending ? '搜索中…' : '搜索'}</button></div>
          {search.error && <p role="alert">{search.error.message}</p>}
          {search.data && !search.data.some(item => item.is_leaf && item.category_id !== id) && <p className="hint">没有其他可选叶子类目，请换个关键词。</p>}
          <div className="mt-2 grid max-h-48 gap-2 overflow-auto">{search.data?.filter(item => item.is_leaf).map(item =>
            <label key={item.category_id} className="flex items-center gap-2">
              <input type="radio" name="leaf" checked={leaf?.category_id === item.category_id}
                disabled={locked || id === item.category_id} onChange={() => setLeaf(item)} />
              {item.name}（{item.category_id}）{item.category_id === id && ' · 当前类目'}
            </label>)}</div>
        </form>}
        {!remaining ? <>
          <p className="hint">重试次数已用完。确认后直接切换到新类目的官方表单，清空旧属性、销售规格值和定制选项，需手动补填。不会重新采集同行。</p>
          {form.error && <p role="alert">{form.error.message}</p>}
          <div className="flex justify-end"><button className="btn" disabled={locked || !leaf}
            onClick={() => leaf && form.mutate(leaf.category_id)}>{form.isPending ? '正在读取…' : '确认切换类目并手填'}</button></div>
        </> : <><p className="hint">{mode === 'replace' ? '按新类目重新采集同行并读取官方表单。' : '从原类目的失败步骤继续。'}
          结果会进入「商品资料」，点「采用属性候选」后才会替换。保留已有标题、图片、视频和人工报价。</p>
        {error && <p role="alert" className="text-red-700">{error.message}</p>}
        <div className="flex justify-end"><button className="btn" disabled={busy || !remaining || (mode === 'replace' && !leaf)}
          onClick={() => onSubmit(mode === 'replace' && leaf ? { category_id: leaf.category_id, expected_revision: review.revision } : undefined)}>
          {busy ? '正在提交…' : mode === 'replace' ? '确认换类目并重新采集' : '按原类目恢复'}</button></div></>}
      </>}
    </div>
  </dialog>
}
