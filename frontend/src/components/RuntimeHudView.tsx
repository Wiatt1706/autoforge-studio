import { useCallback, useEffect, useState } from 'react'
import {
  Activity,
  ExternalLink,
  Pause,
  Play,
  RotateCcw,
  SkipForward,
  Square,
} from 'lucide-react'
import { api, createEventSocket } from '../api/client'
import { t } from '../locale'
import type { ActiveRunInfo, DashboardStats } from '../types'

function statusLabel(run: ActiveRunInfo): { text: string; tone: string } {
  if (run.paused) {
    if (run.paused_reason === 'error') {
      return { text: t('异常暂停', 'Error paused'), tone: 'bg-rose-500/20 text-rose-200 border-rose-400/40' }
    }
    if (run.paused_reason === 'human_intervention') {
      return { text: t('人工接管', 'Human handoff'), tone: 'bg-amber-500/20 text-amber-200 border-amber-400/40' }
    }
    return { text: t('已暂停', 'Paused'), tone: 'bg-amber-500/20 text-amber-200 border-amber-400/40' }
  }
  if (run.waiting) {
    return { text: t('等待中', 'Waiting'), tone: 'bg-sky-500/20 text-sky-200 border-sky-400/40' }
  }
  return { text: t('执行中', 'Running'), tone: 'bg-emerald-500/20 text-emerald-200 border-emerald-400/40' }
}

function progressPercent(run: ActiveRunInfo): number {
  const total = Number(run.step_total || 0)
  const idx = Number(run.step_index || 0)
  if (total <= 0 || idx <= 0) return 0
  return Math.max(4, Math.min(100, Math.round((idx / total) * 100)))
}

export function RuntimeHudView() {
  const [stats, setStats] = useState<DashboardStats | null>(null)
  const [busyKey, setBusyKey] = useState('')
  const [connected, setConnected] = useState(false)
  const [errorMsg, setErrorMsg] = useState('')

  const refresh = useCallback(async () => {
    try {
      const next = await api.getStats()
      setStats(next)
      setErrorMsg('')
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : t('获取运行状态失败', 'Failed to fetch runtime state'))
    }
  }, [])

  useEffect(() => {
    void refresh()
    let ws: WebSocket | null = null
    let closed = false
    let reconnectTimer: number | null = null

    const connect = () => {
      if (closed) return
      ws = createEventSocket(evt => {
        if (evt.type === 'run_started' || evt.type === 'run_finished') {
          void refresh()
          return
        }
        if (['run_progress', 'step_started', 'step_finished', 'debug_paused'].includes(evt.type)) {
          const data = evt.data || {}
          const runId = String(data.run_id || '')
          setStats(prev => {
            if (!prev?.active_runs) return prev
            return {
              ...prev,
              active_runs: prev.active_runs.map(run => {
                if (run.run_id !== runId) return run
                if (evt.type === 'run_progress' || evt.type === 'step_started' || evt.type === 'debug_paused') {
                  return {
                    ...run,
                    current_step_id: data.current_step_id ?? data.step_id ?? run.current_step_id,
                    current_step_name: data.current_step_name ?? data.step_name ?? run.current_step_name,
                    step_index: data.step_index ?? run.step_index,
                    step_total: data.step_total ?? run.step_total,
                    step_context: data.step_context ?? run.step_context,
                    step_hint: data.step_hint ?? run.step_hint,
                    waiting: data.waiting ?? run.waiting,
                    paused: evt.type === 'debug_paused' ? true : Boolean(data.paused),
                    paused_reason: evt.type === 'debug_paused' ? data.reason : data.paused_reason,
                    last_error: data.error ?? data.last_error ?? run.last_error,
                  }
                }
                return run
              }),
            }
          })
          if (evt.type === 'debug_paused') {
            void refresh()
          }
        }
      })
      ws.onopen = () => setConnected(true)
      ws.onclose = () => {
        setConnected(false)
        if (!closed) {
          reconnectTimer = window.setTimeout(connect, 2000)
        }
      }
      ws.onerror = () => setConnected(false)
    }

    connect()
    const poll = window.setInterval(() => void refresh(), 5000)
    return () => {
      closed = true
      if (reconnectTimer !== null) window.clearTimeout(reconnectTimer)
      window.clearInterval(poll)
      try {
        ws?.close()
      } catch {
        // ignore close errors
      }
    }
  }, [refresh])

  const runAction = async (key: string, fn: () => Promise<unknown>) => {
    setBusyKey(key)
    try {
      await fn()
      await refresh()
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : t('操作失败', 'Action failed'))
    } finally {
      setBusyKey('')
    }
  }

  const activeRuns = stats?.active_runs ?? []
  const queuedCount = stats?.queue?.queued_count ?? 0

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 p-3 flex flex-col gap-2.5 select-none">
      <header className="flex items-center justify-between gap-2 px-3 py-2 rounded-xl bg-slate-900/90 border border-slate-800">
        <div className="flex items-center gap-2 min-w-0">
          <span className={`w-2 h-2 rounded-full shrink-0 ${connected ? 'bg-emerald-400 animate-pulse' : 'bg-amber-400'}`} />
          <Activity className="w-4 h-4 text-emerald-400 shrink-0" />
          <span className="text-xs font-semibold tracking-wide truncate">
            {t('Runfold 运行监控 HUD', 'Runfold Runtime HUD')}
          </span>
          <span className="px-1.5 py-0.5 rounded bg-slate-800 text-[10px] text-slate-300 shrink-0">
            {activeRuns.length} {t('运行中', 'active')}
            {queuedCount > 0 ? ` · ${queuedCount} ${t('排队', 'queued')}` : ''}
          </span>
        </div>
        <div className="flex items-center gap-1.5 shrink-0">
          {activeRuns.length > 0 && (
            <button
              type="button"
              disabled={!!busyKey}
              onClick={() => void runAction('stop-all', () => api.stopAllRuns())}
              className="px-2 py-1 rounded-lg bg-rose-600/90 hover:bg-rose-500 text-white text-[11px] font-medium inline-flex items-center gap-1 disabled:opacity-50"
            >
              <Square className="w-3 h-3" />
              {t('全停', 'Stop All')}
            </button>
          )}
          <a
            href="/"
            target="_blank"
            rel="noreferrer"
            title={t('打开桌面工作台', 'Open Desktop Studio')}
            className="p-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300"
          >
            <ExternalLink className="w-3.5 h-3.5" />
          </a>
        </div>
      </header>

      {errorMsg && (
        <div className="px-3 py-1.5 rounded-lg bg-rose-950/70 border border-rose-700/50 text-[11px] text-rose-200">
          {errorMsg}
        </div>
      )}

      {activeRuns.length === 0 ? (
        <div className="flex-1 flex flex-col items-center justify-center rounded-xl bg-slate-900/60 border border-slate-800/80 p-5 text-center gap-1.5">
          <div className="text-xs font-medium text-slate-300">
            {t('当前没有正在执行的流程', 'No active workflows running')}
          </div>
          <div className="text-[11px] text-slate-500">
            {t('按 Alt+Space 呼出语音胶囊，或在工作台发起执行。', 'Press Alt+Space for Spotlight voice, or start a run in Studio.')}
          </div>
        </div>
      ) : (
        <div className="flex flex-col gap-2">
          {activeRuns.map(run => {
            const st = statusLabel(run)
            const pct = progressPercent(run)
            const isBusy = busyKey.startsWith(run.run_id) || busyKey === 'stop-all'
            return (
              <div
                key={run.run_id}
                className="rounded-xl bg-slate-900/90 border border-slate-800 px-3 py-2.5 flex flex-col gap-2"
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="min-w-0 flex items-center gap-2">
                    <span className="text-xs font-semibold text-white truncate">{run.workflow_name}</span>
                    <span className="px-1.5 py-0.5 rounded bg-slate-800 text-[10px] text-slate-300 shrink-0">
                      {run.lane === 'parallel_background' ? t('后台', 'BG') : t('桌面', 'Desktop')}
                    </span>
                  </div>
                  <div className="flex items-center gap-1.5 shrink-0">
                    <span className={`px-1.5 py-0.5 rounded border text-[10px] font-medium ${st.tone}`}>
                      {st.text}
                    </span>
                    <span className="text-[10px] text-slate-400 tabular-nums">{Math.round(run.elapsed_sec)}s</span>
                  </div>
                </div>

                <div className="flex flex-col gap-1">
                  <div className="flex items-center justify-between gap-2 text-[11px] text-slate-300">
                    <span className="truncate">{run.current_step_name || t('准备步骤…', 'Preparing step…')}</span>
                    {run.step_total ? (
                      <span className="text-[10px] text-slate-400 tabular-nums shrink-0">
                        {run.step_index ?? 0}/{run.step_total}
                      </span>
                    ) : null}
                  </div>
                  {pct > 0 && (
                    <div className="h-1 rounded-full bg-slate-800 overflow-hidden">
                      <div
                        className={`h-full transition-all ${run.paused ? 'bg-amber-400' : 'bg-emerald-400'}`}
                        style={{ width: `${pct}%` }}
                      />
                    </div>
                  )}
                  {(run.last_error || run.step_context) && (
                    <div className={`text-[10px] truncate ${run.last_error ? 'text-rose-300' : 'text-slate-400'}`}>
                      {run.last_error || run.step_context}
                    </div>
                  )}
                </div>

                <div className="flex items-center justify-end gap-1.5 pt-0.5">
                  {run.paused ? (
                    <>
                      <button
                        type="button"
                        disabled={isBusy}
                        onClick={() => void runAction(`${run.run_id}-resume`, () => api.resumeRun(run.run_id))}
                        className="px-2 py-1 rounded-lg bg-emerald-600/90 hover:bg-emerald-500 text-white text-[11px] inline-flex items-center gap-1 disabled:opacity-50"
                      >
                        <Play className="w-3 h-3" />
                        {t('继续', 'Resume')}
                      </button>
                      {run.paused_reason === 'error' && (
                        <>
                          <button
                            type="button"
                            disabled={isBusy}
                            onClick={() => void runAction(`${run.run_id}-retry`, () => api.retryStepRun(run.run_id))}
                            className="px-2 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 text-[11px] inline-flex items-center gap-1 disabled:opacity-50"
                          >
                            <RotateCcw className="w-3 h-3" />
                            {t('重试', 'Retry')}
                          </button>
                          <button
                            type="button"
                            disabled={isBusy}
                            onClick={() => void runAction(`${run.run_id}-skip`, () => api.skipStepRun(run.run_id))}
                            className="px-2 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 text-[11px] inline-flex items-center gap-1 disabled:opacity-50"
                          >
                            <SkipForward className="w-3 h-3" />
                            {t('跳过', 'Skip')}
                          </button>
                        </>
                      )}
                    </>
                  ) : (
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => void runAction(`${run.run_id}-pause`, () => api.pauseRun(run.run_id))}
                      className="px-2 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 text-[11px] inline-flex items-center gap-1 disabled:opacity-50"
                    >
                      <Pause className="w-3 h-3" />
                      {t('暂停', 'Pause')}
                    </button>
                  )}
                  <button
                    type="button"
                    disabled={isBusy}
                    onClick={() => void runAction(`${run.run_id}-stop`, () => api.stopRun(run.run_id))}
                    className="px-2 py-1 rounded-lg bg-rose-950/90 hover:bg-rose-900 border border-rose-700/50 text-rose-200 text-[11px] inline-flex items-center gap-1 disabled:opacity-50"
                  >
                    <Square className="w-3 h-3" />
                    {t('停止', 'Stop')}
                  </button>
                </div>
              </div>
            )
          })}
        </div>
      )}
    </div>
  )
}
