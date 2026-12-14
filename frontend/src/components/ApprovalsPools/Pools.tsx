import { useEffect, useState } from 'react'
import * as Popover from '@radix-ui/react-popover'
import {
  ChevronLeft, ChevronRight, Copy, Database, DatabaseZap, Download, Ellipsis, FileUp,
  ListRestart, Pencil, Plus, Search, Trash2, Upload,
} from 'lucide-react'
import { t } from '../../locale'
import { api } from '../../api/client'
import type { DataPool, DataPoolItem } from '../../types'
import { Back, Empty, Operations, OpsDialog, Refresh, SearchBox, downloadText, useConfirmation } from '../Operations'
import type { Props } from './ApprovalsPoolsView'
import { ImportRecords } from './ImportRecords'
import { PoolRecords, RecordDialog } from './PoolRecords'

const modes = {
  consume_once: t('一次性使用', 'Use once'),
  cycle: t('循环复用', 'Round robin'),
  random: t('随机抽取', 'Random'),
}
const descriptions = {
  consume_once: t('按顺序取用，取出后标为已使用。', 'Take records in order and mark them consumed.'),
  cycle: t('按顺序取用，取到最后一条后从头开始。', 'Loop through available records in order.'),
  random: t('每次随机取一条，同一条数据可重复取用。', 'Pick a random available record with replacement.'),
}
const states = { available: t('可用', 'Available'), consumed: t('已使用', 'Consumed') }
const createLabel = t('新建数据池', 'New pool')
const importLabel = t('导入数据', 'Import data')
export type Act = (fn: () => Promise<unknown>) => Promise<void>

export function Pools({ pools, onRefresh, onNotify }: Props) {
  const [id, choose] = useState('')
  const [detail, show] = useState(false)
  const [search, find] = useState('')
  const [form, edit] = useState<DataPool | null>()
  const [busy, setBusy] = useState(false)
  const [revision, refresh] = useState(0)
  const list = pools.filter(p => (p.name + ' ' + p.description).toLowerCase().includes(search.trim().toLowerCase()))
  const active = list.find(p => p.id === id) || list[0]
  // Pin the visible pool when background runs reorder the list by update time.
  useEffect(() => {
    if (!busy && !search && active && !pools.some(p => p.id === id)) choose(active.id)
  }, [active, search, pools, id, busy])
  const act: Act = async fn => {
    if (busy) return
    setBusy(true)
    try {
      await fn()
      await onRefresh()
      refresh(r => r + 1)
    } catch (e) {
      onNotify(String(e), 'error')
    } finally { setBusy(false) }
  }
  return <Operations title={t('数据池','Data pools')} icon={Database} actions={<>
    <Refresh busy={busy} onClick={() => act(async () => {})}/>
    <button className="primary" disabled={busy} onClick={() => edit(null)}><Plus/>{createLabel}</button>
  </>}>
    {!pools.length ? <div className="ops-panel">
      <Empty icon={Database} title={t('还没有数据池','No pools yet')}>
        <p>{t('新建数据池后，粘贴文本或导入 CSV、JSON 和 TXT 文件，供流程逐条取用。','Create a pool to paste records or import CSV, JSON and TXT files.')}</p>
        <button onClick={() => edit(null)}><Plus/>{t('创建第一个数据池','Create your first pool')}</button>
      </Empty>
    </div> : <div className="ops-panel ops-split pools-view" data-detail={detail && !!active}>
      <div className="ops-list">
        <div className="stack p-3">
          <div className="bar"><strong>{t('我的数据池','My pools')} · {list.length}</strong>
            <small>{t('可用 / 总数','Available / total')}</small>
          </div>
          <SearchBox label={t('搜索数据池','Find a pool')} value={search} change={find}/>
        </div>
        <div className="scroll list-rows">
          {!list.length && <Empty icon={Search} title={t('没有匹配的数据池','No matching pools')}>
            <button onClick={() => find('')}>{t('清除搜索','Clear search')}</button>
          </Empty>}
          {list.map(p => <button key={p.id} aria-current={active.id === p.id} className="ops-row pool-row"
            disabled={busy} onClick={() => { choose(p.id); show(true) }}>
            <span className="row-text">
              <span className="flex gap-2 items-center">
                <Database/><strong className="truncate" title={p.name}>{p.name}</strong>
                <small className="ml-auto">{p.available_count} / {p.total_count}</small>
              </span>
              <span className="meter"><i style={{ width: (100 * p.available_count) / (p.total_count || 1) + '%' }}/></span>
              <small>{modes[p.mode]}{!p.available_count && <span className="text-amber-700 ml-auto">
                {p.total_count ? t('已用完','Depleted') : t('暂无数据','Empty')}
              </span>}</small>
            </span>
          </button>)}
        </div>
      </div>
      {active && <PoolDetail key={active.id} pool={active} revision={revision} busy={busy}
        act={act} edit={() => edit(active)} notify={onNotify} back={() => show(false)}/>}
    </div>}
    {form !== undefined && <PoolForm value={form} busy={busy} close={() => edit(undefined)}
      save={payload => act(async () => {
        const saved = form ? await api.updatePool(form.id, payload) : await api.createPool(payload)
        choose(saved.id)
        find('')
        edit(undefined)
        show(true)
      })}/>}
  </Operations>
}

function PoolForm({ value, busy, save, close }: {
  value: DataPool | null
  busy: boolean
  save: (data: Pick<DataPool,'name' | 'mode' | 'description'>) => void
  close: () => void
}) {
  const [mode, setMode] = useState<DataPool['mode']>(value?.mode || 'consume_once')
  return <OpsDialog icon={Database} title={value ? t('编辑数据池','Edit pool') : createLabel} busy={busy} close={close}>
    <form onSubmit={e => {
      e.preventDefault()
      const data = new FormData(e.currentTarget)
      save({ mode, name: String(data.get('name')).trim(), description: String(data.get('description')).trim() })
    }}>
      <div className="ops-body stack scroll">
        <label className="field">{t('名称','Name')}
          <input name="name" required pattern=".*\S.*" defaultValue={value?.name} placeholder={t('例如，待处理订单','e.g. Incoming orders')}/>
        </label>
        <label className="field">{t('说明','Description')}
          <input name="description" defaultValue={value?.description} placeholder={t('选填','Optional')}/>
        </label>
        <div className="field">{t('取用方式','Selection mode')}
          <div className="segments">
            {(Object.keys(modes) as Array<keyof typeof modes>).map(k => <button key={k} type="button"
              aria-pressed={mode === k} onClick={() => setMode(k)}>{modes[k]}</button>)}
          </div>
          <p>{descriptions[mode]}</p>
        </div>
      </div>
      <div className="ops-bottom tools justify-end">
        <button type="button" disabled={busy} onClick={close}>{t('取消','Cancel')}</button>
        <button disabled={busy} className="primary">{t('保存','Save')}</button>
      </div>
    </form>
  </OpsDialog>
}

type DetailProps = {
  pool: DataPool
  revision: number
  busy: boolean
  act: Act
  edit: () => void
  notify: Props['onNotify']
  back: () => void
}

function PoolDetail({ pool, revision, busy, act, edit, notify, back }: DetailProps) {
  const [data, setData] = useState<Awaited<ReturnType<typeof api.poolPage>>>()
  const [error, report] = useState('')
  const [query, search] = useState('')
  const [status, filter] = useState('')
  const [page, go] = useState(1)
  const [selected, select] = useState<string[]>([])
  const [importing, toggle] = useState(false)
  const [record, inspect] = useState<DataPoolItem>()
  const [result, setResult] = useState('')
  const [menu, setMenu] = useState(false)
  const { ask, dialog } = useConfirmation()
  const { id, updated_at, total_count, available_count, consumed_count } = pool
  useEffect(() => {
    const controller = new AbortController()
    const timer = setTimeout(async () => {
      try {
        const next = await api.poolPage(id, page, query.trim(), status, controller.signal)
        if (controller.signal.aborted) return
        setData(next)
        report('')
        go(next.page)
        select(ids => ids.filter(key => next.items?.some(item => item.id === key)))
      } catch (e) {
        if (!controller.signal.aborted) report(String(e))
      }
    }, query ? 180 : 0)
    return () => { clearTimeout(timer); controller.abort() }
  }, [id, updated_at, total_count, available_count, revision, page, status, query])

  function changePage(next: number, value = query, state = status) {
    if (next === page && value === query && state === status) return
    search(value)
    filter(state)
    go(next)
    select([])
    setData(undefined)
    report('')
  }
  const rows = data?.items || []
  const checked = rows.filter(item => selected.includes(item.id))
  async function copy(items: DataPoolItem[]) {
    try {
      await navigator.clipboard.writeText(items.map(i => i.raw_text).join('\n'))
      notify(t('已复制','Copied'), 'success')
    } catch { notify(t('无法访问剪贴板','Clipboard unavailable'), 'warn') }
  }
  function remove(items: DataPoolItem[]) {
    ask(t('删除记录','Delete records'), pool.name + ' · ' + t('永久删除选中的 ', 'Permanently delete ') + items.length
      + t(' 条记录？',' selected records?'), () => act(async () => {
        await api.deletePoolItems(id, items.map(i => i.id))
        select([])
        inspect(undefined)
      }))
  }
  const actions = [
    { label: t('实际取用一条','Take one record'), icon: DatabaseZap, disabled: !available_count,
      warning: t('将实际消耗一条数据或推进游标，继续取用？','This may consume a record or advance the cursor. Continue?'),
      run: async () => {
        const r = await api.popPoolItem(id)
        setResult(r.empty ? t('数据已用完','Empty') : JSON.stringify(r.item, null, 2))
      } },
    { label: t('重置','Reset'), icon: ListRestart, disabled: !total_count,
      warning: t('将所有记录恢复为可用，并重置游标？','Make all records available again and reset the cursor?'),
      run: () => api.resetPool(id, { summary: true }) },
    { label: t('清理已使用','Clear consumed'), icon: Trash2, disabled: !consumed_count, danger: true,
      warning: t('永久删除已使用的记录？','Permanently delete consumed records?') + ' (' + consumed_count + ')',
      run: () => api.clearPoolConsumed(id) },
    { label: t('删除数据池','Delete pool'), icon: Trash2, disabled: false, danger: true,
      warning: t('永久删除该数据池和全部记录？','Permanently delete this pool and all records?'),
      run: () => api.deletePool(id) },
  ]
  const copyLabel = t('复制','Copy')
  const clearLabel = t('清除筛选','Clear filters')
  const more = t('取用与维护','Use and maintain')
  return <div className="ops-detail">
    <Back label={t('返回数据池','Back to pools')} onClick={back}/>
    <div className="ops-section stack">
      <div className="bar">
        <div className="grow min-w-0">
          <div className="flex gap-2 items-center"><h3 className="truncate" title={pool.name}>{pool.name}</h3>
            <span className="badge" title={descriptions[pool.mode]}>{modes[pool.mode]}</span>
          </div>
          {pool.description && <p className="line-clamp-2 mt-1" title={pool.description}>{pool.description}</p>}
        </div>
        <div className="tools">
          <button disabled={busy} onClick={edit}><Pencil/>{t('编辑','Edit')}</button>
          <Popover.Root open={menu} onOpenChange={setMenu}>
            <Popover.Trigger className="icon-btn" aria-label={more} title={more} disabled={busy}><Ellipsis/></Popover.Trigger>
            <Popover.Portal>
              <Popover.Content className="ops-ui pool-menu" sideOffset={5} align="end">
                <small className="px-2 py-1">{more}</small>
                {actions.map(({label, icon: Icon, disabled, warning, danger, run}) =>
                  <button key={label} className={danger ? 'ghost danger' : 'ghost'} disabled={disabled || busy}
                    onClick={() => { setMenu(false); ask(label, pool.name + ' · ' + warning, () => act(run), !!danger) }}>
                    <Icon/>{label}
                  </button>)}
              </Popover.Content>
            </Popover.Portal>
          </Popover.Root>
          <button className="primary" disabled={busy} onClick={() => toggle(true)}><Upload/>{importLabel}</button>
        </div>
      </div>
      <div className="bar">
        <div className="segments">
          {[[ '', t('全部','All'), total_count ],['available',states.available,available_count],['consumed',states.consumed,consumed_count]].map(([key,label,n]) =>
            <button key={key} aria-pressed={key === status} onClick={() => changePage(1, query, String(key))}>
              {label} <span>{n}</span>
            </button>)}
        </div>
        <SearchBox value={query} change={value => changePage(1, value)} label={t('搜索内容或运行 ID','Search records or run ID')}/>
      </div>
    </div>
    {!!checked.length && <div className="bar ops-selection">
      <strong>{t('已选择 ','Selected ')}{checked.length}</strong>
      <div className="tools">
        <button onClick={() => copy(checked)}><Copy/>{copyLabel}</button>
        <button onClick={() => downloadText(JSON.stringify(checked.map(i => i.value), null, 2), pool.name + '.json')}>
          <Download/>{t('导出','Export')}
        </button>
        <button className="danger" disabled={busy} onClick={() => remove(checked)}><Trash2/>{t('删除','Delete')}</button>
      </div>
    </div>}
    <div className="scroll" key={page + status + query}>
      {error ? <p role="alert" className="note bad">{error}</p>
        : !data ? <p role="status" className="p-5">{t('加载中…','Loading…')}</p>
        : !rows.length ? <Empty icon={total_count ? Search : FileUp}
          title={total_count ? t('没有匹配的记录','No matches') : t('这个数据池还没有记录','No records yet')}>
          {total_count ? <button onClick={() => changePage(1, '', '')}>{clearLabel}</button> :
            <button onClick={() => toggle(true)}><FileUp/>{t('粘贴数据或选择文件','Paste data or choose a file')}</button>}
        </Empty>
        : <PoolRecords rows={rows} busy={busy} selected={selected} select={select} inspect={inspect}
            copy={copy} remove={remove}/>}
    </div>
    {data && !error && <div className="ops-bottom bar">
      <small>{t('共 ','Total ')}{data.matches}{t(' 条',data.matches === 1 ? ' record' : ' records')}
        {!!rows.length && <span className="record-hint">{t(' · 点击内容查看或编辑',' · Click a record to view or edit')}</span>}
      </small>
      <div className="tools">
        <button className="icon-btn" aria-label={t('上一页','Previous page')} disabled={busy || data.page <= 1} onClick={() => changePage(data.page - 1)}><ChevronLeft/></button>
        <small>{data.page} / {data.pages}</small>
        <button className="icon-btn" aria-label={t('下一页','Next page')} disabled={busy || data.page >= data.pages} onClick={() => changePage(data.page + 1)}><ChevronRight/></button>
      </div>
    </div>}
    {record && <RecordDialog record={record} busy={busy} close={() => inspect(undefined)} copy={() => copy([record])}
      save={value => act(async () => {
        await api.editPoolItem(id, record.id, record.raw_text, value)
        inspect(undefined)
        notify(t('记录已更新','Record updated'), 'success')
      })}/>}
    {result && <OpsDialog icon={DatabaseZap} title={t('取用结果','Taken record')} close={() => setResult('')}>
      <pre className="ops-body scroll">{result}</pre>
    </OpsDialog>}
    {importing && <ImportRecords pool={pool} busy={busy} act={act} notify={notify}
      close={() => toggle(false)} done={() => { toggle(false); select([]); changePage(1, '', '') }}/>}
    {dialog}
  </div>
}
