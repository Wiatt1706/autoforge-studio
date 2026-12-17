import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import * as Popover from '@radix-ui/react-popover'
import { Check, Columns3, Copy, Database, Eye, KeyRound, Link2, Pencil, Plus, RotateCcw, Sigma, Trash2 } from 'lucide-react'
import { t } from '../../locale'
import type { DataField, DataFieldType, DataPool, DataPoolItem, DataView, PoolReviewDecision, SelectOption } from '../../types'
import { isPoolRowLocked, poolStates, reviewActions } from '../../utils/poolRows'
import { OpsDialog } from '../Operations'
import { FIELD_TYPE_META, LinkCellPicker, SecretPicker, optionToneClass } from './TableModals'

function keysOf(value: unknown) {
  return value && typeof value === 'object' && !Array.isArray(value) ? Object.keys(value) : []
}

function sharedFields(items: DataPoolItem[]) {
  const keys = keysOf(items[0]?.value)
  if (!keys.length || keys.length > 6 || keys.some(key => !key.trim())) return []
  return items.every(item => keysOf(item.value).length === keys.length
    && keys.every(key => Object.prototype.hasOwnProperty.call(item.value, key))) ? keys : []
}

type ColumnLayout = { widths: Record<string, number>; hidden: string[] }

type ColumnDef = { id: string; key: string; name: string; field?: DataField }

const COLUMN_LAYOUT_PREFIX = 'runfold.pool.columns.'

const DEFAULT_COLUMN_WIDTH: Record<DataFieldType, number> = {
  text: 200,
  number: 108,
  boolean: 96,
  select: 128,
  multi_select: 156,
  secret_ref: 148,
  link: 170,
  lookup: 150,
  rollup: 108,
  json: 210,
}

function readColumnLayout(poolId: string): ColumnLayout {
  try {
    const raw = localStorage.getItem(COLUMN_LAYOUT_PREFIX + poolId)
    if (raw) {
      const parsed = JSON.parse(raw) as Partial<ColumnLayout>
      return { widths: parsed.widths || {}, hidden: parsed.hidden || [] }
    }
  } catch { /* storage may be unavailable */ }
  return { widths: {}, hidden: [] }
}

function useElementWidth<T extends HTMLElement>() {
  const ref = useRef<T | null>(null)
  const [width, setWidth] = useState(0)
  useLayoutEffect(() => {
    const el = ref.current
    if (!el) return
    const update = () => setWidth(el.clientWidth)
    update()
    const observer = new ResizeObserver(update)
    observer.observe(el)
    return () => observer.disconnect()
  }, [])
  return [ref, width] as const
}

type TableProps = {
  pool: DataPool
  view?: DataView
  rows: DataPoolItem[]
  busy: boolean
  selected: string[]
  select: (ids: string[]) => void
  inspect: (item: DataPoolItem) => void
  copy: (items: DataPoolItem[]) => void
  remove: (items: DataPoolItem[]) => void
  onAddField: () => void
  onEditField: (field: DataField) => void
  onPatchRow: (itemId: string, patch: { cells?: Record<string, any>; status?: 'available' | 'consumed' }) => void
  onQuickAddRow?: () => void
}

function renderCellContent(item: DataPoolItem, field: DataField | undefined, fallbackKey: string) {
  const valObj = item.value && typeof item.value === 'object' && !Array.isArray(item.value) ? item.value : null
  if (!valObj) return '—'
  const key = field?.field_key || fallbackKey
  const rawVal = valObj[key]
  const resolved = item.resolved?.[key]

  if (field?.field_type === 'link') {
    const entries = Array.isArray(resolved) ? resolved : []
    if (!entries.length) return <span className="text-slate-400">—</span>
    return (
      <span className="inline-flex flex-wrap gap-1">
        {entries.slice(0, 2).map((e: any) => (
          <span key={e.id} className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-blue-50 text-blue-700 border border-blue-200 text-[11px] max-w-full truncate">
            <Link2 className="w-2.5 h-2.5 shrink-0" />
            <span className="truncate">{e.label}</span>
          </span>
        ))}
        {entries.length > 2 && <span className="text-[10px] text-slate-500">+{entries.length - 2}</span>}
      </span>
    )
  }

  if (field?.field_type === 'lookup') {
    const text = Array.isArray(resolved) ? resolved.filter(Boolean).join(', ') : resolved
    return text !== undefined && text !== null && text !== '' ? (
      <span className="inline-flex items-center gap-1 text-slate-700 truncate">
        <Eye className="w-3 h-3 text-slate-400 shrink-0" />
        <span className="truncate">{typeof text === 'object' ? JSON.stringify(text) : String(text)}</span>
      </span>
    ) : <span className="text-slate-400">—</span>
  }

  if (field?.field_type === 'rollup') {
    const text = resolved !== undefined && resolved !== null && resolved !== '' ? String(resolved) : '0'
    return (
      <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-violet-50 text-violet-700 text-[11px] font-mono">
        <Sigma className="w-2.5 h-2.5 shrink-0" />{text}
      </span>
    )
  }

  if (field?.field_type === 'secret_ref') {
    const skey = resolved?.key || rawVal
    return skey ? (
      <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-amber-50 text-amber-800 border border-amber-200 text-[11px]">
        <KeyRound className="w-2.5 h-2.5 shrink-0" />{String(skey)}
      </span>
    ) : <span className="text-slate-400">—</span>
  }

  if (field?.field_type === 'boolean') {
    return rawVal ? '✓' : '—'
  }

  if (field?.field_type === 'select' && rawVal) {
    const opt = ((field.config?.options || []) as SelectOption[]).find(o => o.label === String(rawVal))
    return (
      <span className={`inline-flex items-center px-1.5 py-0.5 rounded border text-[11px] font-medium truncate ${optionToneClass(opt?.color)}`}>
        {String(rawVal)}
      </span>
    )
  }

  if (field?.field_type === 'multi_select' && Array.isArray(rawVal) && rawVal.length) {
    return (
      <span className="inline-flex flex-wrap gap-1">
        {rawVal.slice(0, 2).map((tag: string) => (
          <span key={tag} className="inline-flex items-center px-1.5 py-0.5 rounded border text-[11px] bg-slate-100 text-slate-700 border-slate-200">
            {tag}
          </span>
        ))}
      </span>
    )
  }

  if (rawVal === undefined || rawVal === null || rawVal === '') return '—'
  return typeof rawVal === 'string' ? rawVal : JSON.stringify(rawVal)
}

export function PoolRecords({
  pool, view, rows, busy, selected, select, inspect, copy, remove,
  onAddField, onEditField, onPatchRow, onQuickAddRow,
}: TableProps) {
  const [wrapRef, width] = useElementWidth<HTMLDivElement>()
  const [layout, setLayout] = useState<ColumnLayout>(() => readColumnLayout(pool.id))
  const [colsOpen, setColsOpen] = useState(false)

  useEffect(() => {
    try {
      localStorage.setItem(COLUMN_LAYOUT_PREFIX + pool.id, JSON.stringify(layout))
    } catch { /* storage may be unavailable */ }
  }, [pool.id, layout])

  const schemaFields = (pool.fields || []).filter(f => !(view?.hidden_fields || []).includes(f.id))
  const hasSchema = schemaFields.length > 0
  const visibleFields = schemaFields.filter(f => !layout.hidden.includes(f.id))
  const fallbackKeys = hasSchema ? [] : sharedFields(rows)
  const colDefs: ColumnDef[] = hasSchema
    ? visibleFields.map(f => ({ id: f.id, key: f.field_key, name: f.name, field: f }))
    : fallbackKeys.map(k => ({ id: k, key: k, name: k }))

  const widthKey = (col: ColumnDef) => col.field ? col.field.id : 'key:' + col.key
  const widthOf = (col: ColumnDef) => layout.widths[widthKey(col)]
    ?? (col.field ? DEFAULT_COLUMN_WIDTH[col.field.field_type] : 180)

  const compact = width > 0 && width < 560
  const tight = width > 0 && width < 440
  const renderedCols = compact ? colDefs.slice(0, 2) : colDefs
  const columns = {
    gridTemplateColumns: compact
      ? 'minmax(0,1fr)'
      : colDefs.map(col => `minmax(0,${widthOf(col)}px)`).join(' ') + ' minmax(0,1fr)',
  }

  const used = rows.some(i => i.status === 'consumed' || isPoolRowLocked(i))
  const showUsed = used && !compact
  const showSeq = !tight
  const showActions = !tight
  const all = rows.length > 0 && rows.every(i => selected.includes(i.id))
  const label = t('复制', 'Copy')

  function toggleField(fieldId: string) {
    setLayout(current => {
      const hidden = current.hidden.includes(fieldId)
        ? current.hidden.filter(key => key !== fieldId)
        : [...current.hidden, fieldId]
      if (!schemaFields.some(f => !hidden.includes(f.id))) return current
      return { ...current, hidden }
    })
  }

  function beginResize(event: React.PointerEvent, key: string, start: number) {
    event.preventDefault()
    event.stopPropagation()
    const origin = event.clientX
    document.body.classList.add('pool-col-resizing')
    const move = (e: PointerEvent) => {
      const next = Math.max(80, Math.min(680, start + e.clientX - origin))
      setLayout(current => ({ ...current, widths: { ...current.widths, [key]: next } }))
    }
    const stop = () => {
      document.body.classList.remove('pool-col-resizing')
      window.removeEventListener('pointermove', move)
      window.removeEventListener('pointerup', stop)
    }
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', stop)
  }

  return (
    <div className="pool-table-wrap" ref={wrapRef}>
      <table className="pool-table">
        <colgroup>
          <col style={{ width: 38 }} />
          {showSeq && <col style={{ width: 52 }} />}
          <col />
          <col style={{ width: compact ? 76 : 96 }} />
          {showUsed && <col style={{ width: 150 }} />}
          {showActions && <col style={{ width: 82 }} />}
          {hasSchema && <col style={{ width: 42 }} />}
        </colgroup>
        <thead><tr>
          <th className="pool-check"><input type="checkbox" ref={el => { if (el) el.indeterminate = !!selected.length && !all }}
            aria-label={t('选择本页', 'Select page')} checked={all} onChange={() => select(all ? [] : rows.map(i => i.id))} /></th>
          {showSeq && <th className="pool-seq">#</th>}
          <th className="pool-data-head">
            {!colDefs.length ? (
              <div className="flex items-center justify-between gap-2">
                <span className="raw-cell">{t('数据内容', 'Content')}</span>
                <button type="button" onClick={onAddField}
                  className="ghost !px-1.5 !py-0.5 !min-h-0 text-[11px] text-blue-600"
                  title={t('添加多维字段', 'Add field')}>
                  <Plus className="w-3 h-3" />{t('添加列', 'Add field')}
                </button>
              </div>
            ) : compact ? (
              <span className="pool-head-compact" title={colDefs[0]?.name}>{colDefs[0]?.name}</span>
            ) : (
              <div className="record-fields pool-head-grid" style={columns}>
                {colDefs.map(col => {
                  const Icon = col.field ? FIELD_TYPE_META[col.field.field_type]?.icon : null
                  return (
                    <div className="pool-col" key={col.id}>
                      {col.field ? (
                        <button type="button" className="pool-col-head"
                          title={`${col.name} (${FIELD_TYPE_META[col.field.field_type]?.label || col.field.field_type})`}
                          onClick={() => onEditField(col.field!)}>
                          {Icon && <Icon />}
                          <span>{col.name}</span>
                        </button>
                      ) : (
                        <span className="pool-col-head" title={col.name}><span>{col.name}</span></span>
                      )}
                      {col.field && <span className="pool-col-resize" role="separator" aria-orientation="vertical"
                        aria-label={t('调整列宽', 'Resize column')}
                        onPointerDown={event => beginResize(event, widthKey(col), widthOf(col))} />}
                    </div>
                  )
                })}
              </div>
            )}
          </th>
          <th className="pool-status-cell">{t('状态', 'Status')}</th>
          {showUsed && <th className="pool-used-cell">{t('取用时间 / 运行 ID', 'Used / Run ID')}</th>}
          {showActions && <th className="pool-actions">{t('操作', 'Actions')}</th>}
          {hasSchema && <th className="pool-tail">
            <Popover.Root open={colsOpen} onOpenChange={setColsOpen}>
              <Popover.Trigger className="ghost icon-btn !w-7 !h-7 !min-h-0" title={t('列设置', 'Columns')} aria-label={t('列设置', 'Columns')}>
                <Columns3 />
              </Popover.Trigger>
              <Popover.Portal>
                <Popover.Content className="ops-ui pool-menu pool-col-menu" sideOffset={6} align="end">
                  <small className="px-2 py-1">{t('显示列', 'Visible columns')}</small>
                  {schemaFields.map(f => {
                    const visible = !layout.hidden.includes(f.id)
                    return (
                      <button key={f.id} type="button" className="ghost" aria-pressed={visible} onClick={() => toggleField(f.id)}>
                        <span className="pool-col-check">{visible && <Check />}</span>
                        <span>{f.name}</span>
                        <small>{FIELD_TYPE_META[f.field_type]?.label}</small>
                      </button>
                    )
                  })}
                  <span className="pool-menu-sep" />
                  <button type="button" className="ghost" onClick={() => { setColsOpen(false); onAddField() }}>
                    <Plus />{t('添加字段', 'Add field')}
                  </button>
                  <button type="button" className="ghost" onClick={() => setLayout(current => ({ ...current, widths: {} }))}>
                    <RotateCcw />{t('重置列宽', 'Reset widths')}
                  </button>
                </Popover.Content>
              </Popover.Portal>
            </Popover.Root>
          </th>}
        </tr></thead>
        <tbody>{rows.map(item => {
          const isObj = item.value && typeof item.value === 'object' && !Array.isArray(item.value)
          const locked = isPoolRowLocked(item)
          const runId = item.claim_run_id || item.consumed_by_run_id
          return (
            <tr key={item.id} data-checked={selected.includes(item.id)}>
              <td className="pool-check"><input type="checkbox" aria-label={t('选择记录 ', 'Select record ') + item.seq} checked={selected.includes(item.id)}
                onChange={e => select(e.target.checked ? [...selected, item.id] : selected.filter(k => k !== item.id))} /></td>
              {showSeq && <td className="pool-seq">{item.seq}</td>}
              <td className="pool-data-cell"><button className="cell-value" title={item.status === 'available' ? t('查看或编辑记录', 'View or edit record') : t('查看记录', 'View record')}
                onClick={() => inspect(item)}>
                {!!colDefs.length && isObj && <span className="record-fields" style={columns} data-compact={compact}>
                  {renderedCols.map(col => (
                    <span key={col.id} data-field={col.name}>
                      {renderCellContent(item, col.field, col.key)}
                    </span>
                  ))}
                </span>}
                <pre className="raw-cell">{item.raw_text}</pre>
              </button></td>
              <td className="pool-status-cell">
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => locked ? inspect(item) : onPatchRow(item.id, { status: item.status === 'available' ? 'consumed' : 'available' })}
                  className="ghost !p-0 !min-h-0"
                  title={locked ? t('查看处理详情', 'View processing details') : t('点击切换可用/已使用状态', 'Click to toggle status')}
                >
                  <span className={'badge ' + ({ available: 'ok', consumed: '', claimed: 'info', review: 'warn' })[item.status]}>
                    {poolStates[item.status]}
                  </span>
                </button>
              </td>
              {showUsed && <td className="pool-used-cell"><small>{item.consumed_at || '—'}</small>
                <small title={runId || ''}>{runId}</small>
              </td>}
              {showActions && <td className="pool-actions">
                <button className="ghost icon-btn" title={label} aria-label={label + ' ' + item.seq} onClick={() => copy([item])}><Copy /></button>
                {item.status === 'review' ? (
                  <button disabled={busy} className="ghost icon-btn" aria-label={t('核对记录 ', 'Review record ') + item.seq}
                    title={t('核对记录', 'Review record')} onClick={() => inspect(item)}><Eye /></button>
                ) : (
                  <button disabled={busy || locked} className="ghost icon-btn danger" aria-label={t('删除记录 ', 'Delete record ') + item.seq}
                    title={t('删除记录', 'Delete record')} onClick={() => remove([item])}><Trash2 /></button>
                )}
              </td>}
              {hasSchema && <td />}
            </tr>
          )
        })}</tbody>
      </table>
      {!!schemaFields.length && onQuickAddRow && (
        <div className="px-4 py-2 border-b border-slate-100">
          <button type="button" disabled={busy} className="ghost text-blue-600 !min-h-7 !px-2" onClick={onQuickAddRow}>
            <Plus />{t('新增一行', 'Add row')}
          </button>
        </div>
      )}
    </div>
  )
}

export function RecordDialog({ pool, record, busy, close, copy, save, patchRow, resolveReview }: {
  pool?: DataPool
  record: DataPoolItem
  busy: boolean
  close: () => void
  copy: () => void
  save: (value: unknown) => void
  patchRow?: (cells: Record<string, any>, status?: 'available' | 'consumed') => void
  resolveReview: (decision: PoolReviewDecision) => void
}) {
  const [editing, edit] = useState(record.id === '__new__')
  const [error, report] = useState('')
  const isNew = record.id === '__new__'
  const schemaFields = pool?.fields || []
  const text = typeof record.value === 'string'
  const initial = text ? record.raw_text : JSON.stringify(record.value, null, 2)
  const [source, setSource] = useState<string>(initial)

  const keys = keysOf(record.value)
  const useSchemaForm = (schemaFields.length > 0 && (isNew || (typeof record.value === 'object' && record.value !== null && !Array.isArray(record.value))))
  const simpleFields = !useSchemaForm && !!keys.length && keys.every(key => typeof record.value[key] === 'string')

  const [values, setValues] = useState<Record<string, any>>(() => {
    if (useSchemaForm) {
      const base: Record<string, any> = typeof record.value === 'object' && record.value ? { ...record.value } : {}
      for (const f of schemaFields) {
        if (!(f.field_key in base)) {
          base[f.field_key] = f.field_type === 'boolean' ? false : f.field_type === 'link' || f.field_type === 'multi_select' ? [] : ''
        }
      }
      return base
    }
    return simpleFields ? record.value : {}
  })

  function submit() {
    if (useSchemaForm && patchRow) {
      const cleaned: Record<string, any> = {}
      for (const f of schemaFields) {
        if (f.field_type === 'lookup' || f.field_type === 'rollup') continue
        let v = values[f.field_key]
        if (f.field_type === 'number') {
          v = v === '' || v === null || v === undefined ? '' : Number(v)
          if (Number.isNaN(v)) {
            report(t(`字段「${f.name}」必须是有效数字`, `${f.name} must be a number`))
            return
          }
        }
        cleaned[f.field_key] = v
      }
      report('')
      patchRow(cleaned)
      return
    }
    let value: unknown
    try {
      value = simpleFields ? values : text ? source : JSON.parse(source)
    } catch {
      report(t('请检查 JSON 格式。', 'Check the JSON syntax.'))
      return
    }
    if (value == null || (typeof value === 'string' && !value.trim())) {
      report(t('记录不能为空。', 'Enter a non-empty value.'))
      return
    }
    report('')
    save(value)
  }

  return (
    <OpsDialog title={isNew ? t('新增记录', 'New record') : t('数据详情', 'Record') + ' #' + record.seq} icon={Database} busy={busy} close={close}>
      <div className="ops-body stack scroll">
        {!isNew && <small>{poolStates[record.status]} · {record.created_at}</small>}
        {record.consumed_at && <p>{record.consumed_at} · {record.consumed_by_run_id}</p>}
        {isPoolRowLocked(record) && (
          <div className={'note break-all ' + (record.status === 'review' ? 'warn' : 'info')}>
            <strong>{record.status === 'review'
              ? t('本轮未确认完成，请先检查实际操作结果。', 'Completion was not confirmed. Check the actual result first.')
              : t('流程正在处理这条记录，暂时只读。', 'A workflow is processing this row. It is read-only for now.')}</strong>
            {record.claim_run_id && <div>{t('运行 ID', 'Run ID')} · {record.claim_run_id}</div>}
            {record.claim_step_id && <div>{t('步骤 ID', 'Step ID')} · {record.claim_step_id}</div>}
            {record.last_error && <div>{record.last_error}</div>}
          </div>
        )}

        {useSchemaForm ? (
          schemaFields.map(f => {
            const val = values[f.field_key]
            const resolved = record.resolved?.[f.field_key]
            if (f.field_type === 'lookup' || f.field_type === 'rollup') {
              const display = Array.isArray(resolved) ? resolved.join(', ') : (resolved ?? '—')
              return (
                <div key={f.id} className="field">
                  <span>{f.name} <small>({FIELD_TYPE_META[f.field_type].label})</small></span>
                  <div className="px-2.5 py-1.5 rounded-lg bg-slate-100 text-slate-600 text-xs">{String(display || '—')}</div>
                </div>
              )
            }
            if (f.field_type === 'link') {
              const ids: string[] = Array.isArray(val) ? val : val ? [String(val)] : []
              const resolvedList = Array.isArray(resolved) ? resolved : []
              return (
                <div key={f.id} className="field">
                  <span>{f.name} <small>({t('跨表关联', 'Link')})</small></span>
                  {editing ? (
                    <LinkCellPicker
                      targetPoolId={String(f.config?.target_pool_id || '')}
                      allowMultiple={!!f.config?.allow_multiple}
                      valueIds={ids}
                      onChange={nextIds => setValues({ ...values, [f.field_key]: nextIds })}
                    />
                  ) : (
                    <div className="flex flex-wrap gap-1.5">
                      {resolvedList.length ? resolvedList.map((entry: any) => (
                        <span key={entry.id} className="badge info">{entry.label}</span>
                      )) : <small>{t('未关联', 'Unlinked')}</small>}
                    </div>
                  )}
                </div>
              )
            }
            if (f.field_type === 'secret_ref') {
              return (
                <label key={f.id} className="field">
                  <span>{f.name} <small>({t('凭据引用', 'Secret')})</small></span>
                  {editing ? (
                    <SecretPicker value={String(val || '')} onChange={k => setValues({ ...values, [f.field_key]: k })} />
                  ) : (
                    <span className="badge warn">{val ? `🔑 ${val}` : t('未绑定', 'Unbound')}</span>
                  )}
                </label>
              )
            }
            if (f.field_type === 'boolean') {
              return (
                <label key={f.id} className="tools">
                  <input type="checkbox" disabled={!editing} checked={!!val} onChange={e => setValues({ ...values, [f.field_key]: e.target.checked })} />
                  <span>{f.name}</span>
                </label>
              )
            }
            if (f.field_type === 'select') {
              const opts = (f.config?.options || []) as SelectOption[]
              return (
                <label key={f.id} className="field">
                  {f.name}
                  <select disabled={!editing} value={String(val ?? '')} onChange={e => setValues({ ...values, [f.field_key]: e.target.value })}>
                    <option value="">{t('-- 未选择 --', '-- None --')}</option>
                    {opts.map(o => <option key={o.id} value={o.label}>{o.label}</option>)}
                  </select>
                </label>
              )
            }
            if (f.field_type === 'number') {
              return (
                <label key={f.id} className="field">
                  {f.name}
                  <input type="number" step="any" readOnly={!editing} value={val ?? ''} onChange={e => setValues({ ...values, [f.field_key]: e.target.value })} />
                </label>
              )
            }
            const strVal = typeof val === 'string' ? val : val == null ? '' : JSON.stringify(val)
            return (
              <label key={f.id} className="field">
                {f.name}
                <textarea rows={strVal.includes('\n') ? 3 : 1} readOnly={!editing} value={strVal}
                  onChange={e => setValues({ ...values, [f.field_key]: e.target.value })} />
              </label>
            )
          })
        ) : simpleFields ? (
          keys.map(key => (
            <label key={key} className="field">{key}
              <textarea rows={String(values[key]).includes('\n') ? 3 : 1} readOnly={!editing} value={values[key]}
                onChange={e => setValues({ ...values, [key]: e.target.value })} />
            </label>
          ))
        ) : editing ? (
          <label className="field">{text ? t('数据内容', 'Content') : 'JSON'}
            <textarea className="font-mono" rows={8} value={source} onChange={e => setSource(e.target.value)} />
          </label>
        ) : (
          <pre className="code-block">{initial}</pre>
        )}
        {error && <p role="alert" className="note bad">{error}</p>}
      </div>
      <div className="ops-bottom tools justify-end">
        {editing ? <>
          <button disabled={busy} onClick={() => {
            if (isNew) { close(); return }
            edit(false)
            setSource(initial)
            if (simpleFields || useSchemaForm) setValues(record.value)
            report('')
          }}>{t('取消', 'Cancel')}</button>
          <button className="primary" disabled={busy} onClick={submit}>{t('保存修改', 'Save changes')}</button>
        </> : <>
          {!isNew && <button onClick={copy}><Copy />{t('复制', 'Copy')}</button>}
          {record.status === 'review' && <>
            <button disabled={busy || !record.review_id} onClick={() => resolveReview('release')}>{reviewActions.release.label}</button>
            <button className="primary" disabled={busy || !record.review_id} onClick={() => resolveReview('complete')}>{reviewActions.complete.label}</button>
          </>}
          {(record.status === 'available' || (record.status === 'consumed' && useSchemaForm)) && (
            <button className="primary" disabled={busy} onClick={() => edit(true)}>
              <Pencil />{t('编辑记录', 'Edit record')}
            </button>
          )}
        </>}
      </div>
    </OpsDialog>
  )
}
