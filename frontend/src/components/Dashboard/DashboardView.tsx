import { HomeAssistant } from './HomeAssistant'
import React, { useState } from 'react'
import {
  Play,
  CircleDot,
  Sparkles,
  ArrowRight,
  Clock,
  CheckCircle2,
  BellRing,
  SlidersHorizontal,
  Layers,
  Code2,
} from 'lucide-react'
import { api } from '../../api/client'
import type { DashboardStats, RunRecord, Workflow } from '../../types'
import { Button } from '../ui/button'
import { Badge } from '../ui/badge'

interface Props {
  onRefresh: () => Promise<void>
  stats: DashboardStats | null
  workflows: Workflow[]
  runs: RunRecord[]
  onOpenWorkflow: (id: string) => void
  onQuickRecord: () => Promise<void>
  onNavigate: (tab: string) => void
  onRunStarted: (runId: string) => void
  onNotify: (msg: string, level?: 'info' | 'success' | 'warn' | 'error') => void
}

export const DashboardView: React.FC<Props> = ({
  onRefresh,
  stats,
  workflows,
  runs,
  onOpenWorkflow,
  onQuickRecord,
  onNavigate,
  onRunStarted,
  onNotify,
}) => {
  const [recStarting, setRecStarting] = useState(false)

  const quickRun = async (wf: Workflow) => {
    try {
      const res = await api.runWorkflow(wf.id, {})
      onRunStarted(res.run_id)
      onNotify(`已启动「${wf.name}」（运行期间自动收起主窗为顶部浮条，按 F12 可随时急停）`, 'info')
      return true
    } catch (e: any) {
      onNotify(e.message, 'error')
      return false
    }
  }

  const startRec = async () => {
    setRecStarting(true)
    try {
      await onQuickRecord()
    } finally {
      setRecStarting(false)
    }
  }

  const pendingApprovals = stats?.pending_approvals ?? 0
  const lastRunByWf = new Map<string, RunRecord>()
  for (const r of runs) {
    if (!lastRunByWf.has(r.workflow_id)) lastRunByWf.set(r.workflow_id, r)
  }

  return (
    <div className="h-full overflow-y-auto px-3 sm:px-8 py-4 sm:py-6 bg-[#f4f7f5]">
      <div className="max-w-5xl mx-auto space-y-6">
        <HomeAssistant workflows={workflows} refresh={onRefresh} open={onOpenWorkflow} run={quickRun} />
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap gap-2">
            <Button size="sm" variant="outline" disabled={recStarting} onClick={startRec}><CircleDot className="size-4 text-red-500"/>{recStarting ? '启动中…' : '开始录制'}</Button>
            <Button size="sm" variant="outline" onClick={() => onNavigate('blueprints')}><Sparkles className="size-4 text-blue-600"/>模板中心</Button>
          </div>
          <div className="flex items-center gap-2.5 text-xs">
            <div className="inline-flex items-center gap-2 h-8 px-3.5 rounded-full bg-white border border-[#e4e4e7] text-[#52525b] shadow-sm">
              <CheckCircle2 className="w-3.5 h-3.5 text-[#16a34a]" />
              <span>今日执行</span>
              <strong className="text-[#18181b] font-mono tabular-nums">{stats?.today_runs ?? 0}</strong>
            </div>
            <button
              onClick={() => onNavigate('scheduler')}
              className="inline-flex items-center gap-2 h-8 px-3.5 rounded-full bg-white hover:bg-[#f4f4f5] border border-[#e4e4e7] text-[#52525b] shadow-sm transition"
            >
              <Clock className="w-3.5 h-3.5 text-[#087664]" />
              <span>定时计划</span>
              <strong className="text-[#18181b] font-mono tabular-nums">{stats?.active_schedules ?? 0}</strong>
            </button>
          </div>
        </div>

        {/* Focused Pending-Approval Banner */}
        {pendingApprovals > 0 && (
          <div className="rounded-2xl bg-[#f5f3ff] border border-[#ddd6fe] px-5 py-4 flex items-center justify-between gap-4 shadow-sm">
            <div className="flex items-center gap-3">
              <div className="w-9 h-9 rounded-xl bg-white border border-[#ddd6fe] flex items-center justify-center shrink-0">
                <BellRing className="w-4 h-4 text-[#7c3aed]" />
              </div>
              <div className="text-[13.5px] text-[#18181b]">
                当前有 <strong className="font-mono text-[#6d28d9]">{pendingApprovals}</strong> 条流程正在等待手机或本机审批确认
              </div>
            </div>
            <Button variant="brand" size="sm" onClick={() => onNavigate('approvals')} className="shrink-0">
              立即处理 <ArrowRight className="w-3.5 h-3.5" />
            </Button>
          </div>
        )}

        {/* My Workflows — Spacious Commercial Studio List */}
        <div className="space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="text-[15px] font-semibold text-[#18181b] flex items-center gap-2">
              <Layers className="w-4 h-4 text-[#087664]" /> 我的流程
              <Badge variant="outline" className="font-mono text-[11px] font-normal text-[#71717a]">
                {workflows.length}
              </Badge>
            </h2>
            <Button variant="ghost" size="sm" onClick={() => onNavigate('editor')} className="text-[#087664] hover:text-[#075f54]">
              打开流程工坊 <ArrowRight className="w-3.5 h-3.5" />
            </Button>
          </div>

          {workflows.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-zinc-300 bg-white/70 p-8 text-center text-sm text-zinc-500">
              在上方描述任务或开始录制，保存的流程会显示在这里。
            </div>
          ) : (
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
              {workflows.map((w) => {
                const last = lastRunByWf.get(w.id)
                return (
                  <div
                    key={w.id}
                    className="group rounded-2xl bg-white shadow-[0_2px_12px_rgba(15,23,42,0.04)] hover:shadow-[0_10px_26px_-10px_rgba(15,23,42,0.12)] transition-all p-3 sm:p-5 flex items-center justify-between gap-2"
                  >
                    <div className="min-w-0 flex-1 cursor-pointer space-y-1.5" onClick={() => onOpenWorkflow(w.id)}>
                      <div className="flex items-center gap-2">
                        <span className="w-7 h-7 rounded-lg bg-[#f4f4f5] border border-[#e4e4e7] flex items-center justify-center shrink-0 text-[#52525b] group-hover:bg-[#e8f6f1] group-hover:border-[#b8e4d7] group-hover:text-[#087664] transition-colors">
                          {w.mode === 'script' ? <Code2 className="w-3.5 h-3.5" /> : <Layers className="w-3.5 h-3.5" />}
                        </span>
                        <span className="text-[14.5px] font-semibold text-[#18181b] truncate group-hover:text-[#087664] transition-colors">
                          {w.name}
                        </span>
                        {last && (
                          <Badge
                            variant={last.status === 'completed' ? 'emerald' : last.status === 'failed' ? 'rose' : 'blue'}
                            className="shrink-0"
                          >
                            {last.status === 'completed' ? '上次成功' : last.status === 'failed' ? '上次异常' : '运行中'}
                          </Badge>
                        )}
                      </div>
                      <div className="text-xs text-[#71717a] truncate pl-9">
                        {w.description || (w.mode === 'script' ? 'Python 自动化脚本' : `共 ${w.steps?.length || 0} 个可视化步骤`)}
                      </div>
                    </div>

                    <div className="flex items-center gap-2 shrink-0">
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => onOpenWorkflow(w.id)}
                        title="编辑流程"
                      >
                        <SlidersHorizontal className="w-3.5 h-3.5" /> 编辑
                      </Button>
                      <Button
                        variant="brand"
                        size="sm"
                        onClick={() => quickRun(w)}
                      >
                        <Play className="w-3.5 h-3.5 fill-current" /> 运行
                      </Button>
                    </div>
                  </div>
                )
              })}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
