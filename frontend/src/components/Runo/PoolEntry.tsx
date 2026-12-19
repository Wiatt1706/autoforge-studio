import { useRef, useState, type FormEvent } from 'react'
import { Plus } from 'lucide-react'
import { api } from '../../api/client'
import type { DataField, DataPool } from '../../types'
import { message } from './Resource'
import './poolEntry.css'

const supported = new Set(['text', 'number', 'boolean', 'json', 'select', 'multi_select'])
function options(field: DataField): string[] {
  const list = field.config?.options
  if (!Array.isArray(list)) return []
  return Array.from(new Set(list.map(o => typeof o === 'string' ? o : o?.label)
    .filter(label => typeof label === 'string' && label.trim())))
}

function EntryField({ field }: { field: DataField }) {
  const { id, name, field_type: type } = field
  const props = { name: id, 'aria-label': name, className: 'rn-field' }
  const labels = options(field)
  if (type === 'multi_select' && labels.length) return <fieldset className="rn-entry-options">
    <legend>{name}</legend>
    {labels.map(label => <label key={label}>
      <input type="checkbox" name={id} value={label}/>{label}
    </label>)}
  </fieldset>
  return <label>{name}
    {type === 'boolean' || (type === 'select' && labels.length)
      ? <select {...props}>
        <option value="">暂不填写</option>
        {type === 'boolean' ? <><option value="true">是</option><option value="false">否</option></>
          : labels.map(label => <option value={label} key={label}>{label}</option>)}
      </select>
      : type === 'json' || type === 'multi_select'
        ? <textarea {...props} rows={2} placeholder={type === 'json' ? '填写 JSON' : '多个选项用逗号或换行分隔'}/>
        : type === 'number' ? <input {...props} type="number" step="any" placeholder="填写数字"/>
        : <input {...props} type="text"/>}
  </label>
}

function checkedNumber(n: number) {
  if (!Number.isFinite(n) || (Number.isInteger(n) && !Number.isSafeInteger(n))) throw new Error()
  return n
}

function cellsFrom(fields: DataField[], data: FormData) {
  const cells: Record<string, unknown> = Object.create(null)
  const identifiers = new Set<string>()
  for (const field of fields) {
    const { id, name, field_key, field_type: type } = field
    // The API resolves IDs, keys and display names in schema order.
    const key = identifiers.has(field_key) ? id : field_key
    if (identifiers.has(key)) throw new Error('字段「' + name + '」标识重复，请先在工作台检查表结构。')
    identifiers.add(id).add(name).add(field_key)
    const raw = String(data.get(id) ?? '')
    if (!raw.trim()) continue
    if (type === 'number') {
      try { cells[key] = checkedNumber(Number(raw)) }
      catch { throw new Error('「' + name + '」不是有效数字或超出安全范围。') }
    } else if (type === 'json') {
      try {
        cells[key] = JSON.parse(raw, (_, v) => typeof v === 'number' ? checkedNumber(v) : v)
      } catch { throw new Error('请检查「' + name + '」的 JSON 格式和数字范围。') }
    } else if (type === 'boolean') {
      if (raw !== 'true' && raw !== 'false') throw new Error('请为「' + name + '」选择是或否。')
      cells[key] = raw === 'true'
    } else if (type === 'select' || type === 'multi_select') {
      const allowed = options(field)
      const values = allowed.length ? data.getAll(id).map(String)
        : type === 'select' ? [raw.trim()] : raw.split(/[，,\n]/).map(s => s.trim()).filter(Boolean)
      if (!values.length || (allowed.length && values.some(v => !allowed.includes(v)))) {
        throw new Error('请为「' + name + '」填写有效选项。')
      }
      cells[key] = type === 'select' ? values[0] : [...new Set(values)]
    } else cells[key] = raw
  }
  if (!Object.keys(cells).length) throw new Error('请至少填写一个字段。')
  return cells
}

export function PoolEntry({ pool, saved }: { pool: DataPool; saved: () => void }) {
  const [editing, edit] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const pending = useRef(false)
  const fields = pool.fields ?? []
  // Leave unstructured pools and tables needing link or credential pickers to Studio.
  if (!fields.length || fields.some(f => f.is_system || !supported.has(f.field_type))) return null
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (pending.current) return
    pending.current = true
    setError('')
    setBusy(true)
    try {
      const cells = cellsFrom(fields, new FormData(event.currentTarget))
      await api.createPoolRow(pool.id, cells)
    } catch (e) {
      setError(message(e))
      return
    } finally {
      pending.current = false
      setBusy(false)
    }
    edit(false)
    saved()
  }
  if (!editing) return <button type="button" onClick={() => { setError(''); edit(true) }}>
    <Plus/>添加记录
  </button>
  return <form className="rn-preview rn-entry" onSubmit={submit} onChange={() => setError('')} autoComplete="off">
    <fieldset disabled={busy}>
      <legend>添加记录</legend>
      {fields.map(f => <EntryField field={f} key={f.id}/>)}
      {error && <p role="alert">{error}</p>}
      <div className="rn-actions">
        <button type="button" onClick={() => edit(false)}>取消</button>
        <button type="submit" className="rn-primary">{busy ? '正在保存…' : '保存新记录'}</button>
      </div>
    </fieldset>
  </form>
}
