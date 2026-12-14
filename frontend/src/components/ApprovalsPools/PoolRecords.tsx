import { useState } from 'react'
import { Copy, Database, Pencil, Trash2 } from 'lucide-react'
import { t } from '../../locale'
import type { DataPoolItem } from '../../types'
import { OpsDialog } from '../Operations'

const states = { available: t('可用','Available'), consumed: t('已使用','Consumed') }

function keysOf(value: unknown) {
  return value && typeof value === 'object' && !Array.isArray(value) ? Object.keys(value) : []
}

function sharedFields(items: DataPoolItem[]) {
  const keys = keysOf(items[0]?.value)
  if (!keys.length || keys.length > 4 || keys.some(key => !key.trim())) return []
  return items.every(item => keysOf(item.value).length === keys.length
    && keys.every(key => Object.prototype.hasOwnProperty.call(item.value, key))) ? keys : []
}

type TableProps = {
  rows: DataPoolItem[]
  busy: boolean
  selected: string[]
  select: (ids: string[]) => void
  inspect: (item: DataPoolItem) => void
  copy: (items: DataPoolItem[]) => void
  remove: (items: DataPoolItem[]) => void
}

export function PoolRecords({ rows, busy, selected, select, inspect, copy, remove }: TableProps) {
  const fields = sharedFields(rows)
  const used = rows.some(i => i.status === 'consumed')
  const all = rows.every(i => selected.includes(i.id))
  const label = t('复制','Copy')
  const columns = { gridTemplateColumns: 'repeat(' + fields.length + ', minmax(0,1fr))' }
  return <table className="pool-table">
    <thead><tr>
      <th><input type="checkbox" ref={el => { if (el) el.indeterminate = !!selected.length && !all }}
        aria-label={t('选择本页','Select page')} checked={all} onChange={() => select(all ? [] : rows.map(i => i.id))}/></th>
      <th>#</th>
      <th>
        {!!fields.length && <div className="record-fields" style={columns}>
          {fields.map(key => <span className="truncate" key={key} title={key}>{key}</span>)}
        </div>}
        <span className="raw-cell">{t('数据内容','Content')}</span>
      </th>
      <th>{t('状态','Status')}</th>
      {used && <th className="used-cell">{t('取用时间 / 运行 ID','Used / Run ID')}</th>}
      <th>{t('操作','Actions')}</th>
    </tr></thead>
    <tbody>{rows.map(item => <tr key={item.id} data-checked={selected.includes(item.id)}>
      <td><input type="checkbox" aria-label={t('选择记录 ','Select record ') + item.seq} checked={selected.includes(item.id)}
        onChange={e => select(e.target.checked ? [...selected, item.id] : selected.filter(k => k !== item.id))}/></td>
      <td>{item.seq}</td>
      <td><button className="cell-value" title={item.status === 'available' ? t('查看或编辑记录','View or edit record') : t('查看记录','View record')}
        onClick={() => inspect(item)}>
        {!!fields.length && <span className="record-fields" style={columns}>
          {fields.map(key => <span className="truncate" key={key} data-field={key}>
            {typeof item.value[key] === 'string' ? item.value[key] || '—' : JSON.stringify(item.value[key])}
          </span>)}
        </span>}
        <pre className="raw-cell">{item.raw_text}</pre>
      </button></td>
      <td><span className={'badge ' + (item.status === 'available' ? 'ok' : '')}>{states[item.status]}</span></td>
      {used && <td className="used-cell"><small>{item.consumed_at || '—'}</small>
        <small className="truncate block" title={item.consumed_by_run_id || ''}>{item.consumed_by_run_id}</small>
      </td>}
      <td>
        <button className="ghost icon-btn" title={label} aria-label={label + ' ' + item.seq} onClick={() => copy([item])}><Copy/></button>
        <button disabled={busy} className="ghost icon-btn danger" aria-label={t('删除记录 ', 'Delete record ') + item.seq}
          title={t('删除记录','Delete record')} onClick={() => remove([item])}><Trash2/></button>
      </td>
    </tr>)}</tbody>
  </table>
}

export function RecordDialog({ record, busy, close, copy, save }: {
  record: DataPoolItem
  busy: boolean
  close: () => void
  copy: () => void
  save: (value: unknown) => void
}) {
  const [editing, edit] = useState(false)
  const [error, report] = useState('')
  const text = typeof record.value === 'string'
  const initial = text ? record.raw_text : JSON.stringify(record.value, null, 2)
  const [source, setSource] = useState<string>(initial)
  const keys = keysOf(record.value)
  const fields = !!keys.length && keys.every(key => typeof record.value[key] === 'string')
  const [values, setValues] = useState<Record<string,string>>(fields ? record.value : {})
  function submit() {
    let value: unknown
    try {
      value = fields ? values : text ? source : JSON.parse(source)
    } catch {
      report(t('请检查 JSON 格式。','Check the JSON syntax.'))
      return
    }
    if (value == null || (typeof value === 'string' && !value.trim())) {
      report(t('记录不能为空。','Enter a non-empty value.'))
      return
    }
    report('')
    save(value)
  }
  return <OpsDialog title={t('数据详情','Record') + ' #' + record.seq} icon={Database} busy={busy} close={close}>
    <div className="ops-body stack scroll">
      <small>{states[record.status]} · {record.created_at}</small>
      {record.consumed_at && <p>{record.consumed_at} · {record.consumed_by_run_id}</p>}
      {fields ? keys.map(key => <label key={key} className="field">{key}
        <textarea rows={values[key].includes('\n') ? 3 : 1} readOnly={!editing} value={values[key]}
          onChange={e => setValues({ ...values, [key]: e.target.value })}/>
      </label>) : editing ? <label className="field">{text ? t('数据内容','Content') : 'JSON'}
        <textarea className="font-mono" rows={8} value={source} onChange={e => setSource(e.target.value)}/>
      </label> : <pre className="code-block">{initial}</pre>}
      {error && <p role="alert" className="note bad">{error}</p>}
    </div>
    <div className="ops-bottom tools justify-end">
      {editing ? <>
        <button disabled={busy} onClick={() => {
          edit(false)
          setSource(initial)
          if (fields) setValues(record.value)
          report('')
        }}>{t('取消','Cancel')}</button>
        <button className="primary" disabled={busy} onClick={submit}>{t('保存修改','Save changes')}</button>
      </> : <>
        <button onClick={copy}><Copy/>{t('复制','Copy')}</button>
        {record.status === 'available' && <button className="primary" disabled={busy} onClick={() => edit(true)}>
          <Pencil/>{t('编辑记录','Edit record')}
        </button>}
      </>}
    </div>
  </OpsDialog>
}
