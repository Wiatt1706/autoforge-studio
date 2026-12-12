import { useEffect, useState } from 'react'
import { ArrowUpToLine, Copy, Download, History, RefreshCw, Trash2, X } from 'lucide-react'
import { api } from '../../api/client'
import { t } from '../../locale'
import type { ExecutionQueueInfo, RunRecord } from '../../types'

interface Props {
  runs: RunRecord[]
  queue?: ExecutionQueueInfo
  selectedRunId: string | null
  onSelectRun: (id: string) => void
  onEdit: (id: string) => void
  onRefresh: () => Promise<void>
  onNotify: (msg: string, level?: 'info' | 'success' | 'warn' | 'error') => void
}

const states: Record<string, string> = {
  all: t('全部状态', 'All statuses'),
  completed: t('成功', 'Succeeded'),
  failed: t('失败', 'Failed'),
  running: t('运行中', 'Running'),
  stopped: t('已停止', 'Stopped'),
  queued: t('排队中', 'Queued'),
}
function badge(status: string) {
  const tone = status === 'completed' ? 'ok' : status === 'failed' ? 'bad' : status === 'running' ? 'info' : ''
  return <span className={'badge ' + tone}>{states[status] || status}</span>
}
function duration(ms: number) {
  if (!ms) return '—'
  return ms < 1000
    ? ms + ' ms'
    : ms < 60000
      ? (ms / 1000).toFixed(1) + ' s'
      : Math.floor(ms / 60000) + ' min ' + Math.floor((ms % 60000) / 1000) + ' s'
}

export function RunsView({ runs, queue, selectedRunId, onSelectRun, onRefresh, onNotify, onEdit }: Props) {
  const [selected, select] = useState(selectedRunId)
  const [showDetail, show] = useState(false)
  const [detail, setDetail] = useState<RunRecord | null>(null)
  const [shot, setShot] = useState(false)
  const [state, setState] = useState('all')
  const [search, setSearch] = useState('')
  const [level, setLevel] = useState('all')
  const [query, setQuery] = useState('')
  const [date, setDate] = useState('')
  const [loadError, setLoadError] = useState('')
  const [busy, setBusy] = useState(false)
  const [limit, setLimit] = useState(60)
  const [older, setOlder] = useState<RunRecord[]>([])
  const [revision, reload] = useState(0)
  useEffect(() => {
    let alive = true
    if (limit > 60)
      api
        .listRuns(limit)
        .then((data) => {
          if (alive) setOlder(data)
        })
        .catch((e) => {
          if (alive) onNotify(e.message, 'error')
        })
    return () => {
      alive = false
    }
  }, [limit, runs, onNotify])
  const ids = new Set(runs.map((r) => r.id))
  const records = [...runs, ...older.filter((r) => !ids.has(r.id))]
  const shown = records.filter(
    (r) =>
      (state === 'all' || r.status === state) &&
      (!date || r.started_at?.startsWith(date)) &&
      [r.workflow_name, r.id, r.trigger_type, r.error_message]
        .join(' ')
        .toLowerCase()
        .includes(search.trim().toLowerCase()),
  )
  const current = shown.find((r) => r.id === selected) || shown[0]
  const id = current?.id
  useEffect(() => {
    setLevel('all')
    setQuery('')
    setShot(false)
  }, [id])
  useEffect(() => {
    let alive = true
    let timer: number
    async function load() {
      if (!id) return
      try {
        const data = await api.getRun(id)
        if (!alive) return
        setDetail(data)
        setLoadError('')
        if (data.status === 'running' || data.status === 'queued') timer = window.setTimeout(load, 1800)
      } catch (e: any) {
        if (alive) setLoadError(e.message)
      }
    }
    setLoadError('')
    void load()
    return () => {
      alive = false
      clearTimeout(timer)
    }
  }, [id, current?.status, revision])
  const run = detail?.id === id ? detail : null
  const logs = (run?.logs || []).filter(
    (l) =>
      (level === 'all' || l.level === level || (level === 'warn' && l.level === 'error')) &&
      [l.message, l.step_name, l.step_id].join(' ').toLowerCase().includes(query.trim().toLowerCase()),
  )
  const logText = () =>
    logs.map((l) => [l.timestamp, l.level, l.step_name, l.message].filter(Boolean).join('  ')).join('\n')
  async function act(fn: () => Promise<unknown>) {
    if (busy) return
    setBusy(true)
    try {
      await fn()
      await onRefresh()
      reload((n) => n + 1)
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
          <h2>{t('运行记录', 'Run history')}</h2>
          <div className="tools">
            <small>
              {t('最近 ', 'Latest ')}
              {records.length}
            </small>
            <button
              aria-pressed={state === 'failed'}
              onClick={() => {
                setState(state === 'failed' ? 'all' : 'failed')
                show(false)
              }}
            >
              {t('失败', 'Failed')} · {records.filter((r) => r.status === 'failed').length}
            </button>
            <button disabled={busy} onClick={() => act(async () => {})}>
              <RefreshCw />
              {t('刷新', 'Refresh')}
            </button>
          </div>
        </div>
        {queue && (
          <details className="card" open={queue.queued_count > 0}>
            <summary>
              {t('运行队列', 'Queue')} · {queue.queued_count}　
              <small>
                {t('桌面', 'Desktop')}{' '}
                {queue.desktop_busy ? queue.desktop_workflow_name || t('占用', 'Busy') : t('空闲', 'Idle')}　
                {t('后台', 'Workers')} {queue.background_running}/{queue.max_background_workers}
              </small>
            </summary>
            {queue.queued?.map((job, i) => (
              <div className="line bar" key={job.run_id}>
                <span>
                  {i + 1}. {job.workflow_name} · {job.wait_sec}s · {job.lane}
                </span>
                <div className="tools">
                  <button disabled={busy} onClick={() => act(() => api.boostQueuedRun(job.run_id))}>
                    <ArrowUpToLine />
                    {t('优先执行', 'Prioritize')}
                  </button>
                  <button disabled={busy} onClick={() => act(() => api.cancelQueuedRun(job.run_id))}>
                    {t('取消排队', 'Cancel')}
                  </button>
                </div>
              </div>
            ))}
          </details>
        )}
        <div className="split">
          <div className={'card sticky-list stack ' + (showDetail ? 'max-md:!hidden' : '')}>
            <input
              type="search"
              placeholder={t('搜索流程、错误、来源或 ID', 'Search workflows, errors or IDs')}
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
            <div className="tools">
              <select
                className="grow"
                aria-label={t('运行状态', 'Status')}
                value={state}
                onChange={(e) => setState(e.target.value)}
              >
                {Object.entries(states).map(([key, label]) => (
                  <option key={key} value={key}>
                    {label}
                  </option>
                ))}
              </select>
              <input
                type="date"
                className="grow"
                aria-label={t('执行日期', 'Run date')}
                value={date}
                onChange={(e) => setDate(e.target.value)}
              />
            </div>
            <div>
              {shown.map((r) => (
                <button
                  key={r.id}
                  className={'row ' + (id === r.id ? 'selected' : '')}
                  onClick={() => {
                    select(r.id)
                    onSelectRun(r.id)
                    show(true)
                  }}
                >
                  <span className="bar">
                    <strong>{r.workflow_name}</strong>
                    {badge(r.status)}
                  </span>
                  <small>
                    {r.started_at} · {duration(r.duration_ms)}
                  </small>
                </button>
              ))}
              {!shown.length && (
                <div className="empty">
                  <History />
                  {t('暂无匹配记录', 'No matching runs')}
                </div>
              )}
            </div>
            {records.length >= limit && (
              <button onClick={() => setLimit((n) => n + 60)}>{t('加载更多', 'Load more')}</button>
            )}
          </div>
          <div className={'stack ' + (!showDetail ? 'max-md:!hidden' : '')}>
            <div className="md:hidden">
              <button onClick={() => show(false)}>{t('← 返回运行记录', '← Back to history')}</button>
            </div>
            {loadError && <div className="note bad">{loadError}</div>}
            {!run ? (
              <div className="card empty">
                {id ? t('载入详情…', 'Loading details…') : t('请选择记录', 'Select a run')}
              </div>
            ) : (
              <div className="stack" key={id}>
                <div className="card stack">
                  <div className="bar">
                    <h3>{run.workflow_name}</h3>
                    {badge(run.status)}
                  </div>
                  <small>
                    {run.started_at} · {run.trigger_type} · {run.id}
                  </small>
                  <div className="tools">
                    {t('耗时', 'Duration')} {duration(run.duration_ms)}　{t('步骤', 'Steps')} {run.completed_steps}
                    /{run.total_steps} {run.current_step}
                  </div>
                  {run.error_message && <div className="bad note">{run.error_message}</div>}
                  <div className="tools">
                    <button className="primary" onClick={() => onEdit(run.workflow_id)}>
                      {t('打开流程', 'Open workflow')}
                    </button>
                    {run.status === 'running' && (
                      <>
                        <button disabled={busy} onClick={() => act(() => api.pauseRun(run.id))}>
                          {t('暂停', 'Pause')}
                        </button>
                        <button disabled={busy} onClick={() => act(() => api.resumeRun(run.id))}>
                          {t('继续', 'Resume')}
                        </button>
                        <button className="danger" onClick={() => act(() => api.stopRun(run.id))}>
                          {t('急停', 'Stop')}
                        </button>
                      </>
                    )}
                    {run.screenshot_path && (
                      <button onClick={() => setShot(true)}>{t('失败截图', 'Failure screenshot')}</button>
                    )}
                    {!['running', 'queued'].includes(run.status) && (
                      <button
                        className="danger"
                        disabled={busy}
                        onClick={() => {
                          if (confirm(t('永久删除这条记录和日志？', 'Permanently delete this run and its logs?')))
                            void act(async () => {
                              await api.deleteRun(run.id)
                              setOlder((old) => old.filter((r) => r.id !== run.id))
                              show(false)
                            })
                        }}
                      >
                        <Trash2 />
                        {t('删除', 'Delete')}
                      </button>
                    )}
                  </div>
                </div>
                <div className="card stack">
                  <div className="bar">
                    <h3>
                      {t('执行日志', 'Logs')} · {logs.length}
                    </h3>
                    <div className="tools">
                      <button
                        disabled={!logs.length}
                        onClick={async () => {
                          try {
                            await navigator.clipboard.writeText(logText())
                            onNotify(t('已复制', 'Copied'), 'success')
                          } catch {
                            onNotify(
                              t('复制失败，请下载日志', 'Clipboard unavailable. Download the log instead.'),
                              'warn',
                            )
                          }
                        }}
                      >
                        <Copy />
                        {t('复制', 'Copy')}
                      </button>
                      <button
                        disabled={!logs.length}
                        onClick={() => {
                          const a = document.createElement('a')
                          a.href = URL.createObjectURL(new Blob([logText()], { type: 'text/plain;charset=utf-8' }))
                          a.download = 'Runfold-' + run.id + '.log'
                          a.click()
                          setTimeout(() => URL.revokeObjectURL(a.href), 2000)
                        }}
                      >
                        <Download />
                        {t('导出', 'Export')}
                      </button>
                    </div>
                  </div>
                  <div className="tools">
                    <input
                      type="search"
                      className="grow"
                      placeholder={t('搜索日志内容或步骤', 'Search messages or steps')}
                      value={query}
                      onChange={(e) => setQuery(e.target.value)}
                    />
                    <select
                      value={level}
                      aria-label={t('日志级别', 'Log level')}
                      onChange={(e) => setLevel(e.target.value)}
                    >
                      <option value="all">{t('全部', 'All levels')}</option>
                      <option value="warn">{t('警告和错误', 'Warnings & errors')}</option>
                      <option value="error">{t('仅错误', 'Errors only')}</option>
                    </select>
                  </div>
                  <div className="scroll">
                    {logs.map((l, i) => (
                      <div className="log-line" key={l.id ?? i}>
                        <small>{l.timestamp?.slice(-8)}</small>
                        <span
                          className={
                            'badge ' +
                            (l.level === 'error'
                              ? 'bad'
                              : l.level === 'success'
                                ? 'ok'
                                : l.level === 'warn'
                                  ? 'warn'
                                  : '')
                          }
                        >
                          {l.level}
                        </span>
                        <div className="whitespace-pre-wrap">
                          {l.step_name && <strong>{l.step_name} · </strong>}
                          {l.message}
                        </div>
                      </div>
                    ))}
                    {!logs.length && <div className="empty">{t('暂无匹配日志', 'No matching logs')}</div>}
                  </div>
                </div>
                <details className="card">
                  <summary>{t('运行时变量快照', 'Variable snapshot')}</summary>
                  <pre>{JSON.stringify(run.variables, null, 2)}</pre>
                </details>
                {shot && run.screenshot_path && (
                  <div
                    className="fixed inset-0 z-50 grid place-items-center bg-black/70 p-6"
                    onClick={() => setShot(false)}
                  >
                    <button className="absolute top-4 right-4" aria-label={t('关闭', 'Close')}>
                      <X />
                    </button>
                    <img
                      className="max-h-[88vh]"
                      src={'/media/screenshots/' + run.screenshot_path}
                      alt={t('失败截图', 'Failure screenshot')}
                    />
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
