import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { QRCodeSVG } from 'qrcode.react'
import {
  LayoutDashboard,
  Workflow as WorkflowIcon,
  BookOpenCheck,
  Clock,
  ScanEye,
  Terminal,
  Settings,
  OctagonX,
  ChevronUp,
  ChevronDown,
  Pause,
  Play,
  Trash2,
  Smartphone,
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
  PanelLeftClose,
  PanelLeftOpen,
} from 'lucide-react'
import { api, createEventSocket } from './api/client'
import { AutoForgeAppIcon } from './components/ui/BrandIcons'
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from './components/ui/tooltip'
import { Button } from './components/ui/button'
import { cn } from './lib/utils'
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
import { ApprovalsPoolsView } from './components/ApprovalsPools/ApprovalsPoolsView'
import { MobileApp } from './components/Mobile/MobileApp'
import { SettingsModal, type SettingsSection } from './components/SettingsModal'
import { APP_VERSION } from './constants/release'
import { isCapacitorNative } from './utils/mobileNotify'
import { buildUniversalPairingLink } from './utils/pairing'

interface ToastItem {
  id: number
  message: string
  level: 'info' | 'success' | 'warn' | 'error'
}

export type StudioTab = 'dashboard' | 'editor' | 'blueprints' | 'approvals' | 'scheduler' | 'lab' | 'runs'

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
  dashboard: { title: '首页', desc: '快捷录制与一键运行我的自动化流程' },
  editor: { title: '流程工坊', desc: '边录边编 · 智能辅助 · 断点调试' },
  blueprints: { title: '模板中心', desc: '开箱即用的 6 套标准行业模板' },
  approvals: { title: '协助与数据', desc: '手机截图审批反馈与批量数据池' },
  scheduler: { title: '定时任务', desc: '无人值守自动运行计划' },
  lab: { title: '拾取工具', desc: '高级取点、元素拾取与浏览器调试' },
  runs: { title: '运行记录', desc: '执行历史、防冲突队列与日志回溯' },
}

function DesktopStudioApp() {
  const [activeTab, setActiveTab] = useState<StudioTab>('dashboard')
  const [navCollapsed, setNavCollapsed] = useState(false)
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
  const [envInfo, setEnvInfo] = useState<{ mode: string; port?: number } | null>(null)
  const [deviceId, setDeviceId] = useState<string>('')
  const [stepStates, setStepStates] = useState<Record<string, StepExecState>>({})
  const [liveVars, setLiveVars] = useState<Record<string, any>>({})
  const [recorderTick, setRecorderTick] = useState(0)
  const [liveLogs, setLiveLogs] = useState<RunLogEntry[]>([])
  const [consoleOpen, setConsoleOpen] = useState(false)
  const [consoleHeight, setConsoleHeight] = useState(176)
  const [toasts, setToasts] = useState<ToastItem[]>([])

  // Mobile QR Pairing Modal
  const [showMobileModal, setShowMobileModal] = useState(false)
  const [mobileInfo, setMobileInfo] = useState<MobileInfo | null>(null)
  const [tunnelBusy, setTunnelBusy] = useState(false)
  const [copiedUrl, setCopiedUrl] = useState(false)

  // JetBrains-style Ctrl+K Command Palette & Ctrl+, Settings Modal
  const [cmdOpen, setCmdOpen] = useState(false)
  const [cmdQuery, setCmdQuery] = useState('')
  const [cmdIndex, setCmdIndex] = useState(0)
  const cmdInputRef = useRef<HTMLInputElement | null>(null)
  const [updateInfo, setUpdateInfo] = useState<UpdateCheckResult | null>(null)
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [settingsSection, setSettingsSection] = useState<SettingsSection>('general')

  const openSettings = useCallback((sec: SettingsSection = 'general') => {
    setSettingsSection(sec)
    setSettingsOpen(true)
  }, [])

  const notify = useCallback((message: string, level: 'info' | 'success' | 'warn' | 'error' = 'info') => {
    const id = Date.now() + Math.random()
    setToasts((prev) => [...prev.slice(-3), { id, message, level }])
    setTimeout(() => setToasts((prev) => prev.filter((t) => t.id !== id)), 4200)
  }, [])

  const checkDesktopUpdate = useCallback(
    async (force = false, openSettingsOnResult = false) => {
      try {
        const res = await api.checkUpdate(force)
        setUpdateInfo(res)
        if (openSettingsOnResult) {
          openSettings('updates')
        } else if (force) {
          notify(
            res.has_update ? `发现新版本 v${res.latest_version}，可点击一键安装升级` : `当前 v${res.current_version} 已是最新版本`,
            res.has_update ? 'success' : 'info'
          )
        }
      } catch {
        if (force || openSettingsOnResult) notify('检查更新失败，请检查网络连接', 'warn')
      }
    },
    [notify, openSettings]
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
      .then((h: any) => {
        setDesktopInteractive(h.desktop_interactive !== false)
        setIsAdmin(typeof h.is_admin === 'boolean' ? h.is_admin : null)
        if (h.env_mode) {
          setEnvInfo({ mode: String(h.env_mode), port: typeof h.port === 'number' ? h.port : undefined })
        }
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

  // Global Ctrl+K Command Palette & Ctrl+, IDEA-style Settings shortcut
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        setCmdOpen((prev) => !prev)
        setCmdQuery('')
        setCmdIndex(0)
      } else if ((e.ctrlKey || e.metaKey) && e.key === ',') {
        e.preventDefault()
        setCmdOpen(false)
        setSettingsSection('general')
        setSettingsOpen((prev) => !prev)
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
              : evt.data.reason === 'human_intervention'
              ? `✋ 检测到人工操作，已停在「${evt.data.step_name}」，可继续或点「接管续录」`
              : `断点暂停于「${evt.data.step_name}」`,
            evt.data.reason === 'error' ? 'error' : 'warn'
          )
        } else if (evt.type === 'run_log') {
          setLiveLogs((prev) => [...prev.slice(-300), evt.data])
        } else if (evt.type === 'run_finished') {
          if (evt.data.step_states) {
            if (evt.data.status === 'stopped') {
              // 手动停止：清掉耗时/进度，恢复画布原样；仅保留异常步骤标记，便于定位
              setStepStates((prev) =>
                Object.fromEntries(
                  Object.entries(prev).filter(([, v]) => v.status === 'error' || v.status === 'error_paused')
                )
              )
            } else {
              setStepStates(evt.data.step_states)
            }
          }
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

  const quickStartRecording = async () => {
    try {
      const now = new Date()
      const hh = String(now.getHours()).padStart(2, '0')
      const mm = String(now.getMinutes()).padStart(2, '0')
      const wf = await api.createWorkflow({
        name: `录制流程 ${hh}:${mm}`,
        description: '通过白色悬浮控制条一键录制生成',
        steps: [],
      })
      await refreshAll()
      setSelectedWorkflowId(wf.id)
      setActiveTab('editor')
      await api.recorderStart({
        record_delays: true,
        min_delay_ms: 400,
        delay_mode: 'wait_step',
        auto_window_activate: true,
        capture_thumbnails: true,
        ignore_studio: true,
        target_workflow_id: wf.id,
        show_pill: true,
      })
      notify('已开始录制！顶部白色悬浮条支持随时找图点、视觉巡检与插数据池，按 ESC 完成', 'success')
    } catch (e: any) {
      notify(e.message || '启动录制失败', 'error')
    }
  }

  const navGroups: {
    label: string
    items: { id: StudioTab; label: string; icon: any; badge?: number; subtleTag?: string }[]
  }[] = [
    {
      label: '工作区',
      items: [
        { id: 'dashboard', label: '首页', icon: LayoutDashboard },
        { id: 'editor', label: '流程工坊', icon: WorkflowIcon, subtleTag: workflows.length ? String(workflows.length) : undefined },
        { id: 'blueprints', label: '模板中心', icon: BookOpenCheck, subtleTag: blueprints.length ? String(blueprints.length) : '6' },
      ],
    },
    {
      label: '自动化',
      items: [
        { id: 'approvals', label: '协助与数据', icon: Smartphone, badge: pendingApprovals },
        { id: 'scheduler', label: '定时任务', icon: Clock, subtleTag: stats?.active_schedules ? String(stats.active_schedules) : undefined },
        { id: 'runs', label: '运行记录', icon: Terminal, badge: activeRuns.length },
      ],
    },
    {
      label: '工具',
      items: [
        { id: 'lab', label: '拾取工具', icon: ScanEye },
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
        id: 'act_settings',
        group: '系统设置',
        title: '打开系统设置 (Ctrl+,)',
        sub: '环境自检 · 开机自启 · 手机远程 · 变量密码库 · AI 引擎 · 软件更新',
        icon: Settings,
        action: () => openSettings('general'),
      },
      {
        id: 'act_updates',
        group: '系统设置',
        title: updateInfo?.has_update ? `发现新版本 v${updateInfo.latest_version} — 检查与安装更新` : '检查软件更新与关于',
        sub: '查看当前版本与一键增量升级',
        icon: Download,
        action: () => {
          openSettings('updates')
          checkDesktopUpdate(true, false)
        },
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
        sub: `${w.steps.length} 步骤 · ${w.description || w.category}`,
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

  const startConsoleResize = (e: React.MouseEvent) => {
    e.preventDefault()
    const startY = e.clientY
    const startH = consoleHeight
    const maxH = typeof window !== 'undefined' ? Math.round(window.innerHeight * 0.7) : 600
    const onMove = (ev: MouseEvent) => {
      setConsoleHeight(Math.min(maxH, Math.max(100, startH - (ev.clientY - startY))))
    }
    const onUp = () => {
      window.removeEventListener('mousemove', onMove)
      window.removeEventListener('mouseup', onUp)
    }
    window.addEventListener('mousemove', onMove)
    window.addEventListener('mouseup', onUp)
  }

  return (
    <TooltipProvider delayDuration={250}>
    <div className="h-screen w-screen flex bg-[#f5f6f8] text-[#18181b] overflow-hidden select-none">
      {/* Left Navigation Sidebar — Crisp Architectural Shell with Airy Inner Navigation */}
      <aside
        className="relative shrink-0 bg-white border-r border-[#e4e4e7] flex flex-col"
        style={{ width: navCollapsed ? 56 : 220 }}
      >
        {navCollapsed ? (
          /* Collapsed rail: logo only — click the logo to expand, nothing overlaps it */
          <div className="h-14 shrink-0 border-b border-[#f0f1f4] flex items-center justify-center">
            <Tooltip>
              <TooltipTrigger asChild>
                <button
                  onClick={() => setNavCollapsed(false)}
                  className="group relative w-9 h-9 rounded-xl flex items-center justify-center hover:bg-[#f4f5f7] transition"
                >
                  <AutoForgeAppIcon className="w-7 h-7 shrink-0 drop-shadow-sm transition-opacity group-hover:opacity-0" />
                  <PanelLeftOpen className="absolute w-4 h-4 text-[#2563eb] opacity-0 group-hover:opacity-100 transition-opacity" />
                </button>
              </TooltipTrigger>
              <TooltipContent side="right">展开导航</TooltipContent>
            </Tooltip>
          </div>
        ) : (
          <div className="h-14 shrink-0 px-4 border-b border-[#f0f1f4] flex items-center gap-3">
            <AutoForgeAppIcon className="w-8 h-8 shrink-0 drop-shadow-sm" />
            <div className="min-w-0 flex-1">
              <div className="text-[14.5px] font-semibold tracking-tight text-[#18181b] leading-none">AutoForge</div>
              <div className="text-[10px] font-mono text-[#a1a1aa] mt-1 tracking-wider">STUDIO · v{APP_VERSION}</div>
            </div>
            <Tooltip>
              <TooltipTrigger asChild>
                <button
                  onClick={() => setNavCollapsed(true)}
                  className="p-1.5 rounded-lg text-[#71717a] hover:bg-[#f4f5f7] hover:text-[#18181b] transition"
                >
                  <PanelLeftClose className="w-4 h-4" />
                </button>
              </TooltipTrigger>
              <TooltipContent side="right">收缩为图标</TooltipContent>
            </Tooltip>
          </div>
        )}

        <nav className={cn('flex-1 overflow-y-auto py-4 space-y-6', navCollapsed ? 'px-1.5 space-y-4' : 'px-3')}>
          {navGroups.map((group) => (
            <div key={group.label} className="space-y-1">
              {!navCollapsed && (
                <div className="px-3 pb-1 text-[10.5px] font-medium tracking-wider text-[#a1a1aa]">
                  {group.label}
                </div>
              )}
              {group.items.map((item) => {
                const Icon = item.icon
                const active = activeTab === item.id
                const baseCls = cn(
                  'group relative flex items-center rounded-xl text-[13px] font-medium transition duration-150',
                  active
                    ? 'bg-[#eff6ff] text-[#1d4ed8]'
                    : 'text-[#52525b] hover:bg-[#f4f5f7] hover:text-[#18181b]',
                  navCollapsed ? 'w-full justify-center px-0 py-2' : 'w-full gap-2.5 px-3 py-2'
                )
                const button = (
                  <button key={item.id} onClick={() => setActiveTab(item.id)} className={baseCls}>
                    <Icon className={cn('w-4 h-4 shrink-0 transition', active ? 'text-[#2563eb]' : 'text-[#71717a] group-hover:text-[#18181b]')} />
                    {!navCollapsed && <span className="truncate">{item.label}</span>}
                    {!navCollapsed &&
                      (item.badge && item.badge > 0 ? (
                        <span
                          className={cn(
                            'ml-auto px-2 py-0.5 text-[10px] font-mono rounded-full font-semibold tabular-nums',
                            item.id === 'approvals' ? 'bg-[#dc2626] text-white af-on-color' : 'bg-[#dbeafe] text-[#1d4ed8]'
                          )}
                        >
                          {item.badge}
                        </span>
                      ) : item.subtleTag ? (
                        <span className="ml-auto text-[10.5px] font-mono text-[#a1a1aa] tabular-nums">{item.subtleTag}</span>
                      ) : null)}
                    {navCollapsed && item.badge && item.badge > 0 && (
                      <span className="absolute top-1 right-1 w-1.5 h-1.5 rounded-full bg-[#dc2626]" />
                    )}
                  </button>
                )
                return navCollapsed ? (
                  <Tooltip key={item.id}>
                    <TooltipTrigger asChild>{button}</TooltipTrigger>
                    <TooltipContent side="right">{item.label}</TooltipContent>
                  </Tooltip>
                ) : (
                  button
                )
              })}
            </div>
          ))}
        </nav>

        {/* Bottom IDEA-style Preferences Trigger + Quiet Status Cluster */}
        <div className={cn('pb-2 pt-2.5 border-t border-[#f0f1f4]', navCollapsed ? 'px-1.5' : 'px-3')}>
          {navCollapsed ? (
            <Tooltip>
              <TooltipTrigger asChild>
                <button
                  onClick={() => openSettings('general')}
                  className="group relative w-full flex items-center justify-center py-2 rounded-xl text-[#52525b] hover:bg-[#f4f5f7] hover:text-[#18181b] transition"
                  title="打开系统设置弹窗 (Ctrl+,)"
                >
                  <Settings className="w-4 h-4 shrink-0 text-[#71717a] group-hover:text-[#18181b] transition" />
                  {updateInfo?.has_update && (
                    <span className="absolute top-1.5 right-1.5 w-1.5 h-1.5 rounded-full bg-[#2563eb] animate-pulse" />
                  )}
                </button>
              </TooltipTrigger>
              <TooltipContent side="right">系统设置 (Ctrl+,)</TooltipContent>
            </Tooltip>
          ) : (
            <button
              onClick={() => openSettings('general')}
              className="group w-full flex items-center gap-2.5 px-3 py-2 rounded-xl text-[13px] font-medium text-[#52525b] hover:bg-[#f4f5f7] hover:text-[#18181b] transition"
              title="打开系统设置弹窗 (Ctrl+,)"
            >
              <Settings className="w-4 h-4 shrink-0 text-[#71717a] group-hover:text-[#18181b] transition" />
              <span className="truncate">系统设置</span>
              {updateInfo?.has_update ? (
                <span className="ml-auto flex items-center gap-1 px-2 py-0.5 rounded-full bg-[#eff6ff] text-[10px] font-medium text-[#1d4ed8]">
                  <span className="w-1.5 h-1.5 rounded-full bg-[#2563eb] animate-pulse" />
                  新版
                </span>
              ) : (
                <kbd className="af-kbd ml-auto text-[9.5px]">Ctrl+,</kbd>
              )}
            </button>
          )}
        </div>

        {!navCollapsed && (
          <div className="mx-3 mb-3 px-3.5 py-2.5 rounded-xl bg-[#fafafa] border border-[#eceef2] text-[11px] space-y-1.5">
            <div className="flex items-center justify-between text-[#71717a]">
              <span className="flex items-center gap-1.5">
                <span>引擎状态</span>
                {envInfo?.mode === 'dev' && (
                  <span
                    className="px-1.5 py-0.5 rounded bg-[#fffbeb] text-[#b45309] border border-[#fde68a] font-mono text-[9.5px] font-semibold"
                    title="开发调试环境，与已安装正式版 .exe (:18765) 端口与数据完全隔离"
                  >
                    DEV{envInfo.port ? ` :${envInfo.port}` : ''}
                  </span>
                )}
              </span>
              <span className={`flex items-center gap-1.5 font-mono text-[10.5px] font-medium ${wsConnected ? 'text-[#15803d]' : 'text-[#dc2626]'}`}>
                <span className={`w-1.5 h-1.5 rounded-full ${wsConnected ? 'bg-[#16a34a]' : 'bg-[#dc2626]'}`} />
                {wsConnected ? '就绪' : '离线'}
              </span>
            </div>
            <div className="flex items-center justify-between text-[#71717a]">
              <span>搜索 / 急停</span>
              <div className="flex items-center gap-1">
                <kbd className="af-kbd">Ctrl+K</kbd>
                <kbd className="af-kbd text-[#dc2626]">F12</kbd>
              </div>
            </div>
          </div>
        )}

      </aside>

      {/* Main Content Area */}
      <div className="flex-1 flex flex-col min-w-0 min-h-0">
        {/* Top Global Header Bar — Structured Architectural Divider + Minimalist Icon Utility Rail */}
        <header className="h-14 shrink-0 px-6 bg-white/95 backdrop-blur-xl border-b border-[#e4e4e7] flex items-center justify-between gap-4">
          <div className="flex items-center gap-3 min-w-0">
            {activeRuns.length > 0 ? (
              <div className="flex items-center gap-2">
                <div className="flex items-center gap-2 px-3 py-1.5 rounded-full bg-[#e8f0fe] border border-[#c2e7ff] text-xs">
                  <span className={`w-2 h-2 rounded-full ${activeRuns[0].paused ? 'bg-[#f9ab00]' : 'bg-[#1a73e8] animate-pulse'}`} />
                  <span className="text-[#174ea6] font-medium truncate max-w-xs">
                    {activeRuns[0].paused ? '已暂停 · ' : '执行中 · '}
                    {activeRuns[0].workflow_name}
                  </span>
                  <button
                    onClick={() => (activeRuns[0].paused ? api.resumeRun(activeRuns[0].run_id) : api.pauseRun(activeRuns[0].run_id))}
                    className="p-0.5 rounded hover:bg-[#d2e3fc] text-[#1967d2]"
                    title={activeRuns[0].paused ? '继续执行' : '暂停'}
                  >
                    {activeRuns[0].paused ? <Play className="w-3.5 h-3.5" /> : <Pause className="w-3.5 h-3.5" />}
                  </button>
                </div>
                {(stats?.queue?.queued_count || 0) > 0 && (
                  <button
                    onClick={() => setActiveTab('runs')}
                    className="px-2.5 py-1 rounded-full bg-[#fef7e0] border border-[#fdd663] text-[11px] text-[#b06000] font-mono hover:bg-[#feefc3] transition"
                    title="点击查看排队详情、插队或取消排队"
                  >
                    排队中 +{stats?.queue?.queued_count}
                  </button>
                )}
              </div>
            ) : (
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <span className="text-[14px] font-semibold text-[#202124] truncate">{TAB_TITLES[activeTab].title}</span>
                  <span className="hidden xl:inline text-xs text-[#5f6368] truncate">· {TAB_TITLES[activeTab].desc}</span>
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
              className="hidden md:flex items-center gap-2.5 px-3.5 py-1.5 rounded-full bg-[#f1f3f4] hover:bg-[#e8eaed] border border-transparent text-xs text-[#5f6368] hover:text-[#202124] transition w-56 lg:w-64"
              title="按 Ctrl+K 快速搜索流程、标准案例与工具"
            >
              <Search className="w-3.5 h-3.5 text-[#5f6368] shrink-0" />
              <span className="truncate">搜索流程、案例或指令...</span>
              <kbd className="af-kbd ml-auto shrink-0">Ctrl K</kbd>
            </button>

            {/* Minimalist Icon-Only Global Utility Rail (Phone / Console / Emergency Stop) */}
            <div className="flex items-center gap-1.5 ml-1">
              <Tooltip>
                <TooltipTrigger asChild>
                  <Button
                    variant="ghost"
                    size="icon"
                    onClick={openMobileModal}
                    className="relative h-8 w-8 rounded-lg text-[#52525b] hover:text-[#18181b] hover:bg-[#f4f4f5]"
                  >
                    <Smartphone className="w-4 h-4" />
                    {pendingApprovals > 0 && (
                      <span className="absolute -top-0.5 -right-0.5 min-w-[16px] h-4 px-1 rounded-full bg-[#dc2626] text-white af-on-color text-[9.5px] font-mono font-bold tabular-nums flex items-center justify-center leading-none shadow-sm">
                        {pendingApprovals}
                      </span>
                    )}
                  </Button>
                </TooltipTrigger>
                <TooltipContent>手机伴侣扫码连接 / 4G 穿透{pendingApprovals > 0 ? `（${pendingApprovals} 条待处理）` : ''}</TooltipContent>
              </Tooltip>

              <Tooltip>
                <TooltipTrigger asChild>
                  <Button
                    variant={consoleOpen ? 'tonalBlue' : 'ghost'}
                    size="icon"
                    onClick={() => setConsoleOpen(!consoleOpen)}
                    className="relative h-8 w-8 rounded-lg"
                  >
                    <Terminal className="w-4 h-4" />
                    {liveLogs.length > 0 && !consoleOpen && (
                      <span className="absolute top-1.5 right-1.5 w-1.5 h-1.5 rounded-full bg-[#1a73e8]" />
                    )}
                  </Button>
                </TooltipTrigger>
                <TooltipContent>{consoleOpen ? '收起实时日志终端' : `展开实时日志终端 (${liveLogs.length} 条)`}</TooltipContent>
              </Tooltip>

              <Tooltip>
                <TooltipTrigger asChild>
                  <Button
                    variant="ghost"
                    size="icon"
                    onClick={async () => {
                      const res = await api.stopAllRuns()
                      notify(res.stopped > 0 ? `已紧急停止 ${res.stopped} 个运行中任务` : '当前没有运行中的任务', res.stopped > 0 ? 'warn' : 'info')
                    }}
                    className="h-8 w-8 rounded-lg text-[#dc2626] hover:bg-[#fef2f2] hover:text-[#b91c1c]"
                  >
                    <OctagonX className="w-4 h-4" />
                  </Button>
                </TooltipTrigger>
                <TooltipContent>全局紧急停止全部任务 (F12)</TooltipContent>
              </Tooltip>
            </div>
          </div>
        </header>

        {/* Non-interactive Windows Session Warning Banner */}
        {!desktopInteractive && (
          <div className="px-5 py-2 bg-[#fef7e0] border-b border-[#fdd663] text-xs text-[#b06000] flex items-center justify-between gap-3">
            <span>
              当前后端运行在隔离桌面会话中（无法捕获真实键鼠）。请在 Windows 桌面双击{' '}
              <code className="px-1.5 py-0.5 rounded bg-white border border-[#fdd663] font-mono text-[#b06000]">启动_AutoForge.bat</code> 启动服务。
            </span>
          </div>
        )}

        {/* Active View */}
        <main className="flex-1 min-h-0 overflow-hidden select-text">
          {activeTab === 'dashboard' && (
            <DashboardView
              stats={stats}
              workflows={workflows}
              runs={runs}
              onOpenWorkflow={(id) => {
                setSelectedWorkflowId(id)
                setActiveTab('editor')
              }}
              onQuickRecord={quickStartRecording}
              onNavigate={(tab) => {
                if (tab === 'vault') {
                  openSettings('general')
                } else {
                  setActiveTab(tab as StudioTab)
                }
              }}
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
              onClearRunStates={() => setStepStates({})}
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
        </main>

        {/* Collapsible Live Log Terminal Drawer — Clean Google Console Drawer */}
        {consoleOpen && (
          <div
            className="relative shrink-0 border-t border-slate-200 bg-white flex flex-col select-text"
            style={{ height: consoleHeight }}
          >
            {/* Height drag handle — consistent look with the column resizers */}
            <div
              onMouseDown={startConsoleResize}
              title="上下拖拽调整日志高度"
              className="group/resizer absolute top-0 inset-x-0 h-1.5 cursor-row-resize hover:bg-[#3b82f6]/40 transition-colors flex items-center justify-center z-10"
            >
              <span className="w-9 h-[3px] rounded-full bg-transparent group-hover/resizer:bg-[#2563eb] transition-colors" />
            </div>
            <div className="px-4 py-1.5 border-b border-slate-100 bg-[#f8fafd] flex items-center justify-between text-xs">
              <span className="font-medium text-[#202124] flex items-center gap-1.5">
                <Terminal className="w-3.5 h-3.5 text-[#1a73e8]" /> 实时运行日志
                <span className="font-mono text-[10px] text-[#5f6368]">({liveLogs.length})</span>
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
            <div className="flex-1 overflow-y-auto px-4 py-2 font-mono text-[11.5px] space-y-0.5 bg-[#fcfdff]">
              {liveLogs.length === 0 ? (
                <div className="text-[#80868b]">等待任务执行输出...</div>
              ) : (
                liveLogs.map((l, i) => (
                  <div key={i} className="flex items-start gap-2.5 leading-relaxed">
                    <span className="text-[#80868b] shrink-0 tabular-nums">{l.timestamp}</span>
                    <span
                      className={
                        l.level === 'error'
                          ? 'text-[#c5221f]'
                          : l.level === 'warn'
                          ? 'text-[#b06000]'
                          : l.level === 'success'
                          ? 'text-[#137333]'
                          : 'text-[#202124]'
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

        {/* Structured Bottom Status Bar */}
        <footer className="h-7 shrink-0 px-5 bg-white border-t border-[#e4e4e7] flex items-center justify-between gap-4 text-[11px] font-mono text-[#71717a] select-none">
          <div className="flex items-center gap-4 min-w-0">
            <span className={`flex items-center gap-1.5 ${wsConnected ? 'text-[#15803d]' : 'text-[#dc2626]'}`}>
              <span className={`w-1.5 h-1.5 rounded-full ${wsConnected ? 'bg-[#16a34a]' : 'bg-[#dc2626]'}`} />
              {wsConnected ? 'ENGINE READY' : 'OFFLINE'}
            </span>
            {isAdmin !== null && (
              <span
                className={`hidden sm:inline ${isAdmin ? 'text-[#15803d]' : 'text-[#b45309]'}`}
                title={
                  isAdmin
                    ? '当前以管理员权限运行，可直接操控向日葵、ToDesk 等高权限窗口'
                    : '当前为标准用户权限；如需自动化向日葵等管理员软件，请右键「启动_AutoForge.bat」以管理员身份运行'
                }
              >
                {isAdmin ? '权限: 管理员 ✓' : '权限: 标准（操向日葵建议管理员启动）'}
              </span>
            )}
            <button
              onClick={() => setActiveTab('runs')}
              className="hidden md:inline text-[#52525b] hover:text-[#18181b] transition tabular-nums"
              title="查看并发槽位与防撞车队列"
            >
              桌面锁: {stats?.queue?.desktop_busy ? '占用' : '空闲'} · 后台: {stats?.queue?.background_running ?? 0}/
              {stats?.queue?.max_background_workers ?? 4}
              {(stats?.queue?.queued_count || 0) > 0 ? ` · 排队 ${stats?.queue?.queued_count}` : ''}
            </button>
          </div>
          <div className="flex items-center gap-3 shrink-0">
            {deviceId && (
              <button onClick={openMobileModal} className="text-[#52525b] hover:text-[#1a73e8] transition" title="点击打开手机配对二维码与云中继设置">
                设备码: {deviceId}
              </button>
            )}
            <button
              onClick={() => openSettings('updates')}
              className={`inline-flex items-center gap-1.5 hover:text-[#1a73e8] transition ${
                updateInfo?.has_update ? 'text-[#1d4ed8] font-semibold' : 'text-[#71717a]'
              }`}
              title={updateInfo?.has_update ? `发现新版本 v${updateInfo.latest_version}，点击打开设置升级` : '点击查看软件版本与更新'}
            >
              {updateInfo?.has_update && <span className="w-1.5 h-1.5 rounded-full bg-[#1a73e8] animate-pulse" />}
              v{updateInfo?.current_version || APP_VERSION}
              {updateInfo?.has_update ? ` → v${updateInfo.latest_version}` : ''}
            </button>
            <span className="hidden lg:inline text-[#a1a1aa]">Ctrl+, 设置 · Ctrl+K 搜索 · F12 急停</span>
          </div>
        </footer>
      </div>

      {/* JetBrains IDEA-Style System Settings Modal (includes Updates & About) */}
      <SettingsModal
        open={settingsOpen}
        initialSection={settingsSection}
        updateInfo={updateInfo}
        onCheckUpdate={(force) => checkDesktopUpdate(Boolean(force), false)}
        onClose={() => setSettingsOpen(false)}
        onNotify={notify}
      />

      {/* JetBrains-style Ctrl+K Command Palette */}
      {cmdOpen && (
        <div
          className="fixed inset-0 z-50 bg-slate-900/40 backdrop-blur-sm flex items-start justify-center pt-[12vh] px-4"
          onClick={() => setCmdOpen(false)}
        >
          <div className="w-full max-w-xl bg-white rounded-2xl border border-[#e4e4e7] shadow-2xl overflow-hidden" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center gap-3 px-4 py-3 border-b border-[#e4e4e7]">
              <Command className="w-4 h-4 text-[#1a73e8] shrink-0" />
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
                placeholder="输入关键词快速跳转页面、打开流程、系统设置或执行工具..."
                className="flex-1 bg-transparent text-sm text-[#18181b] placeholder-[#a1a1aa] focus:outline-none"
              />
              <kbd className="af-kbd">ESC</kbd>
            </div>
            <div className="max-h-[55vh] overflow-y-auto p-2 space-y-0.5">
              {cmdItems.length === 0 ? (
                <div className="py-10 text-center text-xs text-[#71717a]">没有匹配的页面、流程或指令</div>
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
                        selected ? 'bg-[#eff6ff] text-[#1d4ed8]' : 'text-[#27272a] hover:bg-[#f4f4f5]'
                      }`}
                    >
                      <div
                        className={`w-7 h-7 rounded-lg flex items-center justify-center shrink-0 ${
                          selected ? 'bg-[#dbeafe] text-[#1d4ed8]' : 'bg-[#f4f4f5] text-[#52525b]'
                        }`}
                      >
                        <Icon className="w-3.5 h-3.5" />
                      </div>
                      <div className="min-w-0 flex-1">
                        <div className="text-[13px] font-medium truncate">{it.title}</div>
                        <div className="text-[11px] text-[#71717a] truncate">{it.sub}</div>
                      </div>
                      <span className="text-[10px] px-2 py-0.5 rounded-md bg-[#f4f4f5] border border-[#e4e4e7] text-[#52525b] shrink-0">
                        {it.group}
                      </span>
                      {selected && <ArrowRight className="w-3.5 h-3.5 text-[#1a73e8] shrink-0" />}
                    </button>
                  )
                })
              )}
            </div>
            <div className="px-4 py-2 border-t border-[#e4e4e7] bg-[#fafafa] flex items-center justify-between text-[11px] text-[#71717a]">
              <span>↑↓ 选择 · Enter 执行</span>
              <span>AutoForge Search Everywhere</span>
            </div>
          </div>
        </div>
      )}

      {/* Mobile Companion App QR Pairing Modal */}
      {showMobileModal && (
        <div
          className="fixed inset-0 z-50 bg-slate-900/40 backdrop-blur-sm flex items-center justify-center p-4"
          onClick={() => setShowMobileModal(false)}
        >
          <div className="w-full max-w-lg bg-white rounded-2xl border border-[#e4e4e7] shadow-2xl p-6 space-y-4" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2.5">
                <div className="w-8 h-8 rounded-xl bg-[#f5f3ff] border border-[#ddd6fe] flex items-center justify-center">
                  <Smartphone className="w-4 h-4 text-[#7c3aed]" />
                </div>
                <div>
                  <div className="text-sm font-semibold text-[#18181b]">连接手机伴侣客户端</div>
                  <div className="text-[11px] text-[#71717a]">支持局域网直连与 4G/5G 公网加密穿透</div>
                </div>
              </div>
              <button onClick={() => setShowMobileModal(false)} className="af-btn-ghost p-1.5">
                <X className="w-4 h-4" />
              </button>
            </div>

            <div
              className={`p-3.5 rounded-xl border space-y-2 ${
                mobileInfo?.access_mode === 'tunnel' || mobileInfo?.access_mode === 'custom_public'
                  ? 'bg-[#f0fdf4] border-[#bbf7d0]'
                  : 'bg-[#fafafa] border-[#e4e4e7]'
              }`}
            >
              <div className="flex items-center justify-between gap-3">
                <div className="min-w-0">
                  <div className="text-xs font-semibold text-[#18181b]">
                    {mobileInfo?.access_mode === 'cloud_relay'
                      ? `云端多用户中继已在线（设备 ${mobileInfo.device_id}）`
                      : mobileInfo?.access_mode === 'tunnel'
                      ? '公网 4G/5G HTTPS 穿透已开启'
                      : mobileInfo?.access_mode === 'custom_public'
                      ? '已绑定固定公网域名'
                      : '当前仅限同一 Wi-Fi 局域网访问'}
                  </div>
                  <div className="text-[11px] text-[#52525b] mt-0.5">
                    {mobileInfo?.access_mode === 'cloud_relay' || mobileInfo?.access_mode === 'tunnel'
                      ? `已启用 6 位口令 PIN (${mobileInfo.mobile_pin}) · 已持久化，关机重启电脑后自动恢复`
                      : '点击开启 4G/5G 穿透（已内置免安装组件，开启后关机重启自动恢复）；配置固定 Token 可永久固定域名'}
                  </div>
                </div>
                {mobileInfo?.tunnel?.running ? (
                  <Button
                    variant="destructive"
                    size="sm"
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
                    className="shrink-0"
                  >
                    关闭穿透
                  </Button>
                ) : (
                  <Button
                    variant="brand"
                    size="sm"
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
                    className="shrink-0"
                  >
                    {tunnelBusy ? '连接中...' : '开启 4G/5G 穿透'}
                  </Button>
                )}
              </div>
            </div>

            <div className="flex justify-center py-1">
              <div className="p-3.5 bg-white rounded-2xl border border-[#e4e4e7] shadow-sm">
                <QRCodeSVG
                  value={buildUniversalPairingLink(mobileInfo?.mobile_url || `${window.location.origin}/mobile`, mobileInfo?.device_name)}
                  size={188}
                  level="M"
                />
              </div>
            </div>

            <div className="space-y-2.5">
              <Button
                variant="brand"
                onClick={() => {
                  const link = buildUniversalPairingLink(mobileInfo?.mobile_url || `${window.location.origin}/mobile`, mobileInfo?.device_name)
                  navigator.clipboard.writeText(link)
                  setCopiedUrl(true)
                  notify('已复制配对口令，手机端一键粘贴即可秒连！', 'success')
                  setTimeout(() => setCopiedUrl(false), 2200)
                }}
                className="w-full h-10 text-xs font-semibold"
              >
                {copiedUrl ? <Check className="w-4 h-4" /> : <Copy className="w-4 h-4" />}
                {copiedUrl ? '已复制配对链接（发到手机直接粘贴即可）' : '一键复制配对链接（含安全口令 · 手机粘贴即连）'}
              </Button>
              <input
                readOnly
                className="af-input font-mono text-[11px] text-[#1d4ed8]"
                value={buildUniversalPairingLink(mobileInfo?.mobile_url || `${window.location.origin}/mobile`, mobileInfo?.device_name)}
              />
              {mobileInfo?.lan_url && mobileInfo.access_mode !== 'lan' && (
                <div className="text-[11px] text-[#71717a] font-mono">局域网直连：{mobileInfo.lan_url}</div>
              )}
              <div className="text-[11px] text-[#52525b] leading-relaxed">
                在手机打开 <strong className="text-[#18181b]">AutoForge 伴侣 App</strong>，点「扫一扫」扫上方二维码，或点「一键粘贴连接」即可自动绑定，无需手动填写参数。
              </div>
            </div>

            <div className="flex items-center justify-between gap-2 pt-3 border-t border-[#e4e4e7]">
              <Button
                variant="outline"
                size="sm"
                onClick={async () => {
                  await api.createDemoApproval()
                  await refreshAll()
                  notify('已推送一条模拟截图协助到手机端', 'success')
                }}
              >
                <BellRing className="w-3.5 h-3.5 text-[#7c3aed]" /> 发送模拟协助测试
              </Button>
              <a href="/mobile" target="_blank" rel="noreferrer" className="af-btn-primary text-xs">
                <ExternalLink className="w-3.5 h-3.5" /> 本机预览手机端
              </a>
            </div>
          </div>
        </div>
      )}

      {/* Google Material 3 Light Toast Stack */}
      <div className="fixed bottom-5 right-5 z-50 space-y-2 max-w-sm pointer-events-none">
        {toasts.map((t) => (
          <div
            key={t.id}
            className={`px-4 py-2.5 rounded-2xl border text-xs shadow-[0_8px_24px_rgba(32,33,36,0.14)] bg-white pointer-events-auto flex items-center gap-2.5 ${
              t.level === 'success'
                ? 'border-[#a8dab5] text-[#137333]'
                : t.level === 'error'
                ? 'border-[#f6aea9] text-[#c5221f]'
                : t.level === 'warn'
                ? 'border-[#fdd663] text-[#b06000]'
                : 'border-slate-200 text-[#202124]'
            }`}
          >
            <span
              className={`w-2 h-2 rounded-full shrink-0 ${
                t.level === 'success'
                  ? 'bg-[#1e8e3e]'
                  : t.level === 'error'
                  ? 'bg-[#d93025]'
                  : t.level === 'warn'
                  ? 'bg-[#f9ab00]'
                  : 'bg-[#1a73e8]'
              }`}
            />
            <span className="font-medium">{t.message}</span>
          </div>
        ))}
      </div>
    </div>
    </TooltipProvider>
  )
}
