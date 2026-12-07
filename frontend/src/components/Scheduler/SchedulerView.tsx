import React, { useEffect, useState } from 'react'
import { Clock, Plus, Trash2, Power, Calendar, CheckCircle2, AlertCircle, Play } from 'lucide-react'
import { api } from '../../api/client'
import type { Schedule, Workflow } from '../../types'
import { SimpleSelect } from '../ui/select'

interface Props {
  schedules: Schedule[]
  workflows: Workflow[]
  onRefresh: () => Promise<void>
  onNotify: (msg: string, level?: 'info' | 'success' | 'warn' | 'error') => void
}

const CRON_PRESETS = [
  { label: '每 5 分钟', expr: '*/5 * * * *' },
  { label: '每小时整点', expr: '0 * * * *' },
  { label: '每天 09:00', expr: '0 9 * * *' },
  { label: '工作日 09:30', expr: '30 9 * * 1-5' },
  { label: '工作日 18:00', expr: '0 18 * * 1-5' },
  { label: '每周一 08:30', expr: '30 8 * * 1' },
]

export const SchedulerView: React.FC<Props> = ({ schedules, workflows, onRefresh, onNotify }) => {
  const [name, setName] = useState('')
  const [workflowId, setWorkflowId] = useState(workflows[0]?.id || '')
  const [triggerType, setTriggerType] = useState<'cron' | 'interval' | 'once'>('cron')
  const [cronExpr, setCronExpr] = useState('0 9 * * 1-5')
  const [intervalSec, setIntervalSec] = useState(300)
  const [runAt, setRunAt] = useState('')
  const [varsJson, setVarsJson] = useState('{}')
  const [showAdvancedVars, setShowAdvancedVars] = useState(false)
  const [preventOverlap, setPreventOverlap] = useState(true)
  const [preview, setPreview] = useState<{ valid: boolean; next_times: string[]; error?: string }>({ valid: true, next_times: [] })

  useEffect(() => {
    if (!workflowId && workflows[0]) setWorkflowId(workflows[0].id)
  }, [workflows])

  useEffect(() => {
    if (triggerType !== 'cron') return
    const timer = setTimeout(async () => {
      try {
        const res = await api.cronPreview(cronExpr, 5)
        setPreview(res)
      } catch {
        setPreview({ valid: false, next_times: [], error: '无法校验' })
      }
    }, 250)
    return () => clearTimeout(timer)
  }, [cronExpr, triggerType])

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!workflowId) {
      onNotify('请先选择要调度的工作流', 'warn')
      return
    }
    let vars = {}
    try {
      vars = JSON.parse(varsJson || '{}')
    } catch {
      onNotify('自定义变量 JSON 格式错误', 'error')
      return
    }
    try {
      await api.createSchedule({
        workflow_id: workflowId,
        name: name.trim() || `定时任务 - ${workflows.find((w) => w.id === workflowId)?.name || ''}`,
        enabled: true,
        trigger_type: triggerType,
        cron_expr: triggerType === 'cron' ? cronExpr : null,
        interval_seconds: triggerType === 'interval' ? intervalSec : null,
        run_at: triggerType === 'once' ? runAt : null,
        variables: vars,
        prevent_overlap: preventOverlap,
      })
      setName('')
      await onRefresh()
      onNotify('定时任务创建成功并已激活！', 'success')
    } catch (err: any) {
      onNotify(err.message, 'error')
    }
  }

  const toggleEnabled = async (sch: Schedule) => {
    try {
      await api.updateSchedule(sch.id, { enabled: !sch.enabled })
      await onRefresh()
      onNotify(sch.enabled ? `已暂停定时任务「${sch.name}」` : `已启用定时任务「${sch.name}」`, 'info')
    } catch (e: any) {
      onNotify(e.message, 'error')
    }
  }

  const removeSchedule = async (sch: Schedule) => {
    if (!confirm(`确定删除定时任务「${sch.name}」？`)) return
    try {
      await api.deleteSchedule(sch.id)
      await onRefresh()
      onNotify('已删除定时任务', 'info')
    } catch (e: any) {
      onNotify(e.message, 'error')
    }
  }

  return (
    <div className="h-full overflow-y-auto p-6">
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        {/* Create New Schedule Card */}
        <form onSubmit={handleCreate} className="lg:col-span-5 af-card p-5 space-y-4 h-fit">
          <div className="flex items-center gap-2 text-base font-semibold text-white">
            <Clock className="w-5 h-5 text-cyan-400" /> 新建定时自动触发计划
          </div>

          <div>
            <label className="af-label">计划名称</label>
            <input className="af-input" value={name} onChange={(e) => setName(e.target.value)} placeholder="例如：每日早报自动抓取与发送" />
          </div>

          <div>
            <label className="af-label">触发目标工作流 / 脚本</label>
            <SimpleSelect
              value={workflowId}
              onValueChange={setWorkflowId}
              placeholder="请选择要定时执行的流程..."
              options={workflows.map((w) => ({
                value: w.id,
                label: `${w.name} (${w.mode === 'script' ? 'Python脚本' : `${w.steps.length}步`})`,
              }))}
            />
          </div>

          <div>
            <label className="af-label">触发方式</label>
            <div className="af-segmented w-full grid grid-cols-3">
              {[
                { id: 'cron', label: 'Cron 表达式' },
                { id: 'interval', label: '固定间隔' },
                { id: 'once', label: '单次定时' },
              ].map((t) => (
                <button
                  key={t.id}
                  type="button"
                  onClick={() => setTriggerType(t.id as any)}
                  className={`af-segmented-item justify-center ${triggerType === t.id ? 'af-segmented-item-active' : ''}`}
                >
                  {t.label}
                </button>
              ))}
            </div>
          </div>

          {triggerType === 'cron' && (
            <div className="space-y-2.5">
              <div>
                <label className="af-label">5 位 Cron 表达式（分 时 日 月 星期）</label>
                <input className="af-input font-mono" value={cronExpr} onChange={(e) => setCronExpr(e.target.value)} />
              </div>
              <div className="flex flex-wrap gap-1.5">
                {CRON_PRESETS.map((p) => (
                  <button
                    key={p.label}
                    type="button"
                    onClick={() => setCronExpr(p.expr)}
                    className={`px-3 py-1 text-xs rounded-full border transition ${
                      cronExpr === p.expr
                        ? 'bg-[#e8f0fe] border-[#1a73e8] text-[#1967d2] font-medium'
                        : 'bg-[#f8fafd] border-slate-200 text-[#3c4043] hover:bg-[#f1f3f4]'
                    }`}
                  >
                    {p.label}
                  </button>
                ))}
              </div>
              <div className="p-3 rounded-xl bg-[#f8fafd] border border-slate-200 text-xs">
                {preview.valid ? (
                  <>
                    <div className="flex items-center gap-1.5 text-emerald-400 font-medium mb-1.5">
                      <CheckCircle2 className="w-3.5 h-3.5" /> 接下来 5 次触发时间预览：
                    </div>
                    <div className="space-y-0.5 font-mono text-[11px] text-slate-300">
                      {preview.next_times.map((t, i) => (
                        <div key={i}>• {t}</div>
                      ))}
                    </div>
                  </>
                ) : (
                  <div className="flex items-center gap-1.5 text-rose-400">
                    <AlertCircle className="w-3.5 h-3.5" /> Cron 语法有误: {preview.error}
                  </div>
                )}
              </div>
            </div>
          )}

          {triggerType === 'interval' && (
            <div>
              <label className="af-label">每隔多少秒自动执行一次（最低 5 秒）</label>
              <input type="number" min={5} className="af-input font-mono" value={intervalSec} onChange={(e) => setIntervalSec(Number(e.target.value))} />
              <div className="flex gap-1.5 mt-2">
                {[
                  { l: '每 30 秒', v: 30 },
                  { l: '每 5 分钟', v: 300 },
                  { l: '每 30 分钟', v: 1800 },
                  { l: '每 2 小时', v: 7200 },
                ].map((q) => (
                  <button
                    key={q.l}
                    type="button"
                    onClick={() => setIntervalSec(q.v)}
                    className={`px-3 py-1 text-xs rounded-full border transition ${
                      intervalSec === q.v
                        ? 'bg-[#e8f0fe] border-[#1a73e8] text-[#1967d2] font-medium'
                        : 'bg-[#f8fafd] border-slate-200 text-[#3c4043] hover:bg-[#f1f3f4]'
                    }`}
                  >
                    {q.l}
                  </button>
                ))}
              </div>
            </div>
          )}

          {triggerType === 'once' && (
            <div>
              <label className="af-label">指定单次执行时间</label>
              <input type="datetime-local" className="af-input font-mono" value={runAt} onChange={(e) => setRunAt(e.target.value)} required />
            </div>
          )}

          <div>
            <button
              type="button"
              onClick={() => setShowAdvancedVars(!showAdvancedVars)}
              className="text-xs text-[#5f6368] hover:text-[#1a73e8] transition"
            >
              {showAdvancedVars ? '▾ 收起高级自定义参数' : '▸ 高级：附带自定义变量 (选填)'}
            </button>
            {showAdvancedVars && (
              <textarea
                rows={2}
                className="af-input font-mono text-xs mt-2"
                value={varsJson}
                onChange={(e) => setVarsJson(e.target.value)}
                placeholder='{"env": "prod"}'
              />
            )}
          </div>

          <label className="flex items-center gap-2 text-xs text-slate-300">
            <input type="checkbox" checked={preventOverlap} onChange={(e) => setPreventOverlap(e.target.checked)} />
            防重入锁：如果上次任务还没跑完，自动跳过本次触发
          </label>

          <button type="submit" className="af-btn-primary w-full py-2">
            <Plus className="w-4 h-4" /> 创建并激活定时任务
          </button>
        </form>

        {/* Active Schedule List */}
        <div className="lg:col-span-7 space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-base font-semibold text-white flex items-center gap-2">
              <Calendar className="w-5 h-5 text-indigo-400" /> 已配置定时任务 ({schedules.length})
            </h2>
          </div>

          {schedules.length === 0 ? (
            <div className="af-card p-10 text-center text-slate-500 text-sm">
              还没有定时任务，在左侧创建一个即可让你的数字员工全天候自动上班！
            </div>
          ) : (
            schedules.map((sch) => (
              <div key={sch.id} className={`af-card p-4 flex items-center justify-between gap-4 transition ${!sch.enabled ? 'opacity-55' : ''}`}>
                <div className="min-w-0 space-y-1">
                  <div className="flex items-center gap-2">
                    <span className={`w-2 h-2 rounded-full ${sch.enabled ? 'bg-emerald-400 shadow-sm shadow-emerald-400' : 'bg-slate-600'}`} />
                    <span className="font-semibold text-white truncate">{sch.name}</span>
                    <span className="text-[11px] font-mono px-2 py-0.5 rounded bg-indigo-500/15 text-indigo-300 border border-indigo-500/30">
                      {sch.trigger_type === 'cron'
                        ? `CRON ${sch.cron_expr}`
                        : sch.trigger_type === 'interval'
                        ? `每 ${sch.interval_seconds}s`
                        : `单次 ${sch.run_at}`}
                    </span>
                  </div>
                  <div className="text-xs text-slate-400">绑定流程：{sch.workflow_name}</div>
                  <div className="flex items-center gap-4 text-[11px] font-mono text-slate-500">
                    <span className="text-cyan-400">下次运行：{sch.next_run_at || (sch.enabled ? '计算中' : '已暂停')}</span>
                    {sch.last_run_at && <span>上次运行：{sch.last_run_at}</span>}
                  </div>
                </div>

                <div className="flex items-center gap-1.5 shrink-0">
                  <button
                    onClick={async () => {
                      try {
                        await api.runWorkflow(sch.workflow_id, { variables: sch.variables || {} })
                        onNotify(`已立即试跑定时任务「${sch.name}」`, 'info')
                      } catch (e: any) {
                        onNotify(e.message, 'error')
                      }
                    }}
                    className="af-btn-secondary text-xs py-1.5 px-2.5"
                    title="立即试跑此计划绑定的流程"
                  >
                    <Play className="w-3 h-3 text-sky-400 fill-current" /> 试跑
                  </button>
                  <button
                    onClick={() => toggleEnabled(sch)}
                    className={`af-btn-secondary text-xs py-1.5 px-3 ${sch.enabled ? 'text-emerald-300 border-emerald-500/35' : 'text-slate-400'}`}
                  >
                    <Power className="w-3.5 h-3.5" /> {sch.enabled ? '运行中' : '已暂停'}
                  </button>
                  <button onClick={() => removeSchedule(sch)} className="af-btn-ghost p-2 hover:text-rose-400">
                    <Trash2 className="w-4 h-4" />
                  </button>
                </div>
              </div>
            ))
          )}
        </div>
      </div>
    </div>
  )
}
