import { useEffect, useRef, useState } from 'react'
import { Pause, Play, Square, X } from 'lucide-react'
import { api } from '../../api/client'
import { message } from './Resource'
import { native } from './useDock'

type Status = Awaited<ReturnType<typeof api.runStatus>>
type Run = { name: string; id: string; workflowId: string }
type Control = 'stopRun' | 'pauseRun' | 'resumeRun' | 'retryStepRun' | 'skipStepRun'
const key = 'runfold.runo.active'
// One desktop instance per origin. Separate browser tabs must not take over
// each other's tasks just because they share a storage profile.
const storage = () => native ? localStorage : sessionStorage
function restore(): Run | undefined {
  try {
    const run = JSON.parse(storage().getItem(key) || 'null')
    if (typeof run?.name === 'string' && typeof run.id === 'string' && /^run_[\w-]+$/.test(run.id)) {
      return { id: run.id, name: run.name, workflowId: typeof run.workflowId === 'string' ? run.workflowId : '' }
    }
  } catch { /* storage is optional */ }
}
const labels: Record<string, string> = {
  queued: '排队中', running: '运行中', stopped: '已停止', completed: '已完成', failed: '运行失败',
}
const reasons: Record<string, string> = {
  error: '步骤出错', approval: '等待你确认', assistance: '等待手机接管', human_intervention: '已交给你操作',
  breakpoint: '停在断点', step_over: '单步暂停', manual: '已暂停',
}

export function useRun(expand: () => void, inDetails: boolean) {
  const [run, setRun] = useState(restore)
  const [status, setStatus] = useState<Status>()
  const [error, setError] = useState('')
  const [offline, setOffline] = useState(false)
  const [controlling, setControlling] = useState(false)
  const [tick, setTick] = useState(0)
  const [starting, setStarting] = useState(false)
  const dispatching = useRef(false)
  const stopRequested = useRef(false)
  const active = !!run && (!status || ['queued', 'running'].includes(status.status))
  const id = run?.id

  useEffect(() => {
    try {
      if (run?.id && active) storage().setItem(key, JSON.stringify(run))
      else storage().removeItem(key)
    } catch { /* monitoring still works until reload */ }
  }, [run, active])

  useEffect(() => {
    if (!id || !active) return
    const ctrl = new AbortController()
    let timer: number
    async function refresh() {
      let delay = document.hidden ? 3500 : 950
      try {
        const next = await api.runStatus(id!, AbortSignal.any([ctrl.signal, AbortSignal.timeout(8000)]))
        if (ctrl.signal.aborted) return
        setOffline(false)
        setStatus(next)
      } catch (e) {
        if (ctrl.signal.aborted) return
        if ((e as { status?: number }).status === 404) {
          setStatus({ id: id!, status: 'failed', error_message: '找不到运行记录' })
          setOffline(false)
          return
        }
        setOffline(true)
        delay = 3500
      }
      timer = window.setTimeout(refresh, delay)
    }
    void refresh()
    return () => { ctrl.abort(); clearTimeout(timer) }
  }, [id, active, tick])

  async function control(action: Control, target = id) {
    if (!target || controlling && action !== 'stopRun') return
    setControlling(true)
    try {
      const res = await api[action](target)
      setError(res.ok ? '' : '任务状态已变化，请核对后重试')
    } catch (e) { setError(message(e)) }
    finally { setControlling(false); setTick(t => t + 1) }
  }
  async function start(workflowId: string, name: string, revision: string, pauseOnError: boolean) {
    if (dispatching.current || active) throw new Error('已有任务正在运行')
    dispatching.current = true
    setStarting(true)
    stopRequested.current = false
    setError('')
    try {
      const { run_id } = await api.runWorkflow(workflowId, {
        expected_edit_revision: revision, pause_on_error: pauseOnError, companion_hud: !!native,
      })
      setStatus(undefined)
      setOffline(false)
      setRun({ id: run_id, name, workflowId })
      if (stopRequested.current) void control('stopRun', run_id)
    } finally { dispatching.current = false; setStarting(false) }
  }
  function stop() {
    if (dispatching.current) stopRequested.current = true
    else void control('stopRun')
  }
  const reason = status?.paused_reason || ''
  const paused = status?.paused
  const label = offline ? '连接中断，正在重试' : !status ? '正在连接任务'
    : paused ? reasons[reason] || '已暂停' : labels[status.status] || status.status
  const detail = error || (!offline && (status?.error_message || (active && status?.current_step_name)))
  const blocked = ['error', 'approval', 'assistance'].includes(reason)
  const pause = status?.status === 'running' && !offline && !blocked &&
    <button disabled={controlling} aria-label={paused ? '继续任务' : '暂停任务'}
    onClick={() => void control(paused ? 'resumeRun' : 'pauseRun')}>{paused ? <Play/> : <Pause/>}</button>
  const progress = status?.step_total ? `${status.step_index ?? 0}/${status.step_total}` : ''
  const compact = run && <div className="rn-task" role="status" data-waiting={!!paused || offline}>
    <span data-grip="" title="拖动"><i/><i/><i/></span>
    <button aria-label="展开任务详情" className="rn-progress" onClick={expand}>
      <strong>{run.name}</strong>
      <small>{label} {progress}{detail && !offline && ' · ' + detail}</small>
    </button>
    {active && pause}
  </div>
  const banner = run && <div className="rn-run" role="status">
    <button className="rn-run-summary" aria-label="查看任务详情" onClick={expand}>
      <b>{label} · {run.name}</b>
      {detail && (!inDetails || error) && <small>{detail}</small>}
    </button>
    {active ? <>
      {pause}
      <button className="rn-danger" onClick={stop} aria-label="停止任务"><Square/>停止</button>
    </> : <button aria-label="关闭运行结果" onClick={() => setRun(undefined)}><X/></button>}
  </div>
  return { active: active || starting, start, stop, banner, compact, run, status, controlling, offline, control,
    refresh: () => setTick(t => t + 1) }
}
