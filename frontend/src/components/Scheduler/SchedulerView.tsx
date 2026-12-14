import { useEffect, useState } from 'react'
import { Empty, Operations, OpsDialog, Refresh, SearchBox, useConfirmation } from '../Operations'
import { CalendarClock, CalendarDays, Clock3, Pause, Pencil, Play, Plus, Timer, Trash2 } from 'lucide-react'
import { api } from '../../api/client'
import { t } from '../../locale'
import type { Schedule, Workflow } from '../../types'

interface Props {
  schedules: Schedule[]
  workflows: Workflow[]
  onRefresh: () => Promise<void>
  onNotify: (msg: string, level?: 'info' | 'success' | 'warn' | 'error') => void
}
const presets = [
  ['0 9 * * 1-5', t('工作日 09:00', 'Weekdays 09:00')],
  ['0 9 * * *', t('每天 09:00', 'Daily 09:00')],
  ['30 8 * * 1', t('周一 08:30', 'Mondays 08:30')],
  ['0 18 * * 1-5', t('工作日 18:00', 'Weekdays 18:00')],
  ['0 * * * *', t('每小时', 'Hourly')],
  ['*/5 * * * *', t('每 5 分钟', 'Every 5 minutes')],
]
const modes = {
  cron: t('周期计划', 'Recurring'),
  interval: t('固定间隔', 'Interval'),
  once: t('单次执行', 'Once'),
}
const filters = {
  all: t('全部', 'All'),
  active: t('已启用', 'Active'),
  paused: t('已暂停', 'Paused'),
  inactive: t('无下次运行', 'No upcoming run'),
}
const days = [t('一','Mo'), t('二','Tu'), t('三','We'), t('四','Th'), t('五','Fr'), t('六','Sa'), t('日','Su')]
const modeIcons = { interval: Timer, cron: CalendarDays, once: Clock3 }

function weekly(expr: string) {
  const match = /^(\d{1,2}) (\d{1,2}) \* \* (\*|1-5|[1-7](?:,[1-7])*)$/.exec(expr)
  if (!match || +match[1] > 59 || +match[2] > 23) return
  const time = match[2].padStart(2, '0') + ':' + match[1].padStart(2, '0')
  const selected = match[3] === '*' ? [1,2,3,4,5,6,7] : match[3] === '1-5' ? [1,2,3,4,5] : match[3].split(',').map(Number)
  return { time, selected }
}

function weeklyCron(time: string, selected: number[]) {
  const [hour, minute] = time.split(':').map(Number)
  const values = [...selected].sort().join(',')
  const weekdays = values === '1,2,3,4,5,6,7' ? '*' : values === '1,2,3,4,5' ? '1-5' : values
  return [minute, hour, '*', '*', weekdays].join(' ')
}

function status(s: Schedule) {
  return !s.enabled ? 'paused' : s.next_run_at ? 'active' : 'inactive'
}
function rule(s: Schedule) {
  if (s.trigger_type === 'interval') return t('每 ', 'Every ') + s.interval_seconds + ' s'
  if (s.trigger_type === 'once') return s.run_at?.replace('T', ' ')
  const pattern = weekly(s.cron_expr || '')
  if (!pattern) return presets.find(([v]) => v === s.cron_expr)?.[1] || s.cron_expr
  const labels = pattern.selected.join(',') === '1,2,3,4,5,6,7' ? t('每天','Daily')
    : pattern.selected.join(',') === '1,2,3,4,5' ? t('工作日','Weekdays')
      : t('周','') + pattern.selected.map(d => days[d - 1]).join(t('、',', '))
  return labels + ' ' + pattern.time
}

export function SchedulerView({ schedules, workflows, onRefresh, onNotify }: Props) {
  const { ask, dialog } = useConfirmation()
  const [mode, setMode] = useState('')
  const [filter, setFilter] = useState('all')
  const [query, setQuery] = useState('')
  const [editing, setEditing] = useState<Schedule | null | undefined>()
  const [busy, setBusy] = useState(false)
  const rows = [...schedules].sort((a, b) =>
    a.next_run_at && b.next_run_at
      ? a.next_run_at.localeCompare(b.next_run_at)
      : Number(!!b.next_run_at) - Number(!!a.next_run_at),
  )
  const visible = rows.filter(
    (s) =>
      (filter === 'all' || status(s) === filter) && (!mode || s.trigger_type === mode) &&
      [s.name, s.workflow_name, s.cron_expr].join(' ').toLowerCase().includes(query.trim().toLowerCase()),
  )
  async function act(fn: () => Promise<unknown>, message: string) {
    if (busy) return
    setBusy(true)
    try {
      await fn()
      await onRefresh()
      onNotify(message, 'success')
      return true
    } catch (e: any) {
      onNotify(e.message, 'error')
    } finally {
      setBusy(false)
    }
  }
  const reset = () => { setFilter('all'); setQuery(''); setMode('') }
  const remove = t('删除计划','Delete schedule')
  const run = t('立即运行','Run now')
  const newLabel = t('新建计划','New schedule')
  return <Operations title={t('定时任务','Schedules')} icon={CalendarClock} actions={<>
    <Refresh busy={busy} onClick={() => act(async () => {}, t('已刷新','Refreshed'))}/>
    <button className="primary" disabled={busy} onClick={() => setEditing(null)}><Plus/>{newLabel}</button>
  </>}>
    <div className="ops-panel schedules">
      <div className="ops-section bar">
        <div className="segments">
          {Object.entries(filters).map(([key,label]) => <button key={key} aria-pressed={filter === key}
            onClick={() => setFilter(key)}>{label} <span>{key === 'all' ? rows.length : rows.filter(s => status(s) === key).length}</span></button>)}
        </div>
        <div className="tools grow justify-end">
          <SearchBox label={t('搜索计划、流程或 Cron 表达式','Search schedule, workflow or cron')} value={query} change={setQuery}/>
          <select aria-label={t('计划类型','Schedule type')} value={mode} onChange={e => setMode(e.target.value)}>
            <option value="">{t('全部类型','All types')}</option>
            {Object.entries(modes).map(([key,label]) => <option key={key} value={key}>{label}</option>)}
          </select>
        </div>
      </div>
      <div className="scroll">
        {!visible.length ? <Empty icon={CalendarClock} title={rows.length ? t('没有匹配的计划','No matches') : t('还没有定时任务','No schedules yet')}>
          {rows.length ? <button onClick={reset}>{t('清除筛选','Clear filters')}</button>
            : <p>{t('新建计划，让已保存的流程按时运行。','Add a schedule for a saved workflow.')}</p>}
        </Empty> : <>
          <div className="schedule-row schedule-heading">
            <span>{t('计划 / 流程','Schedule / Workflow')}</span><span>{t('触发规则','Rule')}</span>
            <span>{t('下次执行 ↑','Next run ↑')}</span><span>{t('操作','Actions')}</span>
          </div>
          {visible.map(s => {
            const Icon = modeIcons[s.trigger_type]
            return <article key={s.id} className="schedule-row">
              <div className="flex items-center gap-3 min-w-0">
                <span className="tile" data-icon={s.trigger_type}><Icon size={17}/></span>
                <div className="min-w-0">
                  <strong title={s.name} className="block truncate">{s.name}</strong>
                  <small className="block truncate" title={s.workflow_name}>{s.workflow_name}</small>
                </div>
              </div>
              <div>
                <div title={s.cron_expr || ''}>{rule(s)}</div>
                <small>{modes[s.trigger_type]}{s.prevent_overlap && t(' · 防重叠',' · Skip overlaps')}</small>
              </div>
              <div>
                {s.enabled && s.next_run_at ? <strong className="next-run" title={filters.active}><span className="next-label">{t('下次执行 ','Next run ')}</span>{s.next_run_at}</strong> :
                  <span className={'badge ' + (s.enabled ? 'warn' : '')}>{filters[status(s)]}</span>}
                {s.last_run_at && <small className="block">{t('上次 ', 'Last ')}{s.last_run_at}</small>}
              </div>
              <div className="tools">
                <button className="ghost" disabled={busy} onClick={() => setEditing(s)}><Pencil/>{t('编辑','Edit')}</button>
                <button disabled={busy} onClick={() => act(() => api.updateSchedule(s.id, { enabled: !s.enabled }),
                  s.enabled ? t('计划已暂停','Paused') : t('计划已启用','Enabled'))}>
                  {s.enabled ? <Pause/> : <CalendarClock/>}{s.enabled ? t('暂停','Pause') : t('启用','Enable')}
                </button>
                <button title={run} aria-label={run} className="icon-btn" disabled={busy}
                  onClick={() => ask(run, s.name + ' · ' + t('立即执行此流程？','Run this workflow now?'),
                    () => act(() => api.runWorkflow(s.workflow_id, { variables: s.variables }), t('已提交执行','Run requested')), false)}>
                  <Play/>
                </button>
                <button className="icon-btn ghost danger" title={remove} aria-label={remove} disabled={busy}
                  onClick={() => ask(remove, t('删除计划？ ','Delete schedule? ') + s.name,
                    () => act(() => api.deleteSchedule(s.id), t('已删除','Deleted')))}><Trash2/></button>
              </div>
            </article>
          })}
        </>}
      </div>
      <div className="ops-bottom bar"><small className="tools"><Clock3 size={14}/>
        {t('按工作台电脑的本地时间执行，请保持开机。','Schedules use the host PC’s local time. Keep it awake.')}
      </small><small>{t('共 ','Total ')}{visible.length}</small></div>
    </div>
    {editing !== undefined && <ScheduleForm value={editing} workflows={workflows} busy={busy} close={() => setEditing(undefined)}
      save={async data => {
        const ok = await act(() => editing ? api.updateSchedule(editing.id, data) : api.createSchedule(data),
          t('计划已保存','Schedule saved'))
        if (ok) { setEditing(undefined); reset() }
      }}/>}
    {dialog}
  </Operations>
}

function ScheduleForm({
  value,
  workflows,
  save,
  busy,
  close,
}: {
  value: Schedule | null
  workflows: Workflow[]
  save: (data: Partial<Schedule>) => Promise<void>
  busy: boolean
  close: () => void
}) {
  const [workflow, setWorkflow] = useState(value?.workflow_id || '')
  const [name, setName] = useState(value?.name || '')
  const [mode, setMode] = useState<Schedule['trigger_type']>(value?.trigger_type || 'cron')
  const [cron, setCron] = useState(value?.cron_expr || presets[0][0])
  const [seconds, setSeconds] = useState(value?.interval_seconds || 300)
  const [once, setOnce] = useState(value?.run_at?.replace(' ', 'T') || '')
  const [overlap, setOverlap] = useState(value?.prevent_overlap ?? true)
  const [vars, setVars] = useState(JSON.stringify(value?.variables || {}, null, 2))
  const [error, setError] = useState('')
  const [preview, setPreview] = useState<{ expr: string; next_times: string[]; valid: boolean }>()
  const id = workflow || workflows[0]?.id
  useEffect(() => {
    if (mode !== 'cron') return
    let valid = true
    setPreview(undefined)
    const timer = setTimeout(async () => {
      try {
        const data = await api.cronPreview(cron, 5)
        if (valid) setPreview({ ...data, expr: cron })
      } catch {
        if (valid) setPreview({ expr: cron, valid: false, next_times: [] })
      }
    }, 220)
    return () => {
      valid = false
      clearTimeout(timer)
    }
  }, [cron, mode])
  const pattern = weekly(cron)
  const ready = mode !== 'cron' || (preview?.valid && preview.expr === cron)
  return (
    <OpsDialog title={value ? t('编辑计划','Edit schedule') : t('新建计划','New schedule')}
      icon={CalendarClock} close={close} busy={busy} variant="schedule-form">
    <form
      onSubmit={(e) => {
        e.preventDefault()
        if (!id || busy || !ready) return
        let variables
        try {
          variables = JSON.parse(vars || '{}')
          if (!variables || Array.isArray(variables) || typeof variables !== 'object') throw Error()
        } catch {
          setError(t('变量必须是 JSON 对象', 'Enter a JSON object for variables'))
          return
        }
        setError('')
        void save({
          ...(value ? {} : { workflow_id: id }),
          name: name.trim() || workflows.find((w) => w.id === id)?.name || 'Schedule',
          enabled: value?.enabled ?? true,
          trigger_type: mode,
          variables,
          prevent_overlap: overlap,
          cron_expr: mode === 'cron' ? cron.trim() : null,
          interval_seconds: mode === 'interval' ? seconds : null,
          run_at: mode === 'once' ? once : null,
        })
      }}
    >
      <div className="ops-body stack scroll">
      <div className="two">
        <label className="field">
          {t('执行流程', 'Workflow')}
          <select required disabled={!!value} value={id || ''} onChange={(e) => setWorkflow(e.target.value)}>
            {!workflows.length && <option value="">{t('请先创建流程', 'Create a workflow first')}</option>}
            {workflows.map((w) => (
              <option key={w.id} value={w.id}>
                {w.name}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          {t('计划名称', 'Schedule name')}
          <input
            value={name}
            placeholder={t('默认使用流程名称', 'Defaults to workflow name')}
            onChange={(e) => setName(e.target.value)}
          />
        </label>
      </div>
      <div className="segments">
        {(Object.keys(modes) as Array<keyof typeof modes>).map((k) => (
          <button key={k} type="button" aria-pressed={k === mode} onClick={() => setMode(k)}>
            {modes[k]}
          </button>
        ))}
      </div>
      {mode === 'cron' ? (
        <>
          <div className="tools">
            {presets.map(([v, l]) => (
              <button type="button" key={v} aria-pressed={cron === v} onClick={() => setCron(v)}>
                {l}
              </button>
            ))}
          </div>
          {pattern && <div className="tools">
            <input aria-label={t('每天执行时间','Time of day')} type="time" value={pattern.time}
              onChange={e => { if (e.target.value) setCron(weeklyCron(e.target.value, pattern.selected)) }}/>
            <div className="tools weekdays">
              {days.map((day,index) => {
                const n = index + 1
                const picked = pattern.selected.includes(n)
                return <button key={n} type="button" aria-pressed={picked} aria-label={t('周','') + day}
                  disabled={picked && pattern.selected.length === 1}
                  onClick={() => setCron(weeklyCron(pattern.time, picked ? pattern.selected.filter(d => d !== n) : [...pattern.selected,n]))}>{day}</button>
              })}
            </div>
          </div>}
          <label className="field">
            {t(
              'Cron 表达式 · 分 时 日 月 周（可在开头加秒）',
              'Cron · minute hour day month weekday (optional seconds first)',
            )}
            <input required value={cron} onChange={(e) => setCron(e.target.value)} />
          </label>
          <div className={'note ' + (preview && !ready ? 'bad' : 'info')}>
            <strong>{t('未来 5 次执行', 'Next 5 runs')}</strong>
            <div className="time-preview">
              {!preview
                ? '…'
                : ready
                  ? preview.next_times.map(time => <span key={time}>{time.slice(0,10)}<b>{time.slice(11)}</b></span>)
                  : t('无法生成执行时间，请检查规则', 'Unable to preview this rule')}
            </div>
          </div>
        </>
      ) : mode === 'once' ? (
        <label className="field">
          {t('执行时间', 'Run at')}
          <input type="datetime-local" required step="1" value={once} onChange={(e) => setOnce(e.target.value)} />
        </label>
      ) : (
        <label className="field">
          {t('间隔秒数（至少 5 秒）', 'Interval in seconds (minimum 5)')}
          <input
            type="number"
            min={5}
            required
            value={seconds || ''}
            onChange={(e) => setSeconds(Number(e.target.value))}
          />
        </label>
      )}
      <label className="tools">
        <input type="checkbox" checked={overlap} onChange={(e) => setOverlap(e.target.checked)} />
        {t('流程仍在运行时跳过本次执行', 'Skip if the workflow is already running')}
      </label>
      <details>
        <summary>{t('运行变量', 'Run variables')} · JSON</summary>
        <textarea className="wide font-mono" rows={5} value={vars} onChange={(e) => setVars(e.target.value)} />
      </details>
      {error && <p role="alert" className="note bad">{error}</p>}
      </div>
      <div className="ops-bottom tools justify-end">
        <button type="button" disabled={busy} onClick={close}>
          {t('取消', 'Cancel')}
        </button>
        <button className="primary" disabled={!id || busy || !ready}>
          {t('保存计划', 'Save schedule')}
        </button>
      </div>
    </form>
    </OpsDialog>
  )
}
