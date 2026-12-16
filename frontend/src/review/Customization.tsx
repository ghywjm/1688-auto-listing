import { useEffect, useState } from 'react'
import { Button, Card } from '@heroui/react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { json, type Review } from '../api'
import { useShopScope } from '../shops'

type Services = {
  snapshot_id: string
  services: { prop_id: number; name: string; type: string; values: { value_id: number; name: string }[] }[]
}

const limit = 4

export default function Customization({ review, disabled, path, api, onSaved, onPending }: {
  review: Review; disabled: boolean; path: string
  api: <T>(path: string, init?: RequestInit) => Promise<T>; onSaved: (value: Review) => void; onPending: (pending: boolean) => void
}) {
  const { shopQueryKey } = useShopScope()
  const category = review.product.category!
  const query = useQuery({
    queryKey: shopQueryKey('customization', review.task_id, category.category_id),
    queryFn: () => api<Services>(path + '/customization'),
  })
  const groups = query.data?.services ?? []
  type Selection = NonNullable<Review['product']['customization']>['selections']
  const [pending, setPending] = useState<Selection>()
  const selected = pending ?? review.product.customization?.selections ?? []
  const count = selected.reduce((sum, item) => sum + item.value_ids.length, 0)
  const stale = selected.some(item => item.value_ids.some(id =>
    !groups.some(group => group.prop_id === item.prop_id && group.values.some(v => v.value_id === id))))
  const save = useMutation({
    mutationFn: (selections: typeof selected) => api<Review>(path, json('PATCH', {
      expected_revision: review.revision,
      changes: { customization: {
        enabled: selections.length > 0, snapshot_id: query.data!.snapshot_id, selections,
      } },
    })),
    onSuccess: onSaved,
    onSettled: () => setPending(undefined),
  })
  useEffect(() => {
    onPending(!!pending)
    return () => onPending(false)
  }, [pending, onPending])
  function update(next: Selection) {
    setPending(next)
    save.mutate(next)
  }
  const busy = disabled || query.isFetching || !!pending
  return <Card className="panel mt-[18px] p-[22px]" role="region" aria-label="定制项">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <h2 className="m-0">定制项 <span className="hint tabular-nums">已选 {count} / {limit}</span></h2>
      <div className="flex gap-2">
        {count > 0 && query.data && <Button className="chip" isDisabled={busy} onPress={() => update([])}>清空选择</Button>}
        <Button className="chip" isDisabled={query.isFetching || save.isPending}
          onPress={() => void query.refetch()}>刷新可用定制项</Button>
      </div>
    </div>
    <p className="hint">按本店、当前类目选择，勾选后自动保存。清空定制项仍保留定制供货方式。</p>
    {query.isPending ? <p className="hint">正在查询…</p> : query.error
      ? <p role="alert" className="text-fail">{query.error.message}</p>
      : groups.length ? <>
        {stale && <p role="alert" className="text-fail">部分定制项已失效，请清空后重新选择。</p>}
        {groups.map(group => {
          const ids = selected.find(item => item.prop_id === group.prop_id)?.value_ids ?? []
          const single = group.type === 'radio'
          return <div key={group.prop_id} className="mt-3 flex flex-wrap items-baseline gap-2 text-[13px]" role="group" aria-label={group.name}>
            <b className="min-w-24">{group.name}{single && '（单选）'}</b>
            {group.values.map(value => {
              const checked = ids.includes(value.value_id)
              const full = count >= limit && !checked && !(single && ids.length)
              return <label key={value.value_id} className="flex items-center gap-2 rounded-lg bg-soft px-3 py-2 has-disabled:opacity-50">
                <input type="checkbox" className="accent-black" checked={checked} disabled={busy || full || stale}
                  onChange={() => {
                    const next = checked ? ids.filter(id => id !== value.value_id)
                      : single ? [value.value_id] : [...ids, value.value_id]
                    const others = selected.filter(item => item.prop_id !== group.prop_id)
                    update(next.length ? [...others, { prop_id: group.prop_id, value_ids: next }] : others)
                  }} />
                {value.name}
              </label>
            })}
          </div>
        })}
      </> : <p role="status" className="hint">当前开放接口没有返回本店、本类目的可选定制项。本次无需填写，不绑定服务。</p>}
    {save.error && <p role="alert" className="text-fail">{save.error.message}</p>}
  </Card>
}
