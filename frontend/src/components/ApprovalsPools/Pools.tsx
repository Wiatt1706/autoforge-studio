import { useState, useEffect } from 'react'
import { Database, Plus, Trash2, Upload } from 'lucide-react'
import { t } from '../../locale'
import { api } from '../../api/client'
import type { DataPool } from '../../types'
import type { Props } from './ApprovalsPoolsView'

const modes = {
  consume_once: t('一次性使用', 'Use once'),
  cycle: t('循环复用', 'Round robin'),
  random: t('随机抽取', 'Random'),
}
const states = { available: t('可用', 'Available'), consumed: t('已使用', 'Consumed') }
type Act = (fn: () => Promise<unknown>, warning?: string) => Promise<void>

export function Pools({ pools, onRefresh, onNotify }: Props) {
  const [id, choose] = useState('')
  const [search, find] = useState('')
  const [form, edit] = useState<DataPool | null>()
  const [busy, setBusy] = useState(false)
  const [revision, refresh] = useState(0)
  const active = pools.find((p) => p.id === id) || pools[0]
  const act: Act = async (fn, warning) => {
    if (busy || (warning && !confirm(warning))) return
    setBusy(true)
    try {
      await fn()
      refresh((r) => r + 1)
      await onRefresh()
    } catch (e) {
      onNotify(String(e), 'error')
    } finally {
      setBusy(false)
    }
  }
  const list = pools.filter((p) => (p.name + ' ' + p.description).toLowerCase().includes(search.toLowerCase()))
  return (
    <>
      <div className="bar">
        <div>
          <h2>{t('数据池', 'Data pools')}</h2>
          <p>
            {t(
              '集中管理流程要读取的数据，追踪每条数据的使用情况。',
              'Manage workflow inputs and track which runs used them.',
            )}
          </p>
        </div>
        <button className="primary" disabled={busy || form !== undefined} onClick={() => edit(null)}>
          <Plus />
          {t('新建数据池', 'New pool')}
        </button>
      </div>
      {form !== undefined && (
        <form
          className="card stack"
          onSubmit={(e) => {
            e.preventDefault()
            const data = Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string>
            const payload = { name: data.name.trim(), description: data.description.trim(), mode: data.mode }
            void act(async () => {
              const saved = form ? await api.updatePool(form.id, payload) : await api.createPool(payload)
              choose(saved.id)
              find('')
              edit(undefined)
            })
          }}
        >
          <div className="two">
            <label className="field">
              {t('名称', 'Name')}
              <input name="name" required pattern=".*\S.*" defaultValue={form?.name} />
            </label>
            <label className="field">
              {t('取用方式', 'Selection mode')}
              <select name="mode" defaultValue={form?.mode}>
                {Object.entries(modes).map(([k, v]) => (
                  <option key={k} value={k}>
                    {v}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <label className="field">
            {t('说明', 'Description')}
            <input name="description" defaultValue={form?.description} />
          </label>
          <div className="tools">
            <button disabled={busy} className="primary">
              {t('保存', 'Save')}
            </button>
            <button type="button" disabled={busy} onClick={() => edit(undefined)}>
              {t('取消', 'Cancel')}
            </button>
          </div>
        </form>
      )}
      {form === undefined &&
        (active ? (
          <div className="split">
            <div className="card stack sticky-list">
              <input
                type="search"
                placeholder={t('搜索数据池', 'Find a pool')}
                value={search}
                onChange={(e) => find(e.target.value)}
              />
              {!list.length && <p>{t('未找到数据池', 'No matching pools')}</p>}
              {list.map((p) => (
                <button
                  key={p.id}
                  disabled={busy}
                  className={'row ' + (active.id === p.id ? 'selected' : '')}
                  onClick={() => choose(p.id)}
                >
                  <strong>{p.name}</strong>
                  <small>
                    {modes[p.mode]} · {states.available} {p.available_count}/{p.total_count}
                  </small>
                  <span className="meter">
                    <i style={{ width: (100 * p.available_count) / (p.total_count || 1) + '%' }} />
                  </span>
                </button>
              ))}
            </div>
            <PoolDetail
              key={active.id}
              pool={active}
              revision={revision}
              busy={busy}
              act={act}
              edit={() => edit(active)}
              notify={onNotify}
            />
          </div>
        ) : (
          <div className="card empty">
            <Database />
            <strong>{t('还没有数据池', 'No pools yet')}</strong>
            {t(
              '创建数据池后，可粘贴数据或导入 CSV、JSON 和 TXT 文件。',
              'Create a pool to paste records or import CSV, JSON and TXT files.',
            )}
          </div>
        ))}
    </>
  )
}

type DetailProps = {
  pool: DataPool
  revision: number
  busy: boolean
  act: Act
  edit: () => void
  notify: Props['onNotify']
}
function PoolDetail({ pool, revision, busy, act, edit, notify }: DetailProps) {
  const [items, setItems] = useState<DataPool['items']>()
  const [error, report] = useState('')
  const [query, search] = useState('')
  const [status, filter] = useState('')
  const [limit, show] = useState(50)
  const [importing, toggle] = useState(false)
  const [result, setResult] = useState('')
  const { id, updated_at, total_count, available_count, consumed_count } = pool
  useEffect(() => {
    let live = true
    api
      .getPool(id)
      .then((data) => {
        if (live) {
          setItems(data.items)
          report('')
        }
      })
      .catch((e) => {
        if (live) report(String(e))
      })
    return () => {
      live = false
    }
  }, [id, updated_at, total_count, available_count, revision])
  const rows = (items || []).filter(
    (i) =>
      (!status || i.status === status) &&
      [i.raw_text, i.consumed_by_run_id].join(' ').toLowerCase().includes(query.trim().toLowerCase()),
  )
  return (
    <div className="stack">
      <div className="card stack">
        <div className="bar">
          <div>
            <h3>
              {pool.name} <span className="badge">{modes[pool.mode]}</span>
            </h3>
            <p>{pool.description}</p>
          </div>
          <div className="tools">
            <button disabled={busy || importing} onClick={edit}>
              {t('编辑', 'Edit')}
            </button>
            <button className="primary" disabled={busy} onClick={() => toggle(!importing)}>
              <Upload />
              {importing ? t('关闭导入', 'Close import') : t('导入数据', 'Import data')}
            </button>
          </div>
        </div>
        <div className="stats">
          {[t('总数', 'Records'), states.available, states.consumed].map((s, i) => (
            <div key={s}>
              <small>{s}</small>
              <strong>{[total_count, available_count, consumed_count][i]}</strong>
            </div>
          ))}
        </div>
        {importing && (
          <ImportRecords
            id={id}
            notify={notify}
            busy={busy}
            act={act}
            done={() => {
              toggle(false)
              search('')
              filter('')
            }}
          />
        )}
      </div>
      <div className="card stack">
        <div className="tools">
          <input
            type="search"
            className="grow"
            value={query}
            onChange={(e) => search(e.target.value)}
            placeholder={t('搜索内容或运行 ID', 'Search records or run ID')}
          />
          <select
            aria-label={t('数据状态', 'Record status')}
            value={status}
            onChange={(e) => filter(e.target.value)}
          >
            <option value="">{t('全部', 'All')}</option>
            {Object.entries(states).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
          <button disabled={busy} onClick={() => act(async () => {})}>
            {t('刷新', 'Refresh')}
          </button>
        </div>
        {error ? (
          <div className="note bad">{error}</div>
        ) : !items ? (
          <p>{t('加载中…', 'Loading…')}</p>
        ) : !rows.length ? (
          <p className="empty">
            {total_count ? t('没有匹配的记录', 'No matches') : t('请先导入数据', 'Import records to get started')}
          </p>
        ) : (
          <div className="scroll">
            {rows.slice(0, limit).map((i) => (
              <div className="line bar" key={i.id}>
                <div className="grow">
                  <pre>{i.raw_text}</pre>
                  <small>
                    #{i.seq} · {states[i.status]} {i.consumed_at} {i.consumed_by_run_id}
                  </small>
                </div>
                <button
                  disabled={busy}
                  className="danger"
                  aria-label={t('删除记录', 'Delete record') + ' ' + i.seq}
                  onClick={() =>
                    act(() => api.deletePoolItem(i.id), t('永久删除这条记录？', 'Permanently delete this record?'))
                  }
                >
                  <Trash2 />
                </button>
              </div>
            ))}
            {rows.length > limit && (
              <button onClick={() => show(limit + 50)}>
                {t('加载更多', 'Load more')} · {limit}/{rows.length}
              </button>
            )}
          </div>
        )}
        <details>
          <summary>{t('取用与维护', 'Use and maintain')}</summary>
          <div className="tools mt-3">
            <button
              disabled={busy || !available_count}
              onClick={() =>
                act(
                  async () => {
                    const r = await api.popPoolItem(id)
                    setResult(r.empty ? t('数据已用完', 'Empty') : JSON.stringify(r.item))
                  },
                  t(
                    '这会实际取用一条数据，可能消耗记录或推进游标。继续？',
                    'This may consume a record or advance the cursor. Continue?',
                  ),
                )
              }
            >
              {t('实际取用一条', 'Take one record')}
            </button>
            <button
              disabled={busy}
              onClick={() =>
                act(
                  () => api.resetPool(id),
                  t('将全部记录恢复为可用并重置游标？', 'Make all records available again and reset the cursor?'),
                )
              }
            >
              {t('重置', 'Reset')}
            </button>
            <button
              className="danger"
              disabled={busy || !consumed_count}
              onClick={() =>
                act(
                  () => api.clearPoolConsumed(id),
                  t('永久删除所有已使用的记录？', 'Delete all consumed records permanently?'),
                )
              }
            >
              {t('清理已使用', 'Clear consumed')}
            </button>
            <button
              className="danger"
              disabled={busy}
              onClick={() =>
                act(
                  () => api.deletePool(id),
                  t('永久删除数据池和所有数据？', 'Delete pool and all records permanently?') + ' ' + pool.name,
                )
              }
            >
              {t('删除数据池', 'Delete pool')}
            </button>
          </div>
          {result && <pre className="note info">{result}</pre>}
        </details>
      </div>
    </div>
  )
}

function ImportRecords({
  id,
  notify,
  busy,
  act,
  done,
}: {
  id: string
  notify: Props['onNotify']
  busy: boolean
  act: Act
  done: () => void
}) {
  const [text, change] = useState('')
  const [csv, setCSV] = useState(false)
  const [preview, setPreview] = useState<unknown[]>()
  const [loading, wait] = useState(false)
  async function read(fn: () => Promise<void>) {
    wait(true)
    setPreview(undefined)
    try {
      await fn()
    } catch (e) {
      notify(String(e), 'error')
    } finally {
      wait(false)
    }
  }
  return (
    <fieldset className="stack" disabled={loading || busy}>
      <div className="tools">
        <input
          type="file"
          className="grow"
          accept=".csv,.txt,.json,.jsonl"
          onChange={(e) => {
            const file = e.target.files?.[0]
            e.target.value = ''
            if (file)
              void read(async () => {
                change(await file.text())
                setCSV(/\.csv$/i.test(file.name))
              })
          }}
        />
        <label>
          <input
            type="checkbox"
            checked={csv}
            onChange={(e) => {
              setCSV(e.target.checked)
              setPreview(undefined)
            }}
          />{' '}
          {t('CSV 首行为列名', 'CSV with headers')}
        </label>
      </div>
      <textarea
        rows={4}
        value={text}
        onChange={(e) => {
          change(e.target.value)
          setPreview(undefined)
        }}
        placeholder={t('粘贴多行文本、JSON 数组或 CSV', 'Paste lines of text, a JSON array or CSV')}
      />
      {preview && (
        <div className="note info">
          {t('共 ', 'Records ')}
          {preview.length} · {t('最多预览 3 条', 'First 3 shown')}
          <pre>
            {preview
              .slice(0, 3)
              .map((v) => JSON.stringify(v))
              .join('\n')}
          </pre>
        </div>
      )}
      <div className="tools">
        <button
          disabled={!text.trim()}
          onClick={() => read(async () => setPreview(await api.previewImport(text, csv)))}
        >
          {t('预览导入', 'Preview import')}
        </button>
        <button
          className="primary"
          disabled={!preview?.length}
          onClick={() =>
            act(async () => {
              const r = await api.pushPoolItems(id, { items: preview })
              done()
              notify(t('已导入 ', 'Imported ') + r.added, 'success')
            })
          }
        >
          {t('确认导入', 'Confirm import')}
        </button>
      </div>
    </fieldset>
  )
}
