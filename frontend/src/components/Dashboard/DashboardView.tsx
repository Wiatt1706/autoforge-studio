import React from 'react'
import {
  Play,
  Layers,
  Clock,
  CheckCircle2,
  Code2,
  ArrowRight,
  Chrome,
  Smartphone,
  BookOpenCheck,
  Download,
  Activity,
} from 'lucide-react'
import { api } from '../../api/client'
import type { BlueprintCase, DashboardStats, RunRecord, Schedule, Workflow } from '../../types'

interface Props {
  stats: DashboardStats | null
  workflows: Workflow[]
  blueprints: BlueprintCase[]
  schedules: Schedule[]
  runs: RunRecord[]
  onOpenWorkflow: (id: string) => void
  onInstallBlueprint: (bp: BlueprintCase) => Promise<void>
  onNavigate: (tab: string) => void
  onOpenMobileModal: () => void
  onRunStarted: (runId: string) => void
  onNotify: (msg: string, level?: 'info' | 'success' | 'warn' | 'error') => void
}

export const DashboardView: React.FC<Props> = ({
  stats,
  workflows,
  blueprints,
  schedules,
  runs,
  onOpenWorkflow,
  onInstallBlueprint,
  onNavigate,
  onOpenMobileModal,
  onRunStarted,
  onNotify,
}) => {
  const quickRun = async (wf: Workflow) => {
    try {
      const res = await api.runWorkflow(wf.id, {})
      onRunStarted(res.run_id)
      onNotify(`已启动「${wf.name}」（按 F12 可随时急停）`, 'info')
    } catch (e: any) {
      onNotify(e.message, 'error')
    }
  }

  const launchChrome = async () => {
    onNotify('正在以 CDP 调试模式启动 Chrome (9222)...', 'info')
    try {
      const st = await api.launchCDP({ channel: 'chrome', port: 9222, use_dedicated_profile: true })
      if (st.connected) onNotify('Chrome CDP 已就绪，可直接接管网页操作', 'success')
      else onNotify('Chrome 已启动，请稍候片刻', 'warn')
    } catch (e: any) {
      onNotify(e.message, 'error')
    }
  }

  const kpis = [
    {
      label: '数字员工流程',
      value: stats?.total_workflows ?? workflows.length,
      sub: '步骤流 + Python SDK',
      icon: Layers,
      accent: 'text-sky-400',
      tab: 'editor',
    },
    {
      label: '待协助 / 数据池',
      value: `${stats?.pending_approvals ?? 0} / ${stats?.pools_count ?? 0}`,
      sub: '远程截图反馈与队列',
      icon: Smartphone,
      accent: 'text-violet-400',
      tab: 'approvals',
    },
    {
      label: '运行中定时计划',
      value: stats?.active_schedules ?? 0,
      sub: 'Cron · 间隔 · 单次',
      icon: Clock,
      accent: 'text-indigo-400',
      tab: 'scheduler',
    },
    {
      label: '今日执行 · 成功率',
      value: `${stats?.today_runs ?? 0} 次`,
      sub: `累计成功率 ${stats?.success_rate ?? 100}%`,
      icon: CheckCircle2,
      accent: 'text-emerald-400',
      tab: 'runs',
    },
  ]

  const featuredBlueprints = blueprints.slice(0, 3)

  return (
    <div className="h-full overflow-y-auto p-6">
      <div className="max-w-7xl mx-auto space-y-6">
        {/* Restrained Frosted Command Header */}
        <div className="af-card p-5 flex items-center justify-between gap-4 flex-wrap">
          <div className="space-y-1">
            <h1 className="text-lg font-semibold text-white tracking-tight">工作区总览</h1>
            <p className="text-xs text-slate-400">
              高保真桌面录制 · 断点热修调试 · 真实浏览器 CDP · 手机 4G/5G 远程协助与动态数据池
            </p>
          </div>
          <div className="flex items-center gap-2 flex-wrap">
            <button onClick={() => onNavigate('blueprints')} className="af-btn-secondary text-xs py-2 px-3">
              <BookOpenCheck className="w-3.5 h-3.5 text-sky-400" /> 浏览标准案例 ({blueprints.length})
            </button>
            <button onClick={launchChrome} className="af-btn-secondary text-xs py-2 px-3">
              <Chrome className="w-3.5 h-3.5 text-slate-300" /> 启动 Chrome CDP
            </button>
            <button onClick={onOpenMobileModal} className="af-btn-secondary text-xs py-2 px-3">
              <Smartphone className="w-3.5 h-3.5 text-violet-400" /> 手机扫码配对
            </button>
            <button onClick={() => onNavigate('editor')} className="af-btn-primary text-xs py-2 px-4">
              进入流程工坊 <ArrowRight className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>

        {/* 4 Clickable Frosted KPI Cards */}
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
          {kpis.map((k) => {
            const Icon = k.icon
            return (
              <button
                key={k.label}
                onClick={() => onNavigate(k.tab)}
                className="af-card-interactive p-4 text-left flex items-start justify-between gap-3"
              >
                <div className="min-w-0">
                  <div className="text-[11.5px] text-slate-400">{k.label}</div>
                  <div className="text-2xl font-semibold text-white mt-1 font-mono tabular-nums">{k.value}</div>
                  <div className="text-[11px] text-slate-500 mt-1 truncate">{k.sub}</div>
                </div>
                <div className="w-9 h-9 rounded-xl bg-white/[0.045] border border-white/[0.07] flex items-center justify-center shrink-0">
                  <Icon className={`w-4 h-4 ${k.accent}`} />
                </div>
              </button>
            )
          })}
        </div>

        {/* Main 2-Column Ergonomic Layout */}
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
          {/* Left 8 Cols: User Workflows + Standard Blueprints Showcase */}
          <div className="lg:col-span-8 space-y-5">
            {/* My Digital Employees */}
            <div className="af-card p-5 space-y-3.5">
              <div className="flex items-center justify-between">
                <h2 className="text-[13.5px] font-semibold text-white flex items-center gap-2">
                  <Activity className="w-4 h-4 text-sky-400" /> 我的数字员工
                </h2>
                <button onClick={() => onNavigate('editor')} className="text-xs text-sky-400 hover:text-sky-300 transition">
                  管理全部 →
                </button>
              </div>
              {workflows.length === 0 ? (
                <div className="af-subcard p-8 text-center space-y-2">
                  <div className="text-xs text-slate-400">还没有自定义流程，可立即录制或从下方一键导入标准案例</div>
                </div>
              ) : (
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                  {workflows.slice(0, 6).map((w) => (
                    <div
                      key={w.id}
                      className="af-subcard p-3.5 hover:border-white/[0.14] transition flex flex-col justify-between gap-3"
                    >
                      <div>
                        <div className="flex items-center justify-between gap-2">
                          <div className="flex items-center gap-2 min-w-0">
                            {w.mode === 'script' ? (
                              <Code2 className="w-3.5 h-3.5 text-violet-400 shrink-0" />
                            ) : (
                              <Layers className="w-3.5 h-3.5 text-sky-400 shrink-0" />
                            )}
                            <span className="text-[13px] font-medium text-slate-100 truncate">{w.name}</span>
                          </div>
                          <span className="text-[10px] px-2 py-0.5 rounded-md bg-white/[0.05] text-slate-400 shrink-0">
                            {w.category}
                          </span>
                        </div>
                        <p className="text-[11.5px] text-slate-500 mt-1.5 line-clamp-1">
                          {w.description || '点击编辑配置步骤或 Python 动态脚本'}
                        </p>
                      </div>
                      <div className="flex items-center justify-between pt-2.5 border-t border-white/[0.06]">
                        <span className="text-[11px] font-mono text-slate-500 tabular-nums">
                          {w.mode === 'script' ? 'Python' : `${w.steps.length} 步`}
                          {w.hotkey ? ` · ${w.hotkey}` : ''}
                        </span>
                        <div className="flex items-center gap-1.5">
                          <button onClick={() => onOpenWorkflow(w.id)} className="af-btn-ghost py-1 px-2 text-xs">
                            编辑
                          </button>
                          <button onClick={() => quickRun(w)} className="af-btn-primary text-xs py-1 px-2.5">
                            <Play className="w-3 h-3 fill-current" /> 运行
                          </button>
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>

            {/* Featured Standard Blueprints Strip */}
            {featuredBlueprints.length > 0 && (
              <div className="af-card p-5 space-y-3.5">
                <div className="flex items-center justify-between">
                  <div>
                    <h2 className="text-[13.5px] font-semibold text-white flex items-center gap-2">
                      <BookOpenCheck className="w-4 h-4 text-emerald-400" /> 精选标准案例范本
                    </h2>
                    <p className="text-[11px] text-slate-500 mt-0.5">覆盖网页接管、多段输入数据池、OCR 巡检、UIA、Python SDK 与 AI 视觉</p>
                  </div>
                  <button onClick={() => onNavigate('blueprints')} className="text-xs text-sky-400 hover:text-sky-300 transition shrink-0">
                    查看全部 {blueprints.length} 套 →
                  </button>
                </div>
                <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                  {featuredBlueprints.map((bp) => (
                    <div key={bp.id} className="af-subcard p-3.5 flex flex-col justify-between gap-3 hover:border-white/[0.13] transition">
                      <div className="space-y-1.5">
                        <div className="flex items-center justify-between gap-1">
                          <span className="text-[10.5px] px-1.5 py-0.5 rounded bg-white/[0.05] text-slate-300">{bp.category}</span>
                          <span className="text-[10px] text-slate-500">{bp.difficulty}</span>
                        </div>
                        <div className="text-xs font-semibold text-slate-100 leading-snug line-clamp-2">{bp.name}</div>
                        <p className="text-[11px] text-slate-500 line-clamp-2 leading-relaxed">{bp.summary}</p>
                      </div>
                      <button
                        onClick={() => onInstallBlueprint(bp)}
                        className="af-btn-secondary w-full text-xs py-1.5"
                      >
                        <Download className="w-3 h-3 text-sky-400" /> 一键导入学习
                      </button>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>

          {/* Right 4 Cols: Schedules & Recent Audit */}
          <div className="lg:col-span-4 space-y-5">
            <div className="af-card p-5 space-y-3">
              <div className="flex items-center justify-between">
                <h2 className="text-[13.5px] font-semibold text-white flex items-center gap-2">
                  <Clock className="w-4 h-4 text-indigo-400" /> 即将触发的定时计划
                </h2>
                <button onClick={() => onNavigate('scheduler')} className="text-xs text-sky-400 hover:text-sky-300">
                  配置 →
                </button>
              </div>
              {schedules.filter((s) => s.enabled).length === 0 ? (
                <div className="af-subcard py-6 text-center text-xs text-slate-500">暂无启用中的定时任务</div>
              ) : (
                <div className="space-y-2">
                  {schedules
                    .filter((s) => s.enabled)
                    .slice(0, 4)
                    .map((s) => (
                      <div key={s.id} className="af-subcard p-3 text-xs space-y-0.5">
                        <div className="font-medium text-slate-200 truncate">{s.name}</div>
                        <div className="text-[11px] text-slate-500 truncate">{s.workflow_name}</div>
                        <div className="font-mono text-sky-400 text-[11px] pt-0.5 tabular-nums">
                          下次：{s.next_run_at || '计算中'}
                        </div>
                      </div>
                    ))}
                </div>
              )}
            </div>

            <div className="af-card p-5 space-y-3">
              <div className="flex items-center justify-between">
                <h2 className="text-[13.5px] font-semibold text-white">最近执行审计</h2>
                <button onClick={() => onNavigate('runs')} className="text-xs text-sky-400 hover:text-sky-300">
                  日志 →
                </button>
              </div>
              {runs.length === 0 ? (
                <div className="af-subcard py-6 text-center text-xs text-slate-500">
                  尚无执行记录，导入「案例04」即可开箱试跑
                </div>
              ) : (
                <div className="space-y-1.5">
                  {runs.slice(0, 6).map((r) => (
                    <button
                      key={r.id}
                      onClick={() => onNavigate('runs')}
                      className="w-full af-subcard px-3 py-2 flex items-center justify-between gap-2 text-left hover:border-white/[0.12] transition"
                    >
                      <div className="min-w-0 flex items-center gap-2">
                        <span
                          className={`w-1.5 h-1.5 rounded-full shrink-0 ${
                            r.status === 'completed'
                              ? 'bg-emerald-400'
                              : r.status === 'failed'
                              ? 'bg-rose-400'
                              : r.status === 'running'
                              ? 'bg-sky-400 animate-pulse'
                              : 'bg-amber-400'
                          }`}
                        />
                        <div className="min-w-0">
                          <div className="text-xs text-slate-200 truncate">{r.workflow_name}</div>
                          <div className="text-[10.5px] font-mono text-slate-500 tabular-nums">
                            {r.started_at.slice(5)} · {r.duration_ms}ms
                          </div>
                        </div>
                      </div>
                      <span className="text-[10.5px] font-mono text-slate-400 shrink-0">{r.status}</span>
                    </button>
                  ))}
                </div>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
