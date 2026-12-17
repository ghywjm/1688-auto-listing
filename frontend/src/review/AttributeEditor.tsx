import { useEffect, useState } from 'react'
import { useMutation } from '@tanstack/react-query'
import { json, reviewUnit, type Attributes, type Review } from '../api'

export default function AttributeEditor({ review, disabled, path, api, onSaved, onDirty }: {
  review: Review; disabled: boolean; path: string
  api: <T>(path: string, init?: RequestInit) => Promise<T>
  onSaved: (review: Review) => void; onDirty: (dirty: boolean) => void
}) {
  const [changes, setChanges] = useState<Attributes>({})
  const [specs, setSpecs] = useState<Record<string, (string | number | null)[]>>({})
  const skus = review.product.skus ?? []
  const columns = Object.entries(review.product.sale_properties ?? {})
  const specsChanged = Object.keys(specs).length > 0
  const [custom, setCustom] = useState<Review['product']['custom_attributes']>()
  const customRows = custom ?? review.product.custom_attributes ?? []
  const customChanged = custom !== undefined
  const [status, setStatus] = useState('')
  const unit = reviewUnit(review)
  const [editedUnit, setEditedUnit] = useState<string>()
  const unitValue = editedUnit ?? unit?.value ?? ''
  const unitChanged = !!unit && unitValue !== unit.value
  const attributesChanged = Object.keys(changes).length > 0
  const dirty = attributesChanged || unitChanged || customChanged || specsChanged
  const incomplete = customRows.some(row => !row.propName.trim() || !row.text.trim())
  const save = useMutation({
    mutationFn: () => api<Review>(path, json('PATCH', {
      expected_revision: review.revision, changes: {
        ...(specsChanged && { sku_specifications: specs }),
        ...(customChanged && { custom_attributes: customRows }),
        ...(attributesChanged && { attributes: { ...review.product.attributes, ...changes } }),
        ...(unitChanged && { trade: { ...review.product.trade, cbuUnit: { unit: unitValue.trim() } } }),
      },
    })),
    onSuccess: updated => {
      onSaved(updated)
      setChanges({})
      setSpecs({})
      setCustom(undefined)
      setEditedUnit(undefined)
      setStatus('属性已保存')
    },
  })
  useEffect(() => { onDirty(dirty || save.isPending) }, [dirty, save.isPending, onDirty])
  function update(id: string, value: Attributes[string]['value'], text: string) {
    setChanges(current => ({ ...current, [id]: { ...review.product.attributes[id], ...current[id], value, text } }))
  }
  const control = 'mt-2 w-full rounded-xl border border-solid border-line bg-white px-3 py-2 font-sans text-[13px] text-ink disabled:opacity-60'
  return <div className="mt-3" data-attribute-editor="">
    {unit && <div className="mt-2.5 rounded-[14px] border border-solid border-line px-3.5 py-3">
      <label htmlFor="attr-cbuUnit" className="text-[13px] font-semibold">计量单位
        {unit.required && <span className="ml-2 text-[12px] text-muted">必填</span>}
      </label>
      {unit.required && !unitValue.trim() && <p className="hint mt-1 text-red-700">尚未填写</p>}
      {unit.options.length ? <select id="attr-cbuUnit" className={control} value={unitValue}
        disabled={disabled || save.isPending} onChange={event => setEditedUnit(event.target.value)}>
        <option value="">请选择计量单位</option>
        {unit.value && !unit.options.includes(unit.value) && <option>{unit.value}</option>}
        {unit.options.map(option => <option key={option}>{option}</option>)}
      </select> : <input id="attr-cbuUnit" className={control} value={unitValue} placeholder="例如 个、件、套"
        disabled={disabled || save.isPending} onChange={event => setEditedUnit(event.target.value)} />}
    </div>}
    {Object.entries(review.product.attributes).map(([id, original]) => {
      const attr = changes[id] ?? original
      const options = attr.options ?? []
      const multiple = attr.ui_type === 'checkbox' || attr.ui_type === 'multiselect' || Array.isArray(attr.value)
      const values = Array.isArray(attr.value) ? attr.value : attr.value == null ? [] : [attr.value]
      const missing = attr.required && (!values.length || values.every(value => value === ''))
      const custom = values.filter(value => !options.some(option => option.value === value))
      const selected = options.findIndex(option => option.value === attr.value)
      const customSelected = attr.value != null && selected < 0
      return <div key={id} className="mt-2.5 rounded-[14px] border border-solid border-line px-3.5 py-3">
        <label htmlFor={`attr-${id}`} className="text-[13px] font-semibold">{attr.label}
          {attr.required && <span className="ml-2 text-[12px] text-muted">必填</span>}
        </label>
        {missing && <p className="hint mt-1 text-red-700">尚未填写</p>}
        {options.length > 0 && multiple ? <>
          <div id={`attr-${id}`} role="group" aria-label={attr.label} className="mt-2 grid max-h-44 gap-2 overflow-auto">
            {options.map((option, index) => <label key={index} className="flex items-center gap-2 text-[13px]">
              <input type="checkbox" checked={values.includes(option.value)} disabled={disabled || save.isPending ||
                (!values.includes(option.value) && !!attr.rules?.maxItems && values.length >= attr.rules.maxItems)}
                onChange={event => {
                  const next = event.target.checked ? [...values, option.value] : values.filter(value => value !== option.value)
                  update(id, next, next.map(value => options.find(option => option.value === value)?.text ?? String(value)).join(','))
                }} />{option.text}
            </label>)}
          </div>
          {attr.customizable && <input aria-label={`${attr.label}自定义值`} className={control}
            placeholder="自定义值，多个值用逗号分隔" value={custom.join(',')} disabled={disabled || save.isPending}
            onChange={event => {
              const next = [...values.filter(value => options.some(option => option.value === value)),
                ...event.target.value.split(/[,，]/).map(value => value.trim()).filter(Boolean)]
              update(id, next, next.map(value => options.find(option => option.value === value)?.text ?? String(value)).join(','))
            }} />}
        </> : options.length > 0 ? <>
          <select id={`attr-${id}`} className={control} value={customSelected ? 'custom' : selected < 0 ? '' : String(selected)}
            disabled={disabled || save.isPending} onChange={event => {
              const key = event.target.value
              const option = options[Number(key)]
              if (key === 'custom') update(id, '', '')
              else update(id, key === '' ? null : option.value, key === '' ? '' : option.text)
            }}>
            <option value="">请选择{attr.label}</option>
            {options.map((option, index) => <option key={index} value={index}>{option.text}</option>)}
            {attr.customizable && <option value="custom">自定义</option>}
          </select>
          {customSelected && <input aria-label={`${attr.label}自定义值`} className={control} value={String(attr.value ?? '')}
            disabled={disabled || save.isPending} maxLength={attr.rules?.maxLength}
            onChange={event => update(id, event.target.value, event.target.value)} />}
        </> : <input id={`attr-${id}`} className={control} value={String(attr.value ?? attr.text ?? '')}
          disabled={disabled || save.isPending} maxLength={attr.rules?.maxLength}
          onChange={event => update(id, event.target.value, event.target.value)} />}
      </div>
    })}
    {columns.length > 0 && skus.length > 0 && <section className="mt-4" aria-label="SKU 销售规格">
      <h3 className="text-[14px]">SKU 销售规格</h3>
      <p className="hint">按商品编码填写，每个 SKU 的规格组合需唯一。</p>
      <div className="max-h-80 overflow-auto">
        {skus.map((sku, index) => {
          const code = sku.sku_code || sku.combination_key
          return <div key={sku.combination_key} className="mt-2 rounded-xl border border-solid border-line p-3">
            <b className="break-all text-[13px]">{code}</b>
            <div className="mt-2 grid gap-3 sm:grid-cols-2">{columns.map(([name, prop]) => {
              const options = prop.options ?? []
              const value = specs[name] ? specs[name][index] : sku.sale_values?.[name]
              const selected = options.findIndex(item => item.value === value)
              const custom = selected < 0 && value != null
              const label = `${code} ${prop.label}`
              function edit(next: string | number | null) {
                const values = specs[name]?.slice() ?? skus.map(row => row.sale_values?.[name] ?? null)
                values[index] = next
                setSpecs({ ...specs, [name]: values })
              }
              return <div key={name} className="min-w-0 text-[13px]">
                {prop.label}{prop.required && <span className="ml-2 text-muted">必填</span>}
                {options.length > 0 && <select className={control} aria-label={label} disabled={disabled || save.isPending}
                  value={custom ? 'custom' : selected < 0 ? '' : selected} onChange={event => {
                    const key = event.target.value
                    edit(key === '' ? null : key === 'custom' ? '' : options[Number(key)].value)
                  }}>
                  <option value="">请选择{prop.label}</option>
                  {options.map((option, i) => <option key={i} value={i}>{option.text}</option>)}
                  {prop.customizable && <option value="custom">自定义</option>}
                </select>}
                {(!options.length || (prop.customizable && custom)) && <input className={control}
                  aria-label={options.length ? `${label}自定义值` : label} value={value ?? ''}
                  disabled={disabled || save.isPending} onChange={event => edit(event.target.value)} />}
              </div>
            })}</div>
          </div>
        })}
      </div>
    </section>}
    <section className="mt-4" aria-label="自定义产品属性">
      <h3 className="text-[14px]">自定义产品属性</h3>
      <p className="hint">最多 3 项，内容由运营填写。</p>
      {customRows.map((row, index) => <div key={index} className="mt-2 flex items-center gap-2">
        <input className={control} aria-label={'自定义属性名称' + (index + 1)} placeholder="属性名称"
          maxLength={10} value={row.propName} disabled={disabled || save.isPending}
          onChange={event => setCustom(customRows.map((item, i) => i === index ? { ...item, propName: event.target.value } : item))} />
        <input className={control} aria-label={'自定义属性值' + (index + 1)} placeholder="属性值"
          maxLength={50} value={row.text} disabled={disabled || save.isPending}
          onChange={event => setCustom(customRows.map((item, i) => i === index ? { ...item, text: event.target.value } : item))} />
        <button type="button" className="chip mt-2" disabled={disabled || save.isPending}
          onClick={() => setCustom(customRows.filter((_, i) => i !== index))}>删除</button>
      </div>)}
      <button type="button" className="chip mt-2" disabled={disabled || save.isPending || customRows.length >= 3}
        onClick={() => setCustom([...customRows, { propName: '', text: '' }])}>添加自定义属性</button>
    </section>
    <button type="button" className="btn ghost mt-3" disabled={disabled || !dirty || incomplete || save.isPending || (unitChanged && !unitValue.trim())}
      onClick={() => save.mutate()}>{save.isPending ? '正在保存属性…' : '保存属性'}</button>
    <p role="status" className="hint" data-attribute-edit-status="">{save.error ? `属性保存失败：${save.error.message}` : dirty ? '属性尚未保存' : status}</p>
  </div>
}
