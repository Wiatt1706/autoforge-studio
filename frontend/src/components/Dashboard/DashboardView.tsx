import React, { useState } from 'react'
import {
  Play,
  CircleDot,
  Sparkles,
  Smartphone,
  ArrowRight,
  Clock,
  CheckCircle2,
  BellRing,
  SlidersHorizontal,
  Layers,
} from 'lucide-react'
import { api } from '../../api/client'
import type { DashboardStats, RunRecord, Workflow } from '../../types'

interface Props {
  stats: DashboardStats | null
  workflows: Workflow[]
  runs: RunRecord[]
  onOpenWorkflow: (id: string) => void
  onQuickRecord: () => Promise<void>
  onNavigate: (tab: string) => void
  onOpenMobileModal: () => void
  onRunStarted: (runId: string) => void
  onNotify: (msg: string, level?: 'info' | 'success' | 'warn' | 'error') => void
}

export const DashboardView: React.FC<Props> = ({
  stats,
  workflows,
  runs,
  onOpenWorkflow,
  onQuickRecord,
  onNavigate,
  onOpenMobileModal,
  onRunStarted,
  onNotify,
}) => {
  const [recStarting, setRecStarting] = useState(false)

  const quickRun = async (wf: Workflow) => {
    try {
      const res = await api.runWorkflow(wf.id, {})
      onRunStarted(res.run_id)
      onNotify(`已启动「${wf.name}」（按 F12 可随时急停）`, 'info')
    } catch (e: any) {
      onNotify(e.message, 'error')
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
    <div className="h-full overflow-y-auto px-6 py-8">
      <div className="max-w-5xl mx-auto space-y-8">
        {/* Clean Google-Style Greeting */}
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <h1 className="text-2xl font-semibold text-[#202124] tracking-tight">
              今天想让数字员工帮你做什么？
            </h1>
            <p className="text-sm text-[#5f6368] mt-1">
              操作一遍即可录制自动化，或从模板一键开始，无需编写复杂代码。
            </p>
          </div>
          <div className="flex items-center gap-3 text-xs text-[#5f6368]">
            <span className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full bg-white border border-slate-200">
              <CheckCircle2 className="w-3.5 h-3.5 text-[#137333]" />
              今日已执行 <strong className="text-[#202124] font-mono">{stats?.today_runs ?? 0}</strong> 次
            </span>
            <button
              onClick={() => onNavigate('scheduler')}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full bg-white hover:bg-[#f1f3f4] border border-slate-200 transition"
            >
              <Clock className="w-3.5 h-3.5 text-[#1967d2]" />
              定时任务 <strong className="text-[#202124] font-mono">{stats?.active_schedules ?? 0}</strong> 个
            </button>
          </div>
        </div>

        {/* Optional Focused Pending-Approval Banner (only shown when action actually needed!) */}
        {pendingApprovals > 0 && (
          <div className="rounded-2xl bg-[#f3e8fd] border border-[#d7aefb] px-5 py-3.5 flex items-center justify-between gap-4">
            <div className="flex items-center gap-3">
              <BellRing className="w-5 h-5 text-[#7627bb] shrink-0" />
              <div className="text-sm text-[#202124]">
                当前有 <strong>{pendingApprovals}</strong> 条流程正在等待手机或本机审批确认
              </div>
            </div>
            <button onClick={() => onNavigate('approvals')} className="af-btn-primary text-xs py-1.5 px-4 shrink-0">
              立即处理 <ArrowRight className="w-3.5 h-3.5" />
            </button>
          </div>
        )}

        {/* 3 Clean Primary Action Hero Cards — Zero Clutter, Single Purpose */}
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          <button
            onClick={startRec}
            disabled={recStarting}
            className="group text-left p-5 rounded-3xl bg-white border border-slate-200/90 hover:border-[#1a73e8]/50 hover:shadow-[0_10px_30px_-8px_rgba(26,115,232,0.18)] transition-all flex flex-col justify-between gap-4"
          >
            <div className="w-11 h-11 rounded-2xl bg-[#fce8e6] flex items-center justify-center group-hover:scale-105 transition">
              <CircleDot className="w-5 h-5 text-[#c5221f]" />
            </div>
            <div>
              <div className="text-[15px] font-semibold text-[#202124] flex items-center justify-between">
                <span>{recStarting ? '正在启动录制条...' : '一键开始录制'}</span>
                <ArrowRight className="w-4 h-4 text-[#5f6368] group-hover:text-[#1a73e8] group-hover:translate-x-0.5 transition" />
              </div>
              <p className="text-xs text-[#5f6368] mt-1 leading-relaxed">
                直接操作电脑或网页，自动生成流程；录制中可随时插找图、视觉巡检与数据池。
              </p>
            </div>
          </button>

          <button
            onClick={() => onNavigate('blueprints')}
            className="group text-left p-5 rounded-3xl bg-white border border-slate-200/90 hover:border-[#1a73e8]/50 hover:shadow-[0_10px_30px_-8px_rgba(26,115,232,0.14)] transition-all flex flex-col justify-between gap-4"
          >
            <div className="w-11 h-11 rounded-2xl bg-[#e8f0fe] flex items-center justify-center group-hover:scale-105 transition">
              <Sparkles className="w-5 h-5 text-[#1967d2]" />
            </div>
            <div>
              <div className="text-[15px] font-semibold text-[#202124] flex items-center justify-between">
                <span>从模板中心创建</span>
                <ArrowRight className="w-4 h-4 text-[#5f6368] group-hover:text-[#1a73e8] group-hover:translate-x-0.5 transition" />
              </div>
              <p className="text-xs text-[#5f6368] mt-1 leading-relaxed">
                6 套行业成熟模板（自动登录、批量录单、视觉巡检、AI 提取），1 秒导入即用。
              </p>
            </div>
          </button>

          <button
            onClick={onOpenMobileModal}
            className="group text-left p-5 rounded-3xl bg-white border border-slate-200/90 hover:border-[#1a73e8]/50 hover:shadow-[0_10px_30px_-8px_rgba(26,115,232,0.14)] transition-all flex flex-col justify-between gap-4"
          >
            <div className="w-11 h-11 rounded-2xl bg-[#e6f4ea] flex items-center justify-center group-hover:scale-105 transition">
              <Smartphone className="w-5 h-5 text-[#137333]" />
            </div>
            <div>
              <div className="text-[15px] font-semibold text-[#202124] flex items-center justify-between">
                <span>手机扫码联动</span>
                <ArrowRight className="w-4 h-4 text-[#5f6368] group-hover:text-[#1a73e8] group-hover:translate-x-0.5 transition" />
              </div>
              <p className="text-xs text-[#5f6368] mt-1 leading-relaxed">
                扫一扫或一键粘贴配对电脑，外出用手机实时接收异常截图、确认与远程急停。
              </p>
            </div>
          </button>
        </div>

        {/* My Workflows — Clean Focused Workspace List */}
        <div className="space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="text-base font-semibold text-[#202124] flex items-center gap-2">
              <Layers className="w-4 h-4 text-[#1967d2]" /> 我的流程
              <span className="text-xs font-normal text-[#5f6368]">({workflows.length})</span>
            </h2>
            <button onClick={() => onNavigate('editor')} className="text-xs font-medium text-[#1967d2] hover:underline">
              打开流程工坊 →
            </button>
          </div>

          {workflows.length === 0 ? (
            <div className="af-card p-10 text-center space-y-3">
              <div className="text-sm font-medium text-[#202124]">还没有创建任何自动化流程</div>
              <div className="text-xs text-[#5f6368]">点上方「一键开始录制」示范一遍，或者去「模板中心」导入现成方案</div>
              <div className="pt-2 flex justify-center gap-2.5">
                <button onClick={startRec} className="af-btn-primary text-xs">
                  <CircleDot className="w-3.5 h-3.5" /> 立即录制第一个流程
                </button>
                <button onClick={() => onNavigate('blueprints')} className="af-btn-secondary text-xs">
                  去模板中心看看
                </button>
              </div>
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3.5">
              {workflows.map((w) => {
                const last = lastRunByWf.get(w.id)
                return (
                  <div
                    key={w.id}
                    className="af-card-interactive p-4 flex items-center justify-between gap-4"
                  >
                    <div className="min-w-0 flex-1 cursor-pointer" onClick={() => onOpenWorkflow(w.id)}>
                      <div className="flex items-center gap-2">
                        <span className="text-[14px] font-semibold text-[#202124] truncate">{w.name}</span>
                        {last && (
                          <span
                            className={`text-[10.5px] px-2 py-0.5 rounded-full font-medium shrink-0 ${
                              last.status === 'completed'
                                ? 'bg-[#e6f4ea] text-[#137333]'
                                : last.status === 'failed'
                                ? 'bg-[#fce8e6] text-[#c5221f]'
                                : 'bg-[#e8f0fe] text-[#1967d2]'
                            }`}
                          >
                            {last.status === 'completed' ? '上次成功' : last.status === 'failed' ? '上次异常' : '运行中'}
                          </span>
                        )}
                      </div>
                      <div className="text-xs text-[#5f6368] mt-1 truncate">
                        {w.description || (w.mode === 'script' ? 'Python 自动化脚本' : `共 ${w.steps?.length || 0} 个可视化步骤`)}
                      </div>
                    </div>

                    <div className="flex items-center gap-1.5 shrink-0">
                      <button
                        onClick={() => onOpenWorkflow(w.id)}
                        className="af-btn-ghost text-xs py-1.5 px-2.5"
                        title="编辑流程"
                      >
                        <SlidersHorizontal className="w-3.5 h-3.5" /> 编辑
                      </button>
                      <button
                        onClick={() => quickRun(w)}
                        className="af-btn-primary text-xs py-1.5 px-3.5"
                      >
                        <Play className="w-3.5 h-3.5 fill-current" /> 运行
                      </button>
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
