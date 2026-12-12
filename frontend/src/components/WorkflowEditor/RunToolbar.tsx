import { useState } from 'react'
import { CircleDot, Crosshair, Pause, Play, RotateCcw, SkipForward, Square, StepForward } from 'lucide-react'
import { api } from '../../api/client'
import { cn } from '../../lib/utils'
import { t as tr } from '../../locale'
import type { ActiveRunInfo } from '../../types'
import { Button } from '../ui/button'

type Props = {
  run: ActiveRunInfo
  variables: Record<string, unknown>
  dirty: boolean
  save: () => Promise<unknown>
  locate: (stepId: string) => void
  notify: (msg: string, level: 'error' | 'success') => void
}

export function RunToolbar({ run, variables, dirty, save, locate, notify }: Props) {
  const [showVars, setShowVars] = useState(false)
  const [busy, setBusy] = useState(false)
  const [stopping, setStopping] = useState(false)
  const reason = run.paused_reason
  const error = reason === 'error'
  const approval = reason === 'approval'
  const canSkip = error || reason === 'breakpoint' || reason === 'step_over'
  const status = error ? tr('执行出错', 'Failed') : approval ? tr('等待审批', 'Approval pending')
    : reason === 'human_intervention' ? tr('人工介入', 'Manual input')
    : reason === 'breakpoint' ? tr('断点暂停', 'Breakpoint')
    : reason === 'step_over' ? tr('单步暂停', 'Stepping')
    : run.paused ? tr('已暂停', 'Paused') : run.waiting ? tr('等待就绪', 'Waiting') : tr('运行中', 'Running')
  const name = run.current_step_name || tr('准备执行', 'Starting')
  const progress = run.step_total ? Math.min(100, (run.step_index || 0) * 100 / run.step_total) : 0
  const seconds = Math.floor(run.elapsed_sec || 0)
  const time = [Math.floor(seconds / 60), seconds % 60].map(n => String(n).padStart(2, '0')).join(':')
  const description = [
    run.step_total && tr('步骤 ', 'Step ') + run.step_index + '/' + run.step_total,
    run.step_context, time,
  ].filter(Boolean).join('  ·  ')
  const blocked = busy || stopping

  async function send(action: (id: string) => Promise<{ ok: boolean }>) {
    const stop = action === api.stopRun
    if (stopping || (busy && !stop)) return
    const setPending = stop ? setStopping : setBusy
    setPending(true)
    try {
      if (action === api.retryStepRun && dirty && !(await save())) return
      const response = await action(run.run_id)
      if (!response.ok) throw new Error(tr('运行状态已变化，请检查当前步骤', 'Run state changed. Check the current step.'))
      if (action === api.takeoverRecordRun) notify(tr('已接管续录，按 Esc 完成', 'Recording. Press Esc to finish.'), 'success')
    } catch (e) {
      notify(e instanceof Error ? e.message : String(e), 'error')
    } finally {
      setPending(false)
    }
  }

  return <section aria-label={tr('运行工具栏', 'Run controls')}
    className="relative shrink-0 border-b border-slate-200/80 bg-white/75 px-3 py-2.5 shadow-sm backdrop-blur-xl">
    <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
      <button type="button" disabled={!run.current_step_id} onClick={() => run.current_step_id && locate(run.current_step_id)}
        title={tr('定位当前步骤', 'Locate step') + ' · ' + name}
        className="flex min-w-0 flex-1 basis-56 items-center gap-2 rounded-lg text-left enabled:hover:bg-slate-100/70">
        <span className={cn('shrink-0 rounded-lg px-2 py-1 text-xs font-semibold',
          error ? 'bg-red-50 text-red-700' : run.paused || approval ? 'bg-amber-50 text-amber-800'
            : run.waiting ? 'bg-violet-50 text-violet-700' : 'bg-blue-50 text-blue-700')}>{status}</span>
        <span className="min-w-0">
          <span className="flex items-center gap-1 text-xs font-semibold text-slate-900">
            <span className="truncate">{name}</span><Crosshair className="size-3 shrink-0 text-slate-400" />
          </span>
          <span className="block truncate text-[11px] tabular-nums text-slate-500" title={description}>{description}</span>
        </span>
      </button>
      <div className="flex flex-wrap items-center gap-1">
        {!approval && (error
          ? <Button size="xs" variant="brand" disabled={blocked} onClick={() => send(api.retryStepRun)}>
              <RotateCcw size={13} />{dirty ? tr('保存并重试', 'Save and retry') : tr('重试', 'Retry')}
            </Button>
          : run.paused
            ? <Button size="xs" variant="brand" disabled={blocked} onClick={() => send(api.resumeRun)}><Play size={13} />{tr('继续', 'Resume')}</Button>
            : <Button size="xs" variant="tonalBlue" disabled={blocked} onClick={() => send(api.pauseRun)}><Pause size={13} />{tr('暂停', 'Pause')}</Button>)}
        {run.paused && !error && !approval && <Button size="xs" variant="outline" disabled={blocked}
          onClick={() => send(api.stepOverRun)}><StepForward size={13} />{tr('单步', 'Step')}</Button>}
        {canSkip && <Button size="xs" variant="outline" disabled={blocked}
          onClick={() => send(api.skipStepRun)}><SkipForward size={13} />{tr('跳过本步', 'Skip step')}</Button>}
        {run.paused && !approval && <Button size="xs" variant="outline" disabled={blocked}
          onClick={() => send(api.takeoverRecordRun)}><CircleDot size={13} />{tr('接管续录', 'Take over')}</Button>}
        <Button size="xs" variant="ghost" aria-expanded={showVars} onClick={() => setShowVars(v => !v)}>
          {tr('变量', 'Variables')} ({Object.keys(variables).length})
        </Button>
        <Button size="xs" variant="destructive" disabled={stopping} onClick={() => send(api.stopRun)}>
          <Square size={12} className="fill-current" />{tr('停止', 'Stop')}
        </Button>
      </div>
    </div>
    {error && run.last_error && <div className="mt-1 max-h-16 overflow-auto break-words text-xs text-red-700">{run.last_error}</div>}
    {showVars && <pre className="mt-2 max-h-32 overflow-auto whitespace-pre-wrap break-all rounded-lg bg-slate-50 p-2 text-[11px] text-blue-700">{JSON.stringify(variables, null, 2)}</pre>}
    <div className={cn('absolute bottom-0 left-0 h-0.5 transition-[width]', error ? 'bg-red-500' : run.paused || approval ? 'bg-amber-500' : 'bg-blue-500')}
      style={{ width: progress + '%' }} />
  </section>
}
