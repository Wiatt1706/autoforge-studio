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
  Code2,
} from 'lucide-react'
import { api } from '../../api/client'
import type { DashboardStats, RunRecord, Workflow } from '../../types'
import { Button } from '../ui/button'
import { Badge } from '../ui/badge'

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
      onNotify(`已启动「${wf.name}」（运行期间自动收起主窗为顶部浮条，按 F12 可随时急停）`, 'info')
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
    <div className="h-full overflow-y-auto px-6 sm:px-10 py-10 bg-[#f5f6f8]">
      <div className="max-w-5xl mx-auto space-y-10">
        {/* Clean Editorial Studio Hero Header */}
        <div className="flex flex-wrap items-end justify-between gap-5">
          <div className="space-y-1.5">
            <h1 className="text-[24px] font-semibold text-[#18181b] tracking-tight leading-snug">
              今天想让数字员工帮你做什么？
            </h1>
            <p className="text-[13.5px] text-[#71717a]">
              操作一遍即可录制自动化，运行中随时人工接管续录，免写复杂代码。
            </p>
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
              <Clock className="w-3.5 h-3.5 text-[#1a73e8]" />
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

        {/* 3 Elevated Primary Action Cards — Airy Borderless Apple/Google Whitespace */}
        <div className="grid grid-cols-1 md:grid-cols-3 gap-5">
          <button
            onClick={startRec}
            disabled={recStarting}
            className="group text-left p-6 rounded-3xl bg-white shadow-[0_2px_14px_rgba(15,23,42,0.045)] hover:shadow-[0_14px_34px_-10px_rgba(37,99,235,0.2)] hover:-translate-y-0.5 transition-all duration-200 flex flex-col justify-between gap-5"
          >
            <div className="w-11 h-11 rounded-2xl bg-[#fef2f2] flex items-center justify-center group-hover:scale-105 transition-transform">
              <CircleDot className="w-5 h-5 text-[#dc2626]" />
            </div>
            <div className="space-y-1.5">
              <div className="text-[15px] font-semibold text-[#18181b] flex items-center justify-between">
                <span>{recStarting ? '正在启动录制条...' : '一键开始录制'}</span>
                <ArrowRight className="w-4 h-4 text-[#a1a1aa] group-hover:text-[#2563eb] group-hover:translate-x-0.5 transition" />
              </div>
              <p className="text-[12.5px] text-[#71717a] leading-relaxed">
                直接操作桌面或浏览器自动生成流程，悬浮条支持随时取结果、找图点与视觉巡检。
              </p>
            </div>
          </button>

          <button
            onClick={() => onNavigate('blueprints')}
            className="group text-left p-6 rounded-3xl bg-white shadow-[0_2px_14px_rgba(15,23,42,0.045)] hover:shadow-[0_14px_34px_-10px_rgba(37,99,235,0.18)] hover:-translate-y-0.5 transition-all duration-200 flex flex-col justify-between gap-5"
          >
            <div className="w-11 h-11 rounded-2xl bg-[#eff6ff] flex items-center justify-center group-hover:scale-105 transition-transform">
              <Sparkles className="w-5 h-5 text-[#2563eb]" />
            </div>
            <div className="space-y-1.5">
              <div className="text-[15px] font-semibold text-[#18181b] flex items-center justify-between">
                <span>从模板中心创建</span>
                <ArrowRight className="w-4 h-4 text-[#a1a1aa] group-hover:text-[#2563eb] group-hover:translate-x-0.5 transition" />
              </div>
              <p className="text-[12.5px] text-[#71717a] leading-relaxed">
                6 套行业成熟模板（自动登录、批量录单、视觉巡检、AI 提取），1 秒导入即用。
              </p>
            </div>
          </button>

          <button
            onClick={onOpenMobileModal}
            className="group text-left p-6 rounded-3xl bg-white shadow-[0_2px_14px_rgba(15,23,42,0.045)] hover:shadow-[0_14px_34px_-10px_rgba(37,99,235,0.18)] hover:-translate-y-0.5 transition-all duration-200 flex flex-col justify-between gap-5"
          >
            <div className="w-11 h-11 rounded-2xl bg-[#f0fdf4] flex items-center justify-center group-hover:scale-105 transition-transform">
              <Smartphone className="w-5 h-5 text-[#16a34a]" />
            </div>
            <div className="space-y-1.5">
              <div className="text-[15px] font-semibold text-[#18181b] flex items-center justify-between">
                <span>手机扫码联动</span>
                <ArrowRight className="w-4 h-4 text-[#a1a1aa] group-hover:text-[#2563eb] group-hover:translate-x-0.5 transition" />
              </div>
              <p className="text-[12.5px] text-[#71717a] leading-relaxed">
                扫一扫或一键粘贴配对电脑，外出用手机实时接收异常截图、验证码回填与远程急停。
              </p>
            </div>
          </button>
        </div>

        {/* My Workflows — Spacious Commercial Studio List */}
        <div className="space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="text-[15px] font-semibold text-[#18181b] flex items-center gap-2">
              <Layers className="w-4 h-4 text-[#1a73e8]" /> 我的流程
              <Badge variant="outline" className="font-mono text-[11px] font-normal text-[#71717a]">
                {workflows.length}
              </Badge>
            </h2>
            <Button variant="ghost" size="sm" onClick={() => onNavigate('editor')} className="text-[#1a73e8] hover:text-[#1557b0]">
              打开流程工坊 <ArrowRight className="w-3.5 h-3.5" />
            </Button>
          </div>

          {workflows.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-[#d4d4d8] bg-white p-12 text-center space-y-4">
              <div className="w-12 h-12 rounded-2xl bg-[#eff6ff] border border-[#bfdbfe] text-[#1a73e8] mx-auto flex items-center justify-center">
                <CircleDot className="w-5 h-5" />
              </div>
              <div className="space-y-1">
                <div className="text-[15px] font-semibold text-[#18181b]">还没有创建任何自动化流程</div>
                <div className="text-xs text-[#71717a]">点上方「一键开始录制」示范一遍，或者去「模板中心」导入现成方案</div>
              </div>
              <div className="pt-1 flex justify-center gap-3">
                <Button variant="brand" onClick={startRec}>
                  <CircleDot className="w-4 h-4" /> 立即录制第一个流程
                </Button>
                <Button variant="outline" onClick={() => onNavigate('blueprints')}>
                  去模板中心看看
                </Button>
              </div>
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {workflows.map((w) => {
                const last = lastRunByWf.get(w.id)
                return (
                  <div
                    key={w.id}
                    className="group rounded-2xl bg-white shadow-[0_2px_12px_rgba(15,23,42,0.04)] hover:shadow-[0_10px_26px_-10px_rgba(15,23,42,0.12)] transition-all p-5 flex items-center justify-between gap-4"
                  >
                    <div className="min-w-0 flex-1 cursor-pointer space-y-1.5" onClick={() => onOpenWorkflow(w.id)}>
                      <div className="flex items-center gap-2">
                        <span className="w-7 h-7 rounded-lg bg-[#f4f4f5] border border-[#e4e4e7] flex items-center justify-center shrink-0 text-[#52525b] group-hover:bg-[#eff6ff] group-hover:border-[#bfdbfe] group-hover:text-[#1a73e8] transition-colors">
                          {w.mode === 'script' ? <Code2 className="w-3.5 h-3.5" /> : <Layers className="w-3.5 h-3.5" />}
                        </span>
                        <span className="text-[14.5px] font-semibold text-[#18181b] truncate group-hover:text-[#1a73e8] transition-colors">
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
