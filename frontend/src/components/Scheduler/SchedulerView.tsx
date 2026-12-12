import { useEffect, useState } from 'react'
import { CalendarClock, Pause, Pencil, Play, Plus, Trash2 } from 'lucide-react'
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
function status(s: Schedule) {
  return !s.enabled ? 'paused' : s.next_run_at ? 'active' : 'inactive'
}
function rule(s: Schedule) {
  if (s.trigger_type === 'interval') return t('每 ', 'Every ') + s.interval_seconds + ' s'
  if (s.trigger_type === 'once') return s.run_at?.replace('T', ' ')
  return presets.find(([v]) => v === s.cron_expr)?.[1] || s.cron_expr
}

export function SchedulerView({ schedules, workflows, onRefresh, onNotify }: Props) {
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
      (filter === 'all' || status(s) === filter) &&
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
  return (
    <div className="ops">
      <div className="wrap">
        <div className="bar">
          <div>
            <h2>{t('定时任务', 'Schedules')}</h2>
            <p>
              {t(
                '按工作台电脑的本地时间执行。运行时请保持电脑开机。',
                'Schedules use the host PC’s local time. Keep it awake for scheduled runs.',
              )}
            </p>
          </div>
          <button className="primary" disabled={busy || editing !== undefined} onClick={() => setEditing(null)}>
            <Plus />
            {t('新建计划', 'New schedule')}
          </button>
        </div>
        {editing !== undefined ? (
          <ScheduleForm
            key={editing?.id || 'new'}
            value={editing}
            workflows={workflows}
            busy={busy}
            close={() => setEditing(undefined)}
            save={async (data) => {
              const ok = await act(
                () => (editing ? api.updateSchedule(editing.id, data) : api.createSchedule(data)),
                t('计划已保存', 'Schedule saved'),
              )
              if (ok) {
                setEditing(undefined)
                setFilter('all')
                setQuery('')
              }
            }}
          />
        ) : (
          <>
            <div className="stats">
              {(['active', 'paused', 'inactive'] as const).map((key) => (
                <div key={key}>
                  <small>{filters[key]}</small>
                  <strong>{rows.filter((s) => status(s) === key).length}</strong>
                </div>
              ))}
            </div>
            <div className="card stack">
              <div className="tools">
                <input
                  type="search"
                  className="grow"
                  placeholder={t('搜索计划、流程或 Cron 表达式', 'Search schedule, workflow or cron')}
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                />
                <select
                  aria-label={t('计划状态', 'Schedule status')}
                  value={filter}
                  onChange={(e) => setFilter(e.target.value)}
                >
                  {Object.entries(filters).map(([k, v]) => (
                    <option key={k} value={k}>
                      {v}
                    </option>
                  ))}
                </select>
              </div>
              {!visible.length && (
                <div className="empty">
                  <CalendarClock />
                  <strong>
                    {rows.length ? t('没有匹配的计划', 'No matches') : t('还没有定时任务', 'No schedules yet')}
                  </strong>
                  {!rows.length && t('新建计划，让已保存的流程按时运行。', 'Add a schedule for a saved workflow.')}
                </div>
              )}
              {visible.map((s) => (
                <article key={s.id} className="record line">
                  <div>
                    <div className="tools">
                      <strong>{s.name}</strong>
                      <span className={'badge ' + (status(s) === 'active' ? 'ok' : s.enabled ? 'warn' : '')}>
                        {filters[status(s)]}
                      </span>
                    </div>
                    <p>
                      {s.workflow_name} · {rule(s)}
                    </p>
                    <small>{s.prevent_overlap && t('防止重叠运行', 'Skip overlapping runs')}</small>
                  </div>
                  <div>
                    <small>{t('下次执行', 'Next run')}</small>
                    <div className="font-medium tabular-nums">{s.next_run_at || '—'}</div>
                    {s.last_run_at && (
                      <small>
                        {t('上次 ', 'Last ')}
                        {s.last_run_at}
                      </small>
                    )}
                  </div>
                  <div className="tools">
                    <button disabled={busy} onClick={() => setEditing(s)}>
                      <Pencil />
                      {t('编辑', 'Edit')}
                    </button>
                    <button
                      disabled={busy}
                      onClick={() =>
                        act(
                          () => api.updateSchedule(s.id, { enabled: !s.enabled }),
                          s.enabled ? t('计划已暂停', 'Paused') : t('计划已启用', 'Enabled'),
                        )
                      }
                    >
                      {s.enabled ? <Pause /> : <Play />}
                      {s.enabled ? t('暂停', 'Pause') : t('启用', 'Enable')}
                    </button>
                    <button
                      disabled={busy}
                      onClick={() => {
                        if (confirm(t('立即执行此流程？', 'Run this workflow now?')))
                          void act(
                            () => api.runWorkflow(s.workflow_id, { variables: s.variables }),
                            t('已提交执行', 'Run requested'),
                          )
                      }}
                    >
                      {t('立即运行', 'Run now')}
                    </button>
                    <button
                      className="danger"
                      aria-label={t('删除计划', 'Delete schedule')}
                      disabled={busy}
                      onClick={() => {
                        if (confirm(t('删除计划？ ', 'Delete schedule? ') + s.name))
                          void act(() => api.deleteSchedule(s.id), t('已删除', 'Deleted'))
                      }}
                    >
                      <Trash2 />
                    </button>
                  </div>
                </article>
              ))}
            </div>
          </>
        )}
      </div>
    </div>
  )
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
  const ready = mode !== 'cron' || (preview?.valid && preview.expr === cron)
  return (
    <form
      className="card stack"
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
      <h3>{value ? t('编辑计划', 'Edit schedule') : t('新建计划', 'New schedule')}</h3>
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
      <div className="tools">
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
          <label className="field">
            {t(
              'Cron 表达式 · 分 时 日 月 周（可在开头加秒）',
              'Cron · minute hour day month weekday (optional seconds first)',
            )}
            <input required value={cron} onChange={(e) => setCron(e.target.value)} />
          </label>
          <div className={'note ' + (preview && !ready ? 'bad' : 'info')}>
            <strong>{t('未来 5 次执行', 'Next 5 runs')}</strong>
            <div className="tools">
              {!preview
                ? '…'
                : ready
                  ? preview.next_times.map((time) => <span key={time}>{time}</span>)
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
      {error && <p role="alert">{error}</p>}
      <div className="tools">
        <button className="primary" disabled={!id || busy || !ready}>
          {t('保存计划', 'Save schedule')}
        </button>
        <button type="button" disabled={busy} onClick={close}>
          {t('取消', 'Cancel')}
        </button>
      </div>
    </form>
  )
}
