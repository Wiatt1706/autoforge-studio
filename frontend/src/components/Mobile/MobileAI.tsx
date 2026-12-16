import { useEffect, useRef, useState } from 'react'
import { ArrowUpRight, Clock3, Database, Loader2, Play, Sparkles, Square, Workflow } from 'lucide-react'
import { api, type ArchitectResult, type SavedPCHost } from '../../api/client'
import { t } from '../../locale'
import { FoldGlyph } from '../ui/FoldGlyph'
import { VoiceMicButton } from '../ui/VoiceMicButton'
import type { DeviceActions } from './useDeviceActions'
import type { DeviceState } from './useMobileSync'

interface Props {
  host: SavedPCHost
  device: DeviceState
  actions: DeviceActions
  openWorkflow: (id: string) => void
  onTakeOver: () => void
}

type Turn = {
  user: string
  assistant: string
  result?: ArchitectResult
}

/** Mobile remote AI control & voice rehearsal composer for orchestrating the connected PC. */
export function MobileAI({ host, device, actions, openWorkflow, onTakeOver }: Props) {
  const [turns, setTurns] = useState<Turn[]>([])
  const [input, setInput] = useState('')
  const [pending, setPending] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [runningId, setRunningId] = useState('')
  const abortRef = useRef<AbortController | null>(null)

  useEffect(() => {
    setTurns([])
    setInput('')
    setPending('')
    setError('')
    return () => {
      abortRef.current?.abort()
    }
  }, [host.id])

  const send = async (preset?: string) => {
    const text = (preset ?? input).trim()
    if (!text || busy || !actions.enabled) return
    abortRef.current?.abort()
    const ctrl = new AbortController()
    abortRef.current = ctrl
    setError('')
    setPending(text)
    if (!preset) setInput('')
    setBusy(true)
    try {
      const history = turns.slice(-5).map((item) => ({ user: item.user, assistant: item.assistant }))
      const res = await api.architectWorkspace(text, history, ctrl.signal, true, { home: true }, host)
      setTurns((prev) => [...prev, { user: text, assistant: res.reply, result: res }])
      void actions.refresh()
    } catch (err) {
      if (!ctrl.signal.aborted) {
        if (!preset) setInput(text)
        setError(err instanceof Error ? err.message : t('指令执行失败', 'Failed to run command'))
      }
    } finally {
      if (abortRef.current === ctrl) {
        abortRef.current = null
        setPending('')
        setBusy(false)
      }
    }
  }

  const launchWorkflow = async (wfId: string, name: string) => {
    if (runningId || !actions.enabled) return
    setRunningId(wfId)
    try {
      await api.runWorkflow(wfId, {}, undefined, host)
      actions.toast(t(`已在电脑启动「${name}」`, `Started "${name}" on PC`))
      void actions.refresh()
    } catch (err) {
      actions.toast(err instanceof Error ? err.message : t('启动失败', 'Failed to start'), false)
    } finally {
      setRunningId('')
    }
  }

  const saveAndRunPlan = async (plan: NonNullable<ArchitectResult['workflow']>) => {
    if (runningId || !actions.enabled) return
    setRunningId('plan')
    try {
      const created = await api.createWorkflow(
        {
          name: plan.name,
          description: plan.description,
          mode: 'steps',
          steps: plan.steps,
          script_code: plan.script_code,
        },
        host
      )
      await api.runWorkflow(created.id, {}, undefined, host)
      actions.toast(t(`已保存并在电脑启动「${created.name}」`, `Saved & started "${created.name}" on PC`))
      void actions.refresh()
    } catch (err) {
      actions.toast(err instanceof Error ? err.message : t('保存或启动失败', 'Save or run failed'), false)
    } finally {
      setRunningId('')
    }
  }

  const examples = [
    t('帮我建一个目标车型和话术的多维表，并生成每天9点自动在抖音搜今日用户发私信的工作流', 'Create table & daily Douyin DM workflow'),
    t('查看当前工作流量化指标和最近一次失败原因', 'Check workflow metrics & last failure'),
    t('打开电脑浏览器开始演练录制或试跑检查', 'Start rehearsal or dry-run check on PC'),
  ]

  return (
    <section className="flex flex-col gap-3 pb-4">
      <div className="mc-heading">
        <h2>{t('AI 远程总控', 'AI Remote Control')}</h2>
        <button className="mc-link" type="button" onClick={onTakeOver} disabled={device.status === 'offline'}>
          {t('切到远控屏', 'Screen')}
          <ArrowUpRight size={14} />
        </button>
      </div>

      {!turns.length && !pending && (
        <div className="mc-card p-3 flex flex-col gap-2">
          <div className="flex items-center gap-2 text-xs font-semibold text-slate-700">
            <Sparkles size={14} className="text-blue-600" />
            {t('语音或打字下达指令，直接遥控电脑规划、建表、试跑或诊断', 'Type or speak to build tables, workflows, dry-runs or diagnostics on PC')}
          </div>
          <div className="flex flex-col gap-1.5">
            {examples.map((ex) => (
              <button
                key={ex}
                type="button"
                disabled={busy || !actions.enabled}
                onClick={() => void send(ex)}
                className="text-left text-xs px-3 py-2 rounded-xl bg-slate-50 hover:bg-blue-50 text-slate-700 transition border border-slate-200/80 disabled:opacity-50"
              >
                {ex}
              </button>
            ))}
          </div>
        </div>
      )}

      {turns.map((turn, idx) => {
        const art = turn.result?.artifacts
        const plan = turn.result?.workflow
        const showPlanBtn = !!plan && !(art?.created_workflows?.length)
        return (
          <div key={idx} className="flex flex-col gap-2">
            <div className="self-end max-w-[88%] rounded-2xl rounded-br-sm bg-blue-600 text-white px-3.5 py-2 text-xs leading-relaxed">
              {turn.user}
            </div>
            <div className="mc-card p-3 flex flex-col gap-2 text-xs text-slate-700">
              <div className="whitespace-pre-wrap leading-relaxed">{turn.assistant}</div>

              {!!art?.created_tables?.length && (
                <div className="flex flex-wrap gap-1.5">
                  {art.created_tables.map((tbl) => (
                    <span key={tbl.id} className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-700 text-[11px]">
                      <Database size={11} />
                      {tbl.name} ({tbl.row_count})
                    </span>
                  ))}
                </div>
              )}

              {!!art?.planned_schedules?.length && (
                <div className="flex flex-wrap gap-1.5">
                  {art.planned_schedules.map((sch, i) => (
                    <span key={i} className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-amber-50 text-amber-800 text-[11px]">
                      <Clock3 size={11} />
                      {sch.name}
                    </span>
                  ))}
                </div>
              )}

              {!!art?.created_workflows?.length && (
                <div className="flex flex-col gap-1.5 pt-1">
                  {art.created_workflows.map((wf) => (
                    <div key={wf.id} className="flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-xl bg-slate-50 border border-slate-200">
                      <span className="inline-flex items-center gap-1.5 font-medium text-slate-800 truncate">
                        <Workflow size={13} className="text-blue-600 shrink-0" />
                        <span className="truncate">{wf.name}</span>
                        <small className="text-slate-400">({wf.step_count})</small>
                      </span>
                      <div className="flex items-center gap-1.5 shrink-0">
                        <button
                          type="button"
                          onClick={() => openWorkflow(wf.id)}
                          className="px-2 py-1 rounded-lg text-[11px] bg-white border border-slate-200 text-slate-700"
                        >
                          {t('详情', 'View')}
                        </button>
                        <button
                          type="button"
                          disabled={!!runningId || !actions.enabled}
                          onClick={() => void launchWorkflow(wf.id, wf.name)}
                          className="inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[11px] bg-blue-600 text-white disabled:opacity-50"
                        >
                          <Play size={11} />
                          {t('执行', 'Run')}
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              )}

              {showPlanBtn && plan && (
                <div className="flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-xl bg-blue-50/70 border border-blue-200">
                  <span className="font-medium text-blue-900 truncate">
                    {plan.name} · {plan.steps.length} {t('步', 'steps')}
                  </span>
                  <button
                    type="button"
                    disabled={!!runningId || !actions.enabled}
                    onClick={() => void saveAndRunPlan(plan)}
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-[11px] bg-blue-600 text-white shrink-0 disabled:opacity-50"
                  >
                    {runningId === 'plan' ? <Loader2 size={11} className="animate-spin" /> : <Play size={11} />}
                    {t('保存并试跑', 'Save & run')}
                  </button>
                </div>
              )}
            </div>
          </div>
        )
      })}

      {pending && (
        <div className="flex flex-col gap-2">
          <div className="self-end max-w-[88%] rounded-2xl rounded-br-sm bg-blue-600 text-white px-3.5 py-2 text-xs leading-relaxed">
            {pending}
          </div>
          <div role="status" className="mc-card p-3 flex items-center gap-2 text-xs text-slate-600">
            <Loader2 size={14} className="animate-spin text-blue-600" />
            {t('电脑端 AI 正在规划并调用工具…', 'PC AI is planning & invoking tools...')}
          </div>
        </div>
      )}

      {error && (
        <div role="alert" className="rounded-xl bg-rose-50 border border-rose-200 px-3 py-2 text-xs text-rose-700">
          {error}
        </div>
      )}

      <div className="mc-card p-2.5 flex flex-col gap-2">
        <textarea
          rows={2}
          maxLength={1600}
          disabled={busy || !actions.enabled}
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault()
              void send()
            }
          }}
          placeholder={t('说出或输入你的自动化任务，随时操控电脑…', 'Speak or type a task to control your PC...')}
          className="w-full resize-none bg-transparent text-xs text-slate-800 placeholder:text-slate-400 focus:outline-none px-1"
        />
        <div className="flex items-center justify-between gap-2">
          <span className="text-[11px] text-slate-400">
            {device.workflows ? t(`已同步 ${device.workflows.length} 个流程`, `${device.workflows.length} flows synced`) : t('直连电脑 AI 底座', 'PC AI Engine')}
          </span>
          <div className="flex items-center gap-1.5">
            <VoiceMicButton
              compact
              target={host}
              disabled={busy || !actions.enabled}
              onTranscript={(txt) => setInput((prev) => (prev.trim() ? `${prev} ${txt}` : txt))}
              onError={(msg) => setError(msg)}
            />
            {busy ? (
              <button
                type="button"
                aria-label={t('取消', 'Cancel')}
                onClick={() => abortRef.current?.abort()}
                className="inline-flex items-center justify-center w-8 h-8 rounded-xl bg-slate-800 text-white"
              >
                <Square size={12} fill="currentColor" />
              </button>
            ) : (
              <button
                type="button"
                aria-label={t('发送', 'Send')}
                disabled={!actions.enabled || !input.trim()}
                onClick={() => void send()}
                className="inline-flex items-center justify-center w-8 h-8 rounded-xl bg-blue-600 text-white disabled:opacity-40"
              >
                <FoldGlyph />
              </button>
            )}
          </div>
        </div>
      </div>
    </section>
  )
}
