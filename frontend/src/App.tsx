import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { QRCodeSVG } from 'qrcode.react'
import {
  LayoutDashboard,
  Workflow as WorkflowIcon,
  BookOpenCheck,
  Clock,
  ScanEye,
  Terminal,
  ShieldCheck,
  OctagonX,
  Cpu,
  ChevronUp,
  ChevronDown,
  Pause,
  Play,
  Trash2,
  Smartphone,
  Wrench,
  Copy,
  Check,
  X,
  ExternalLink,
  BellRing,
  Search,
  Sparkles,
  Chrome,
  ArrowRight,
  Command,
  Download,
} from 'lucide-react'
import { api, createEventSocket } from './api/client'
import type {
  ApprovalItem,
  BlueprintCase,
  DashboardStats,
  DataPool,
  MobileInfo,
  RunLogEntry,
  RunRecord,
  Schedule,
  StepExecState,
  UpdateCheckResult,
  Workflow,
} from './types'
import { DashboardView } from './components/Dashboard/DashboardView'
import { WorkflowWorkbench } from './components/WorkflowEditor/WorkflowWorkbench'
import { BlueprintsView } from './components/Blueprints/BlueprintsView'
import { SchedulerView } from './components/Scheduler/SchedulerView'
import { ScreenToolsView } from './components/ScreenTools/ScreenToolsView'
import { RunsView } from './components/Runs/RunsView'
import { VaultView } from './components/Vault/VaultView'
import { ApprovalsPoolsView } from './components/ApprovalsPools/ApprovalsPoolsView'
import { MobileApp } from './components/Mobile/MobileApp'
import { UpdateModal } from './components/UpdateModal'
import { APP_VERSION } from './constants/release'
import { getDismissedVersion } from './utils/appUpdater'
import { isCapacitorNative } from './utils/mobileNotify'
import { buildUniversalPairingLink } from './utils/pairing'

interface ToastItem {
  id: number
  message: string
  level: 'info' | 'success' | 'warn' | 'error'
}

export type StudioTab = 'dashboard' | 'editor' | 'blueprints' | 'approvals' | 'scheduler' | 'lab' | 'runs' | 'vault'

export default function App() {
  const isMobileRoute =
    isCapacitorNative() ||
    window.location.pathname.includes('/mobile') ||
    new URLSearchParams(window.location.search).get('client') === 'mobile'

  if (isMobileRoute) {
    return <MobileApp />
  }

  return <DesktopStudioApp />
}

const TAB_TITLES: Record<StudioTab, { title: string; desc: string }> = {
  dashboard: { title: '总控台', desc: '全局状态、快捷启动与精选标准案例' },
  editor: { title: '流程与脚本工坊', desc: '高保真录制 · 断点热修调试 · 动态 Python SDK' },
  blueprints: { title: '标准案例模板库', desc: '覆盖桌面、网页、数据池、手机协作与 AI 的开箱范例' },
  approvals: { title: '远程协助与数据池', desc: '区域截图手机反馈闭环 · 用完即消动态配置队列' },
  scheduler: { title: '定时触发调度', desc: 'Cron / 间隔 / 单次无人值守与防重入保护' },
  lab: { title: '视觉与拾取实验室', desc: '屏幕取点 · Windows UIA · OpenCV 模板 · RapidOCR · Chrome CDP' },
  runs: { title: '运行监控与审计', desc: '步级日志时间线 · 运行变量快照 · 异常截图回溯' },
  vault: { title: '系统与凭据配置', desc: 'Fernet 加密凭据 · AI 视觉模型底座 · 手机口令与推送' },
}

function DesktopStudioApp() {
  const [activeTab, setActiveTab] = useState<StudioTab>('dashboard')
  const [workflows, setWorkflows] = useState<Workflow[]>([])
  const [blueprints, setBlueprints] = useState<BlueprintCase[]>([])
  const [schedules, setSchedules] = useState<Schedule[]>([])
  const [runs, setRuns] = useState<RunRecord[]>([])
  const [approvals, setApprovals] = useState<ApprovalItem[]>([])
  const [pools, setPools] = useState<DataPool[]>([])
  const [stats, setStats] = useState<DashboardStats | null>(null)
  const [selectedWorkflowId, setSelectedWorkflowId] = useState<string | null>(null)
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null)

  // Real-time telemetry & debugger state
  const [wsConnected, setWsConnected] = useState(false)
  const [desktopInteractive, setDesktopInteractive] = useState(true)
  const [isAdmin, setIsAdmin] = useState<boolean | null>(null)
  const [deviceId, setDeviceId] = useState<string>('')
  const [stepStates, setStepStates] = useState<Record<string, StepExecState>>({})
  const [liveVars, setLiveVars] = useState<Record<string, any>>({})
  const [recorderTick, setRecorderTick] = useState(0)
  const [liveLogs, setLiveLogs] = useState<RunLogEntry[]>([])
  const [consoleOpen, setConsoleOpen] = useState(false)
  const [toasts, setToasts] = useState<ToastItem[]>([])

  // Mobile QR Pairing Modal
  const [showMobileModal, setShowMobileModal] = useState(false)
  const [mobileInfo, setMobileInfo] = useState<MobileInfo | null>(null)
  const [tunnelBusy, setTunnelBusy] = useState(false)
  const [copiedUrl, setCopiedUrl] = useState(false)

  // JetBrains-style Ctrl+K Command Palette
  const [cmdOpen, setCmdOpen] = useState(false)
  const [cmdQuery, setCmdQuery] = useState('')
  const [cmdIndex, setCmdIndex] = useState(0)
  const cmdInputRef = useRef<HTMLInputElement | null>(null)
  const [updateInfo, setUpdateInfo] = useState<UpdateCheckResult | null>(null)
  const [updateModalOpen, setUpdateModalOpen] = useState(false)

  const notify = useCallback((message: string, level: 'info' | 'success' | 'warn' | 'error' = 'info') => {
    const id = Date.now() + Math.random()
    setToasts((prev) => [...prev.slice(-3), { id, message, level }])
    setTimeout(() => setToasts((prev) => prev.filter((t) => t.id !== id)), 4200)
  }, [])

  const checkDesktopUpdate = useCallback(
    async (force = false, openEvenIfLatest = false) => {
      try {
        const res = await api.checkUpdate(force)
        setUpdateInfo(res)
        if (res.has_update && (openEvenIfLatest || res.latest_version !== getDismissedVersion())) {
          setUpdateModalOpen(true)
        } else if (openEvenIfLatest) {
          setUpdateModalOpen(true)
        }
      } catch {
        if (openEvenIfLatest) notify('检查更新失败，请检查网络连接', 'warn')
      }
    },
    [notify]
  )

  const refreshAll = useCallback(async () => {
    try {
      const [wfs, bps, schs, rns, st, aprs, pls] = await Promise.all([
        api.listWorkflows(),
        api.listBlueprints().catch(() => [] as BlueprintCase[]),
        api.listSchedules(),
        api.listRuns(60),
        api.getStats(),
        api.listApprovals(),
        api.listPools(),
      ])
      setWorkflows(wfs)
      if (bps.length) setBlueprints(bps)
      setSchedules(schs)
      setRuns(rns)
      setStats(st)
      setApprovals(aprs)
      setPools(pls)
      if (!selectedWorkflowId && wfs.length > 0) setSelectedWorkflowId(wfs[0].id)
      const ar = st.active_runs?.[0]
      if (ar?.step_states) setStepStates(ar.step_states)
      if (ar?.variables) setLiveVars(ar.variables)
    } catch {
      // backend might be starting
    }
  }, [selectedWorkflowId])

  useEffect(() => {
    refreshAll()
    api
      .health()
      .then((h) => {
        setDesktopInteractive(h.desktop_interactive !== false)
        setIsAdmin(typeof h.is_admin === 'boolean' ? h.is_admin : null)
      })
      .catch(() => {})
    api
      .mobileInfo()
      .then((m) => {
        if (m.device_id) setDeviceId(m.device_id)
      })
      .catch(() => {})
    const wantsUpd = new URLSearchParams(window.location.search).get('check_update') === '1'
    if (wantsUpd) {
      window.history.replaceState({}, '', window.location.pathname)
      checkDesktopUpdate(true, true)
    }
    const updTimer = setTimeout(() => {
      if (!wantsUpd) checkDesktopUpdate(false, false)
    }, 2200)
    const poll = setInterval(() => {
      api
        .getStats()
        .then((st) => {
          setStats(st)
          const ar = st.active_runs?.[0]
          if (ar?.step_states) setStepStates(ar.step_states)
          if (ar?.variables) setLiveVars(ar.variables)
        })
        .catch(() => {})
    }, 2500)
    return () => {
      clearTimeout(updTimer)
      clearInterval(poll)
    }
  }, [])

  // Global Ctrl+K shortcut for Command Palette
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        setCmdOpen((prev) => !prev)
        setCmdQuery('')
        setCmdIndex(0)
      } else if (e.key === 'Escape' && cmdOpen) {
        setCmdOpen(false)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [cmdOpen])

  useEffect(() => {
    if (cmdOpen) {
      setTimeout(() => cmdInputRef.current?.focus(), 30)
    }
  }, [cmdOpen])

  const openMobileModal = async () => {
    setShowMobileModal(true)
    try {
      setMobileInfo(await api.mobileInfo())
    } catch {
      // ignore
    }
  }

  const openFloatingToolbox = async () => {
    try {
      await api.toolboxOpen(selectedWorkflowId || '')
      notify('桌面置顶「悬浮调试小工具」已打开', 'success')
    } catch (e: any) {
      notify(`打开小工具失败: ${e.message}`, 'error')
    }
  }

  const handleInstallBlueprint = async (bp: BlueprintCase, openAfter = true) => {
    try {
      const res = await api.installBlueprint(bp.id)
      await refreshAll()
      if (openAfter) {
        setSelectedWorkflowId(res.workflow.id)
        setActiveTab('editor')
      }
      notify(
        `已导入「${res.workflow.name}」${res.pool_created ? `，并自动创建样本数据池「${res.pool_name}」` : ''}`,
        'success'
      )
    } catch (e: any) {
      notify(`导入失败: ${e.message}`, 'error')
    }
  }

  // Live WebSocket telemetry stream
  useEffect(() => {
    let ws: WebSocket | null = null
    let reconnectTimer: any = null

    const connect = () => {
      ws = createEventSocket((evt) => {
        if (evt.type === 'run_started') {
          setConsoleOpen(true)
          setStepStates({})
          setSelectedRunId(evt.data.run_id)
          refreshAll()
        } else if (evt.type === 'step_started') {
          setStepStates((prev) => ({ ...prev, [evt.data.step_id]: { status: 'running' } }))
          if (evt.data.variables) setLiveVars(evt.data.variables)
        } else if (evt.type === 'step_finished') {
          setStepStates((prev) => ({
            ...prev,
            [evt.data.step_id]: {
              status: evt.data.status === 'ok' ? 'ok' : 'error',
              duration_ms: evt.data.duration_ms,
              error: evt.data.error,
            },
          }))
          if (evt.data.variables) setLiveVars(evt.data.variables)
        } else if (evt.type === 'debug_paused') {
          setStepStates((prev) => ({
            ...prev,
            [evt.data.step_id]: {
              status: evt.data.reason === 'error' ? 'error_paused' : 'paused',
              reason: evt.data.reason,
              error: evt.data.error,
            },
          }))
          if (evt.data.variables) setLiveVars(evt.data.variables)
          refreshAll()
          notify(
            evt.data.reason === 'error'
              ? `步骤「${evt.data.step_name}」出错已冻结现场，可修改保存后原地重试`
              : `断点暂停于「${evt.data.step_name}」`,
            evt.data.reason === 'error' ? 'error' : 'warn'
          )
        } else if (evt.type === 'run_log') {
          setLiveLogs((prev) => [...prev.slice(-300), evt.data])
        } else if (evt.type === 'run_finished') {
          if (evt.data.step_states) setStepStates(evt.data.step_states)
          refreshAll()
          const st = evt.data.status
          notify(
            st === 'completed'
              ? `任务执行完成 (${evt.data.duration_ms}ms)`
              : st === 'stopped'
              ? '任务已停止'
              : `任务执行失败: ${evt.data.error_message || ''}`,
            st === 'completed' ? 'success' : st === 'stopped' ? 'warn' : 'error'
          )
        } else if (evt.type === 'replay_ready_for_record') {
          notify(`前置 ${evt.data.completed_steps} 步已复现，已自动开启衔接录制（按 ESC 结束）`, 'success')
        } else if (evt.type === 'recorder_finished') {
          refreshAll().then(() => setRecorderTick((t) => t + 1))
          if (evt.data.step_count > 0) {
            notify(`录制完成，已自动衔接保存 ${evt.data.step_count} 个步骤`, 'success')
          }
        } else if (evt.type === 'approval_created') {
          refreshAll()
          notify(`新远程协助请求：「${evt.data.title}」，已推送至手机客户端`, 'warn')
        } else if (evt.type === 'approval_resolved' || evt.type === 'pool_updated' || evt.type === 'queue_updated') {
          refreshAll()
        } else if (evt.type === 'toast') {
          notify(evt.data.message, evt.data.level || 'info')
        }
      })
      ws.onopen = () => setWsConnected(true)
      ws.onclose = () => {
        setWsConnected(false)
        reconnectTimer = setTimeout(connect, 2500)
      }
      ws.onerror = () => ws?.close()
    }
    connect()
    return () => {
      clearTimeout(reconnectTimer)
      ws?.close()
    }
  }, [notify, refreshAll])

  const activeRuns = stats?.active_runs || []
  const pendingApprovals = stats?.pending_approvals || approvals.filter((a) => a.status === 'pending').length

  const navGroups: {
    label: string
    items: { id: StudioTab; label: string; icon: any; badge?: number; subtleTag?: string }[]
  }[] = [
    {
      label: '工作区',
      items: [
        { id: 'dashboard', label: '总控台', icon: LayoutDashboard },
        { id: 'editor', label: '流程与脚本', icon: WorkflowIcon, subtleTag: workflows.length ? String(workflows.length) : undefined },
        { id: 'blueprints', label: '标准案例库', icon: BookOpenCheck, subtleTag: blueprints.length ? String(blueprints.length) : '6' },
      ],
    },
    {
      label: '协同与调度',
      items: [
        { id: 'approvals', label: '协助与数据池', icon: Smartphone, badge: pendingApprovals },
        { id: 'scheduler', label: '定时触发', icon: Clock, subtleTag: stats?.active_schedules ? String(stats.active_schedules) : undefined },
      ],
    },
    {
      label: '底层与系统',
      items: [
        { id: 'lab', label: '视觉与拾取', icon: ScanEye },
        { id: 'runs', label: '运行监控', icon: Terminal, badge: activeRuns.length },
        { id: 'vault', label: '系统与凭据', icon: ShieldCheck },
      ],
    },
  ]

  // Build Command Palette items
  const cmdItems = useMemo(() => {
    const list: {
      id: string
      group: string
      title: string
      sub: string
      icon: any
      action: () => void
    }[] = [
      ...navGroups.flatMap((g) =>
        g.items.map((it) => ({
          id: `nav_${it.id}`,
          group: '页面导航',
          title: it.label,
          sub: TAB_TITLES[it.id].desc,
          icon: it.icon,
          action: () => setActiveTab(it.id),
        }))
      ),
      {
        id: 'act_toolbox',
        group: '快捷工具',
        title: '打开桌面置顶悬浮调试小工具',
        sub: '切到其他软件也能随时运行、单步与录制',
        icon: Wrench,
        action: () => openFloatingToolbox(),
      },
      {
        id: 'act_mobile',
        group: '快捷工具',
        title: '手机客户端扫码连接 / 4G 公网穿透',
        sub: '随时在手机端回复截图反馈与补充数据池',
        icon: Smartphone,
        action: () => openMobileModal(),
      },
      {
        id: 'act_cdp',
        group: '快捷工具',
        title: '一键启动可接管 Chrome (CDP 9222)',
        sub: '保留登录态接管真实浏览器进行网页自动化',
        icon: Chrome,
        action: async () => {
          try {
            const st = await api.launchCDP({ channel: 'chrome', port: 9222, use_dedicated_profile: true })
            notify(st.connected ? 'Chrome CDP 已就绪' : 'Chrome 已启动', st.connected ? 'success' : 'info')
          } catch (e: any) {
            notify(e.message, 'error')
          }
        },
      },
      ...workflows.map((w) => ({
        id: `wf_${w.id}`,
        group: '我的流程',
        title: w.name,
        sub: `${w.mode === 'script' ? 'Python 脚本' : `${w.steps.length} 步骤`} · ${w.description || w.category}`,
        icon: WorkflowIcon,
        action: () => {
          setSelectedWorkflowId(w.id)
          setActiveTab('editor')
        },
      })),
      ...blueprints.map((bp) => ({
        id: `bp_${bp.id}`,
        group: '一键导入标准案例',
        title: `导入：${bp.name}`,
        sub: `${bp.category} · ${bp.capabilities.join(' / ')}`,
        icon: Sparkles,
        action: () => handleInstallBlueprint(bp, true),
      })),
    ]
    const q = cmdQuery.trim().toLowerCase()
    if (!q) return list.slice(0, 14)
    return list
      .filter((x) => x.title.toLowerCase().includes(q) || x.sub.toLowerCase().includes(q) || x.group.toLowerCase().includes(q))
      .slice(0, 16)
  }, [cmdQuery, workflows, blueprints, stats?.active_schedules, pendingApprovals, activeRuns.length])

  const executeCmd = (idx: number) => {
    const item = cmdItems[idx]
    if (!item) return
    setCmdOpen(false)
    item.action()
  }

  return (
    <div className="h-screen w-screen flex af-ambient-bg text-slate-100 overflow-hidden select-none">
      {/* Left Navigation Sidebar — IDEA New UI Restraint + Frosted Glass */}
      <aside className="w-[216px] shrink-0 border-r af-glass-chrome flex flex-col">
        <div className="h-14 px-4 border-b border-white/[0.06] flex items-center gap-2.5">
          <div className="w-8 h-8 rounded-xl bg-gradient-to-br from-sky-400 to-blue-600 flex items-center justify-center shadow-[0_2px_10px_rgba(56,189,248,0.28)]">
            <Cpu className="w-4 h-4 text-white" />
          </div>
          <div className="min-w-0">
            <div className="text-[13.5px] font-semibold tracking-tight text-white leading-none">AutoForge</div>
            <div className="text-[10px] font-mono text-slate-400 mt-1 tracking-wide">STUDIO · v2.1</div>
          </div>
        </div>

        <nav className="flex-1 overflow-y-auto px-2.5 py-3 space-y-4">
          {navGroups.map((group) => (
            <div key={group.label} className="space-y-0.5">
              <div className="px-2.5 pb-1 text-[10px] font-medium uppercase tracking-wider text-slate-500">
                {group.label}
              </div>
              {group.items.map((item) => {
                const Icon = item.icon
                const active = activeTab === item.id
                return (
                  <button
                    key={item.id}
                    onClick={() => setActiveTab(item.id)}
                    className={`group relative w-full flex items-center gap-2.5 px-2.5 py-2 rounded-xl text-[12.5px] font-medium transition duration-150 ${
                      active
                        ? 'bg-white/[0.09] text-white shadow-[inset_0_1px_0_rgba(255,255,255,0.08)]'
                        : 'text-slate-400 hover:text-slate-100 hover:bg-white/[0.045]'
                    }`}
                  >
                    {active && (
                      <span className="absolute left-0 top-2 bottom-2 w-[3px] rounded-r-full bg-sky-400" />
                    )}
                    <Icon className={`w-4 h-4 shrink-0 transition ${active ? 'text-sky-400' : 'text-slate-500 group-hover:text-slate-300'}`} />
                    <span className="truncate">{item.label}</span>
                    {item.badge && item.badge > 0 ? (
                      <span
                        className={`ml-auto px-1.5 py-0.5 text-[10px] font-mono rounded-full font-semibold tabular-nums ${
                          item.id === 'approvals' ? 'bg-rose-500 text-white' : 'bg-sky-500/25 text-sky-200 border border-sky-400/30'
                        }`}
                      >
                        {item.badge}
                      </span>
                    ) : item.subtleTag ? (
                      <span className="ml-auto text-[10px] font-mono text-slate-500 tabular-nums">
                        {item.subtleTag}
                      </span>
                    ) : null}
                  </button>
                )
              })}
            </div>
          ))}
        </nav>

        {/* Quiet Engine Status Footer */}
        <div className="p-3 border-t border-white/[0.06] text-[11px] space-y-2">
          <div className="flex items-center justify-between text-slate-400">
            <span>引擎状态</span>
            <span className={`flex items-center gap-1.5 font-mono text-[10.5px] ${wsConnected ? 'text-emerald-400' : 'text-rose-400'}`}>
              <span className={`w-1.5 h-1.5 rounded-full ${wsConnected ? 'bg-emerald-400' : 'bg-rose-400'}`} />
              {wsConnected ? 'READY' : 'OFFLINE'}
            </span>
          </div>
          <div className="flex items-center justify-between text-slate-500">
            <span>全局搜索 / 急停</span>
            <div className="flex items-center gap-1">
              <kbd className="af-kbd">Ctrl+K</kbd>
              <kbd className="af-kbd text-rose-300/90">F12</kbd>
            </div>
          </div>
        </div>
      </aside>

      {/* Main Content Area */}
      <div className="flex-1 flex flex-col min-w-0 min-h-0">
        {/* Top Global Header Bar — Frosted Glass, Uncluttered, Ergonomic */}
        <header className="h-14 shrink-0 px-5 border-b af-glass-chrome flex items-center justify-between gap-4">
          <div className="flex items-center gap-3 min-w-0">
            {activeRuns.length > 0 ? (
              <div className="flex items-center gap-2">
                <div className="flex items-center gap-2 px-3 py-1.5 rounded-full bg-sky-500/12 border border-sky-400/30 text-xs">
                  <span className={`w-2 h-2 rounded-full ${activeRuns[0].paused ? 'bg-amber-400' : 'bg-sky-400 animate-pulse'}`} />
                  <span className="text-sky-100 font-medium truncate max-w-xs">
                    {activeRuns[0].paused ? '已暂停 · ' : '执行中 · '}
                    {activeRuns[0].workflow_name}
                  </span>
                  <button
                    onClick={() => (activeRuns[0].paused ? api.resumeRun(activeRuns[0].run_id) : api.pauseRun(activeRuns[0].run_id))}
                    className="p-0.5 rounded hover:bg-white/10 text-slate-200"
                    title={activeRuns[0].paused ? '继续执行' : '暂停'}
                  >
                    {activeRuns[0].paused ? <Play className="w-3.5 h-3.5" /> : <Pause className="w-3.5 h-3.5" />}
                  </button>
                </div>
                {(stats?.queue?.queued_count || 0) > 0 && (
                  <button
                    onClick={() => setActiveTab('runs')}
                    className="px-2.5 py-1 rounded-full bg-amber-500/15 border border-amber-400/35 text-[11px] text-amber-200 font-mono hover:bg-amber-500/25 transition"
                    title="点击查看排队详情、插队或取消排队"
                  >
                    排队中 +{stats?.queue?.queued_count}
                  </button>
                )}
              </div>
            ) : (
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <span className="text-[13.5px] font-semibold text-white truncate">{TAB_TITLES[activeTab].title}</span>
                  <span className="hidden xl:inline text-xs text-slate-500 truncate">· {TAB_TITLES[activeTab].desc}</span>
                </div>
              </div>
            )}
          </div>

          {/* Center-Right: JetBrains Search Everywhere Trigger + Essential Utilities */}
          <div className="flex items-center gap-2 shrink-0">
            <button
              onClick={() => {
                setCmdOpen(true)
                setCmdQuery('')
                setCmdIndex(0)
              }}
              className="hidden md:flex items-center gap-2.5 px-3 py-1.5 rounded-xl bg-white/[0.04] hover:bg-white/[0.075] border border-white/[0.08] text-xs text-slate-400 hover:text-slate-200 transition w-56 lg:w-64"
              title="按 Ctrl+K 快速搜索流程、标准案例与工具"
            >
              <Search className="w-3.5 h-3.5 text-slate-500 shrink-0" />
              <span className="truncate">搜索流程、案例或指令...</span>
              <kbd className="af-kbd ml-auto shrink-0">Ctrl K</kbd>
            </button>

            <div className="h-5 w-px bg-white/[0.08] mx-0.5 hidden md:block" />

            <button
              onClick={openFloatingToolbox}
              className="af-btn-secondary text-xs py-1.5 px-2.5"
              title="弹出桌面置顶悬浮调试小工具"
            >
              <Wrench className="w-3.5 h-3.5 text-sky-400" />
              <span className="hidden sm:inline">悬浮工具</span>
            </button>

            <button
              onClick={() => checkDesktopUpdate(true, true)}
              className={`af-btn-secondary text-xs py-1.5 px-2.5 relative ${
                updateInfo?.has_update ? 'border-sky-400/45 bg-sky-500/15 text-sky-200' : ''
              }`}
              title={updateInfo?.has_update ? `发现新版本 v${updateInfo.latest_version}，点击立即升级` : '检查桌面端自动更新'}
            >
              <Download className={`w-3.5 h-3.5 ${updateInfo?.has_update ? 'text-sky-300 animate-bounce' : 'text-emerald-400'}`} />
              <span className="hidden xl:inline">{updateInfo?.has_update ? `升级 v${updateInfo.latest_version}` : '检查更新'}</span>
              {updateInfo?.has_update && (
                <span className="w-2 h-2 rounded-full bg-sky-400 absolute -top-0.5 -right-0.5 animate-pulse" />
              )}
            </button>

            <button
              onClick={openMobileModal}
              className="af-btn-secondary text-xs py-1.5 px-2.5 relative"
              title="扫码连接手机客户端 / 开启 4G 公网穿透"
            >
              <Smartphone className="w-3.5 h-3.5 text-violet-400" />
              <span className="hidden sm:inline">手机端</span>
              {pendingApprovals > 0 && (
                <span className="ml-0.5 px-1.5 py-0.2 rounded-full bg-rose-500 text-white text-[10px] font-mono font-bold tabular-nums">
                  {pendingApprovals}
                </span>
              )}
            </button>

            <button
              onClick={() => setConsoleOpen(!consoleOpen)}
              className={`af-btn-secondary text-xs py-1.5 px-2.5 ${consoleOpen ? 'bg-white/[0.1] border-white/[0.18] text-white' : ''}`}
              title="展开/收起实时遥测终端"
            >
              <Terminal className="w-3.5 h-3.5 text-slate-300" />
              <span className="font-mono tabular-nums text-[11px]">{liveLogs.length}</span>
              {consoleOpen ? <ChevronDown className="w-3.5 h-3.5 opacity-70" /> : <ChevronUp className="w-3.5 h-3.5 opacity-70" />}
            </button>

            <button
              onClick={async () => {
                const res = await api.stopAllRuns()
                notify(res.stopped > 0 ? `已紧急停止 ${res.stopped} 个运行中任务` : '当前没有运行中的任务', res.stopped > 0 ? 'warn' : 'info')
              }}
              className="af-btn-danger text-xs py-1.5 px-2.5"
              title="全局紧急停止全部任务 (热键 F12)"
            >
              <OctagonX className="w-3.5 h-3.5" />
              <span className="hidden sm:inline">急停</span>
            </button>
          </div>
        </header>

        {/* Non-interactive Windows Session Warning Banner */}
        {!desktopInteractive && (
          <div className="px-5 py-2 bg-amber-500/10 border-b border-amber-500/25 text-xs text-amber-200 flex items-center justify-between gap-3 backdrop-blur-md">
            <span>
              当前后端运行在隔离桌面会话中（无法捕获真实键鼠）。请在 Windows 桌面双击{' '}
              <code className="px-1.5 py-0.5 rounded bg-black/40 font-mono text-amber-300">双击启动_AutoForge.bat</code> 启动服务。
            </span>
          </div>
        )}

        {/* Active View */}
        <main className="flex-1 min-h-0 overflow-hidden select-text">
          {activeTab === 'dashboard' && (
            <DashboardView
              stats={stats}
              workflows={workflows}
              blueprints={blueprints}
              schedules={schedules}
              runs={runs}
              onOpenWorkflow={(id) => {
                setSelectedWorkflowId(id)
                setActiveTab('editor')
              }}
              onInstallBlueprint={(bp) => handleInstallBlueprint(bp, true)}
              onNavigate={(tab) => setActiveTab(tab as StudioTab)}
              onOpenMobileModal={openMobileModal}
              onRunStarted={(rid) => {
                setSelectedRunId(rid)
                setConsoleOpen(true)
              }}
              onNotify={notify}
            />
          )}
          {activeTab === 'editor' && (
            <WorkflowWorkbench
              workflows={workflows}
              selectedId={selectedWorkflowId}
              activeRun={activeRuns[0] || null}
              stepStates={stepStates}
              liveVars={liveVars}
              recorderTick={recorderTick}
              onSelect={setSelectedWorkflowId}
              onRefresh={refreshAll}
              onOpenBlueprints={() => setActiveTab('blueprints')}
              onRunStarted={(rid) => {
                setSelectedRunId(rid)
                setConsoleOpen(true)
              }}
              onNotify={notify}
            />
          )}
          {activeTab === 'blueprints' && (
            <BlueprintsView
              blueprints={blueprints}
              workflows={workflows}
              onInstall={(bp) => handleInstallBlueprint(bp, true)}
              onInstallAll={async () => {
                try {
                  const res = await api.installAllBlueprints()
                  await refreshAll()
                  notify(
                    res.count > 0
                      ? `已成功导入 ${res.count} 套标准案例${res.skipped.length ? `（跳过已存在 ${res.skipped.length} 套）` : ''}`
                      : '全部 6 套标准案例已在你的流程库中',
                    res.count > 0 ? 'success' : 'info'
                  )
                } catch (e: any) {
                  notify(e.message, 'error')
                }
              }}
              onOpenWorkflow={(id) => {
                setSelectedWorkflowId(id)
                setActiveTab('editor')
              }}
            />
          )}
          {activeTab === 'approvals' && (
            <ApprovalsPoolsView
              approvals={approvals}
              pools={pools}
              onRefresh={refreshAll}
              onOpenMobileModal={openMobileModal}
              onNotify={notify}
            />
          )}
          {activeTab === 'scheduler' && (
            <SchedulerView schedules={schedules} workflows={workflows} onRefresh={refreshAll} onNotify={notify} />
          )}
          {activeTab === 'lab' && <ScreenToolsView onNotify={notify} />}
          {activeTab === 'runs' && (
            <RunsView
              runs={runs}
              queue={stats?.queue}
              selectedRunId={selectedRunId}
              liveLogs={liveLogs}
              onSelectRun={setSelectedRunId}
              onRefresh={refreshAll}
              onNotify={notify}
            />
          )}
          {activeTab === 'vault' && <VaultView onNotify={notify} />}
        </main>

        {/* Collapsible Live Log Terminal Drawer — IDEA Bottom Tool Window Style */}
        {consoleOpen && (
          <div className="h-44 shrink-0 border-t border-white/[0.08] bg-[#070a10]/90 backdrop-blur-xl flex flex-col select-text">
            <div className="px-4 py-1.5 border-b border-white/[0.06] flex items-center justify-between text-xs">
              <span className="font-medium text-slate-300 flex items-center gap-1.5">
                <Terminal className="w-3.5 h-3.5 text-sky-400" /> 实时遥测终端
                <span className="font-mono text-[10px] text-slate-500">({liveLogs.length})</span>
              </span>
              <div className="flex items-center gap-2">
                <button onClick={() => setLiveLogs([])} className="af-btn-ghost py-0.5 px-2 text-[11px]">
                  <Trash2 className="w-3 h-3" /> 清空
                </button>
                <button onClick={() => setConsoleOpen(false)} className="af-btn-ghost p-1">
                  <ChevronDown className="w-3.5 h-3.5" />
                </button>
              </div>
            </div>
            <div className="flex-1 overflow-y-auto px-4 py-2 font-mono text-[11.5px] space-y-0.5">
              {liveLogs.length === 0 ? (
                <div className="text-slate-600">等待任务执行输出...</div>
              ) : (
                liveLogs.map((l, i) => (
                  <div key={i} className="flex items-start gap-2.5 leading-relaxed">
                    <span className="text-slate-600 shrink-0 tabular-nums">{l.timestamp}</span>
                    <span
                      className={
                        l.level === 'error'
                          ? 'text-rose-400'
                          : l.level === 'warn'
                          ? 'text-amber-300'
                          : l.level === 'success'
                          ? 'text-emerald-400'
                          : 'text-slate-200'
                      }
                    >
                      {l.message}
                    </span>
                  </div>
                ))
              )}
            </div>
          </div>
        )}

        {/* JetBrains IDEA-Style Engineering Bottom Status Bar */}
        <footer className="h-7 shrink-0 px-4 border-t border-white/[0.07] bg-[#0a0e17]/85 backdrop-blur-xl flex items-center justify-between gap-4 text-[11px] font-mono text-slate-400 select-none">
          <div className="flex items-center gap-4 min-w-0">
            <span className={`flex items-center gap-1.5 ${wsConnected ? 'text-emerald-400' : 'text-rose-400'}`}>
              <span className={`w-1.5 h-1.5 rounded-full ${wsConnected ? 'bg-emerald-400' : 'bg-rose-400'}`} />
              {wsConnected ? 'ENGINE READY' : 'OFFLINE'}
            </span>
            {isAdmin !== null && (
              <span
                className={`hidden sm:inline ${isAdmin ? 'text-emerald-400/90' : 'text-amber-300/90'}`}
                title={
                  isAdmin
                    ? '当前以管理员权限运行，可直接操控向日葵、ToDesk 等高权限窗口'
                    : '当前为标准用户权限；如需自动化向日葵等管理员软件，请使用「管理员身份启动_AutoForge.bat」'
                }
              >
                {isAdmin ? '权限: 管理员 ✓' : '权限: 标准（操向日葵建议管理员启动）'}
              </span>
            )}
            <button
              onClick={() => setActiveTab('runs')}
              className="hidden md:inline hover:text-slate-200 transition tabular-nums"
              title="查看并发槽位与防撞车队列"
            >
              桌面锁: {stats?.queue?.desktop_busy ? '占用' : '空闲'} · 后台: {stats?.queue?.background_running ?? 0}/
              {stats?.queue?.max_background_workers ?? 4}
              {(stats?.queue?.queued_count || 0) > 0 ? ` · 排队 ${stats?.queue?.queued_count}` : ''}
            </button>
          </div>
          <div className="flex items-center gap-3 shrink-0">
            {deviceId && (
              <button onClick={openMobileModal} className="hover:text-sky-300 transition" title="点击打开手机配对二维码与云中继设置">
                设备码: {deviceId}
              </button>
            )}
            <button
              onClick={() => checkDesktopUpdate(true, true)}
              className={`inline-flex items-center gap-1.5 hover:text-sky-300 transition ${
                updateInfo?.has_update ? 'text-sky-300 font-semibold' : 'text-slate-400'
              }`}
              title={updateInfo?.has_update ? `发现新版本 v${updateInfo.latest_version}，点击立即升级` : '点击检查软件更新'}
            >
              {updateInfo?.has_update && <span className="w-1.5 h-1.5 rounded-full bg-sky-400 animate-pulse" />}
              v{updateInfo?.current_version || APP_VERSION}
              {updateInfo?.has_update ? ` → v${updateInfo.latest_version}` : ''}
            </button>
            <span className="hidden lg:inline text-slate-500">Ctrl+K 搜索 · F12 急停</span>
          </div>
        </footer>
      </div>

      {/* Auto-Update Modal */}
      {updateModalOpen && updateInfo && (
        <UpdateModal
          info={updateInfo}
          onClose={() => setUpdateModalOpen(false)}
          onRecheck={() => checkDesktopUpdate(true, true)}
        />
      )}

      {/* JetBrains-style Ctrl+K Command Palette */}
      {cmdOpen && (
        <div
          className="fixed inset-0 z-50 bg-black/60 backdrop-blur-md flex items-start justify-center pt-[12vh] px-4"
          onClick={() => setCmdOpen(false)}
        >
          <div className="af-modal w-full max-w-xl overflow-hidden" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center gap-3 px-4 py-3 border-b border-white/[0.08]">
              <Command className="w-4 h-4 text-sky-400 shrink-0" />
              <input
                ref={cmdInputRef}
                value={cmdQuery}
                onChange={(e) => {
                  setCmdQuery(e.target.value)
                  setCmdIndex(0)
                }}
                onKeyDown={(e) => {
                  if (e.key === 'ArrowDown') {
                    e.preventDefault()
                    setCmdIndex((i) => Math.min(cmdItems.length - 1, i + 1))
                  } else if (e.key === 'ArrowUp') {
                    e.preventDefault()
                    setCmdIndex((i) => Math.max(0, i - 1))
                  } else if (e.key === 'Enter') {
                    e.preventDefault()
                    executeCmd(cmdIndex)
                  }
                }}
                placeholder="输入关键词快速跳转页面、打开流程、导入标准案例或执行工具..."
                className="flex-1 bg-transparent text-sm text-white placeholder-slate-500 focus:outline-none"
              />
              <kbd className="af-kbd">ESC</kbd>
            </div>
            <div className="max-h-[55vh] overflow-y-auto p-2 space-y-0.5">
              {cmdItems.length === 0 ? (
                <div className="py-10 text-center text-xs text-slate-500">没有匹配的页面、流程或指令</div>
              ) : (
                cmdItems.map((it, idx) => {
                  const Icon = it.icon
                  const selected = idx === cmdIndex
                  return (
                    <button
                      key={it.id}
                      onMouseEnter={() => setCmdIndex(idx)}
                      onClick={() => executeCmd(idx)}
                      className={`w-full flex items-center gap-3 px-3 py-2.5 rounded-xl text-left transition ${
                        selected ? 'bg-sky-500/15 text-white' : 'text-slate-300 hover:bg-white/[0.04]'
                      }`}
                    >
                      <div
                        className={`w-7 h-7 rounded-lg flex items-center justify-center shrink-0 ${
                          selected ? 'bg-sky-500/20 text-sky-300' : 'bg-white/[0.05] text-slate-400'
                        }`}
                      >
                        <Icon className="w-3.5 h-3.5" />
                      </div>
                      <div className="min-w-0 flex-1">
                        <div className="text-[13px] font-medium truncate">{it.title}</div>
                        <div className="text-[11px] text-slate-500 truncate">{it.sub}</div>
                      </div>
                      <span className="text-[10px] px-2 py-0.5 rounded-md bg-white/[0.05] text-slate-400 shrink-0">
                        {it.group}
                      </span>
                      {selected && <ArrowRight className="w-3.5 h-3.5 text-sky-400 shrink-0" />}
                    </button>
                  )
                })
              )}
            </div>
            <div className="px-4 py-2 border-t border-white/[0.06] flex items-center justify-between text-[11px] text-slate-500">
              <span>↑↓ 选择 · Enter 执行</span>
              <span>AutoForge Search Everywhere</span>
            </div>
          </div>
        </div>
      )}

      {/* Mobile Companion App QR Pairing Modal */}
      {showMobileModal && (
        <div
          className="fixed inset-0 z-50 bg-black/65 backdrop-blur-md flex items-center justify-center p-4"
          onClick={() => setShowMobileModal(false)}
        >
          <div className="af-modal w-full max-w-lg p-6 space-y-4" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2.5">
                <div className="w-8 h-8 rounded-xl bg-violet-500/15 border border-violet-400/30 flex items-center justify-center">
                  <Smartphone className="w-4 h-4 text-violet-300" />
                </div>
                <div>
                  <div className="text-sm font-semibold text-white">连接手机伴侣客户端</div>
                  <div className="text-[11px] text-slate-400">支持局域网直连与 4G/5G 公网加密穿透</div>
                </div>
              </div>
              <button onClick={() => setShowMobileModal(false)} className="af-btn-ghost p-1.5">
                <X className="w-4 h-4" />
              </button>
            </div>

            <div
              className={`p-3.5 rounded-xl border space-y-2 ${
                mobileInfo?.access_mode === 'tunnel' || mobileInfo?.access_mode === 'custom_public'
                  ? 'bg-emerald-500/10 border-emerald-500/30'
                  : 'bg-white/[0.03] border-white/[0.07]'
              }`}
            >
              <div className="flex items-center justify-between gap-3">
                <div className="min-w-0">
                  <div className="text-xs font-semibold text-white">
                    {mobileInfo?.access_mode === 'cloud_relay'
                      ? `云端多用户中继已在线（设备 ${mobileInfo.device_id}）`
                      : mobileInfo?.access_mode === 'tunnel'
                      ? '公网 4G/5G HTTPS 穿透已开启'
                      : mobileInfo?.access_mode === 'custom_public'
                      ? '已绑定固定公网域名'
                      : '当前仅限同一 Wi-Fi 局域网访问'}
                  </div>
                  <div className="text-[11px] text-slate-400 mt-0.5">
                    {mobileInfo?.access_mode === 'cloud_relay' || mobileInfo?.access_mode === 'tunnel'
                      ? `已启用 6 位口令 PIN (${mobileInfo.mobile_pin}) · 已持久化，关机重启电脑后自动恢复`
                      : '点击开启 4G/5G 穿透（已内置免安装组件，开启后关机重启自动恢复）；配置固定 Token 可永久固定域名'}
                  </div>
                </div>
                {mobileInfo?.tunnel?.running ? (
                  <button
                    disabled={tunnelBusy}
                    onClick={async () => {
                      setTunnelBusy(true)
                      try {
                        const res = await api.tunnelStop()
                        setMobileInfo(res.mobile_info)
                        notify('已关闭公网穿透', 'info')
                      } catch (e: any) {
                        notify(e.message, 'error')
                      } finally {
                        setTunnelBusy(false)
                      }
                    }}
                    className="af-btn-danger text-xs py-1.5 px-3 shrink-0"
                  >
                    关闭穿透
                  </button>
                ) : (
                  <button
                    disabled={tunnelBusy}
                    onClick={async () => {
                      setTunnelBusy(true)
                      notify('正在建立 Cloudflare 公网 HTTPS 隧道（约 3~5 秒）...', 'info')
                      try {
                        const res = await api.tunnelStart()
                        setMobileInfo(res.mobile_info)
                        notify('4G/5G 公网穿透已就绪，手机扫码直连', 'success')
                      } catch (e: any) {
                        notify(`开启穿透失败: ${e.message}`, 'error')
                      } finally {
                        setTunnelBusy(false)
                      }
                    }}
                    className="af-btn-primary text-xs py-1.5 px-3 shrink-0"
                  >
                    {tunnelBusy ? '连接中...' : '开启 4G/5G 穿透'}
                  </button>
                )}
              </div>
            </div>

            <div className="flex justify-center py-1">
              <div className="p-3.5 bg-white rounded-2xl shadow-xl">
                <QRCodeSVG
                  value={buildUniversalPairingLink(mobileInfo?.mobile_url || `${window.location.origin}/mobile`, mobileInfo?.device_name)}
                  size={188}
                  level="M"
                />
              </div>
            </div>

            <div className="space-y-2.5">
              <button
                onClick={() => {
                  const link = buildUniversalPairingLink(mobileInfo?.mobile_url || `${window.location.origin}/mobile`, mobileInfo?.device_name)
                  navigator.clipboard.writeText(link)
                  setCopiedUrl(true)
                  notify('已复制配对口令，手机端一键粘贴即可秒连！', 'success')
                  setTimeout(() => setCopiedUrl(false), 2200)
                }}
                className="af-btn-primary w-full py-2.5 text-xs justify-center font-semibold"
              >
                {copiedUrl ? <Check className="w-4 h-4 text-emerald-200" /> : <Copy className="w-4 h-4" />}
                {copiedUrl ? '已复制配对链接（发到手机直接粘贴即可）' : '一键复制配对链接（含安全口令 · 手机粘贴即连）'}
              </button>
              <input
                readOnly
                className="af-input font-mono text-[11px] text-sky-300/85"
                value={buildUniversalPairingLink(mobileInfo?.mobile_url || `${window.location.origin}/mobile`, mobileInfo?.device_name)}
              />
              {mobileInfo?.lan_url && mobileInfo.access_mode !== 'lan' && (
                <div className="text-[11px] text-slate-500 font-mono">局域网直连：{mobileInfo.lan_url}</div>
              )}
              <div className="text-[11px] text-slate-400 leading-relaxed">
                在手机打开 <strong className="text-slate-200">AutoForge 伴侣 App</strong>，点「扫一扫」扫上方二维码，或点「一键粘贴连接」即可自动绑定，无需手动填写参数。
              </div>
            </div>

            <div className="flex items-center justify-between gap-2 pt-3 border-t border-white/[0.07]">
              <button
                onClick={async () => {
                  await api.createDemoApproval()
                  await refreshAll()
                  notify('已推送一条模拟截图协助到手机端', 'success')
                }}
                className="af-btn-secondary text-xs"
              >
                <BellRing className="w-3.5 h-3.5 text-violet-400" /> 发送模拟协助测试
              </button>
              <a href="/mobile" target="_blank" rel="noreferrer" className="af-btn-primary text-xs">
                <ExternalLink className="w-3.5 h-3.5" /> 本机预览手机端
              </a>
            </div>
          </div>
        </div>
      )}

      {/* Restrained Frosted Toast Stack */}
      <div className="fixed bottom-5 right-5 z-50 space-y-2 max-w-sm pointer-events-none">
        {toasts.map((t) => (
          <div
            key={t.id}
            className={`px-3.5 py-2.5 rounded-xl border text-xs shadow-glass backdrop-blur-2xl pointer-events-auto flex items-center gap-2 ${
              t.level === 'success'
                ? 'bg-[#0d1f1a]/90 border-emerald-500/35 text-emerald-100'
                : t.level === 'error'
                ? 'bg-[#221016]/90 border-rose-500/40 text-rose-100'
                : t.level === 'warn'
                ? 'bg-[#211a0e]/90 border-amber-500/35 text-amber-100'
                : 'bg-[#111827]/90 border-white/[0.12] text-slate-100'
            }`}
          >
            <span
              className={`w-1.5 h-1.5 rounded-full shrink-0 ${
                t.level === 'success'
                  ? 'bg-emerald-400'
                  : t.level === 'error'
                  ? 'bg-rose-400'
                  : t.level === 'warn'
                  ? 'bg-amber-400'
                  : 'bg-sky-400'
              }`}
            />
            <span>{t.message}</span>
          </div>
        ))}
      </div>
    </div>
  )
}
