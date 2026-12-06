import React, { useCallback, useEffect, useState } from 'react'
import {
  BellRing,
  Database,
  Cpu,
  Terminal,
  Send,
  XCircle,
  CheckCircle2,
  Play,
  OctagonX,
  Plus,
  RotateCcw,
  RefreshCw,
  Crosshair,
  Lock,
  Sparkles,
  Volume2,
  Server,
  Trash2,
  X,
  Download,
  Wifi,
  QrCode,
  ClipboardPaste,
  ChevronDown,
} from 'lucide-react'
import {
  api,
  createEventSocket,
  getActiveHost,
  getStoredPin,
  listSavedHosts,
  resolveMediaUrl,
  SavedPCHost,
  saveHostsList,
  setActiveHost,
  setStoredPin,
} from '../../api/client'
import {
  isCapacitorNative,
  registerCompanionSW,
  requestAlertPermissions,
  triggerUrgentNotification,
} from '../../utils/mobileNotify'
import { APP_VERSION } from '../../constants/release'
import {
  checkMobileAppUpdate,
  dismissVersion,
  getDismissedVersion,
  type MobileUpdateInfo,
} from '../../utils/appUpdater'
import { parsePairingString } from '../../utils/pairing'
import { QrScannerModal } from './QrScannerModal'
import type { ApprovalItem, DashboardStats, DataPool, RunLogEntry, Workflow } from '../../types'

export const MobileApp: React.FC = () => {
  const [tab, setTab] = useState<'approvals' | 'pools' | 'workers' | 'monitor'>('approvals')
  const [pinLocked, setPinLocked] = useState(false)
  const [pinInput, setPinInput] = useState('')
  const [wsOnline, setWsOnline] = useState(false)

  const [approvals, setApprovals] = useState<ApprovalItem[]>([])
  const [pools, setPools] = useState<DataPool[]>([])
  const [activePool, setActivePool] = useState<DataPool | null>(null)
  const [workflows, setWorkflows] = useState<Workflow[]>([])
  const [stats, setStats] = useState<DashboardStats | null>(null)
  const [logs, setLogs] = useState<RunLogEntry[]>([])

  // Approval inputs & click points
  const [codeInputs, setCodeInputs] = useState<Record<string, string>>({})
  const [clickPts, setClickPts] = useState<Record<string, { x: number; y: number }>>({})
  // Pool quick push
  const [pushText, setPushText] = useState('')
  const [toast, setToast] = useState<{ msg: string; ok: boolean } | null>(null)
  // Native/PWA Alerting + Multi-PC Host Switcher
  const [alertsEnabled, setAlertsEnabled] = useState(() =>
    typeof Notification !== 'undefined' ? Notification.permission === 'granted' : false
  )
  const [showHostDrawer, setShowHostDrawer] = useState(false)
  const [hosts, setHosts] = useState<SavedPCHost[]>(() => listSavedHosts())
  const [activeHostId, setActiveHostId] = useState<string | null>(() => getActiveHost()?.id || null)
  const [hostName, setHostName] = useState('')
  const [hostUrl, setHostUrl] = useState('')
  const [hostPin, setHostPin] = useState('')
  const [pairMode, setPairMode] = useState<'url' | 'relay_code'>('url')
  const [relayDomain, setRelayDomain] = useState('')
  const [relayDevId, setRelayDevId] = useState('')
  const [testingHost, setTestingHost] = useState(false)
  const [hostTestMsg, setHostTestMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const [mobileUpdate, setMobileUpdate] = useState<MobileUpdateInfo | null>(null)
  const [showUpdateModal, setShowUpdateModal] = useState(false)
  const [checkingUpdate, setCheckingUpdate] = useState(false)
  const [showQrScanner, setShowQrScanner] = useState(false)
  const [showAdvancedPair, setShowAdvancedPair] = useState(false)

  const needsInitialHost = isCapacitorNative() && !activeHostId

  const showToast = useCallback((msg: string, ok = true) => {
    setToast({ msg, ok })
    setTimeout(() => setToast(null), 3200)
  }, [])

  const runMobileUpdateCheck = useCallback(
    async (manual = false) => {
      setCheckingUpdate(true)
      try {
        const res = await checkMobileAppUpdate()
        setMobileUpdate(res)
        if (res.hasUpdate && (manual || res.latestVersion !== getDismissedVersion())) {
          setShowUpdateModal(true)
        } else if (manual) {
          showToast(
            res.status === 'ok'
              ? `当前已是最新版 v${res.currentVersion}`
              : res.error || `当前版本 v${res.currentVersion}（暂未检测到新版本）`,
            true
          )
        }
      } finally {
        setCheckingUpdate(false)
      }
    },
    [showToast]
  )

  // Register PWA Service Worker + auto-save PIN from QR link `?pin=...` + silent APK update check
  useEffect(() => {
    registerCompanionSW()
    const sp = new URLSearchParams(window.location.search)
    const qPin = sp.get('pin')
    if (qPin) {
      setStoredPin(qPin)
      window.history.replaceState({}, '', window.location.pathname)
    }
    const updT = setTimeout(() => {
      runMobileUpdateCheck(false)
    }, 2000)
    return () => clearTimeout(updT)
  }, [runMobileUpdateCheck])

  const refreshAll = useCallback(async () => {
    if (needsInitialHost) return
    try {
      const [aprs, pls, wfs, st] = await Promise.all([
        api.listApprovals(),
        api.listPools(),
        api.listWorkflows(),
        api.getStats(),
      ])
      setPinLocked(false)
      setApprovals(aprs)
      setPools(pls)
      setWorkflows(wfs)
      setStats(st)
      if (activePool) {
        const fresh = await api.getPool(activePool.id).catch(() => null)
        if (fresh) setActivePool(fresh)
      }
    } catch (e: any) {
      if (e?.pinRequired || e?.status === 401) {
        setPinLocked(true)
      }
    }
  }, [activePool?.id, needsInitialHost])

  useEffect(() => {
    if (needsInitialHost) return
    refreshAll()
    const t = setInterval(refreshAll, 6000)
    return () => clearInterval(t)
  }, [needsInitialHost])

  // Real-time WebSocket push (vibrate phone on new captcha/approval!)
  useEffect(() => {
    if (needsInitialHost) return
    let ws: WebSocket | null = null
    let timer: any = null
    const connect = () => {
      ws = createEventSocket((evt) => {
        if (evt.type === 'approval_created') {
          triggerUrgentNotification(
            `AutoForge 远程协助：${evt.data.title}`,
            evt.data.prompt || 'PC 端流程正在等待你查看截图并反馈'
          )
          showToast(`新远程协助：${evt.data.title}`, true)
          setTab('approvals')
          refreshAll()
        } else if (evt.type === 'approval_resolved' || evt.type === 'pool_updated' || evt.type === 'run_finished' || evt.type === 'run_started' || evt.type === 'queue_updated') {
          refreshAll()
        } else if (evt.type === 'run_log') {
          setLogs((prev) => [...prev.slice(-120), evt.data])
        }
      })
      ws.onopen = () => setWsOnline(true)
      ws.onclose = () => {
        setWsOnline(false)
        timer = setTimeout(connect, 2500)
      }
      ws.onerror = () => ws?.close()
    }
    connect()
    return () => {
      clearTimeout(timer)
      ws?.close()
    }
  }, [refreshAll, showToast, needsInitialHost])

  if (pinLocked) {
    return (
      <div className="min-h-screen bg-obsidian-950 text-slate-100 flex items-center justify-center p-6">
        <div className="af-card w-full max-w-sm p-6 space-y-4 text-center">
          <div className="w-12 h-12 rounded-2xl bg-cyan-500/15 border border-cyan-500/40 flex items-center justify-center mx-auto">
            <Lock className="w-6 h-6 text-cyan-400" />
          </div>
          <h1 className="text-lg font-bold text-white">AutoForge 手机客户端</h1>
          <p className="text-xs text-slate-400">服务端已启用访问口令保护，请输入 PIN 解锁</p>
          <input
            type="password"
            inputMode="numeric"
            className="af-input text-center text-lg tracking-widest font-mono py-3"
            placeholder="输入访问口令"
            value={pinInput}
            onChange={(e) => setPinInput(e.target.value)}
          />
          <button
            onClick={() => {
              setStoredPin(pinInput.trim())
              refreshAll()
            }}
            className="af-btn-primary w-full py-3 text-sm"
          >
            解锁连接服务端
          </button>
        </div>
      </div>
    )
  }

  const pendingApprovals = approvals.filter((a) => a.status === 'pending')
  const historyApprovals = approvals.filter((a) => a.status !== 'pending').slice(0, 15)
  const activeRuns = stats?.active_runs || []

  const submitApproval = async (apr: ApprovalItem, approved: boolean, choice = '') => {
    try {
      const pt = clickPts[apr.id]
      await api.resolveApproval(apr.id, {
        approved,
        text: codeInputs[apr.id] || '',
        choice,
        click_norm_x: pt?.x,
        click_norm_y: pt?.y,
      })
      showToast(approved ? '✅ 已回传，PC 端流程继续执行！' : '已拒绝并通知服务端', approved)
      setCodeInputs((p) => ({ ...p, [apr.id]: '' }))
      await refreshAll()
    } catch (e: any) {
      showToast(e.message, false)
    }
  }

  const openPool = async (id: string) => {
    try {
      setActivePool(await api.getPool(id))
    } catch (e: any) {
      showToast(e.message, false)
    }
  }

  const pushToActivePool = async () => {
    if (!activePool || !pushText.trim()) return
    try {
      const res = await api.pushPoolItems(activePool.id, { bulk_text: pushText, parse_json_lines: true })
      setPushText('')
      setActivePool(res.pool)
      await refreshAll()
      showToast(`已成功追加 ${res.added} 条配置！`, true)
    } catch (e: any) {
      showToast(e.message, false)
    }
  }

  const currentHostObj = hosts.find((h) => h.id === activeHostId) || null

  const enableStrongAlerts = async () => {
    const res = await requestAlertPermissions()
    setAlertsEnabled(res.granted)
    showToast(
      res.granted ? '已开启系统强提醒通知与提示铃声' : '已解锁提示铃声（如需锁屏横幅请在系统设置允许通知）',
      true
    )
  }

  const connectWithRawString = async (rawStr: string, verifyFirst = true, overrideName = '', overridePin = '') => {
    const parsed = parsePairingString(rawStr, overrideName)
    if (!parsed) {
      setHostTestMsg({ ok: false, text: '未能识别配对内容，请扫描电脑端二维码或粘贴完整配对链接。' })
      return
    }
    const finalPin = overridePin.trim() || parsed.pin
    setHostTestMsg(null)

    if (verifyFirst) {
      setTestingHost(true)
      try {
        const ctrl = new AbortController()
        const t = setTimeout(() => ctrl.abort(), 5000)
        const resp = await fetch(`${parsed.baseUrl}/api/health`, { signal: ctrl.signal })
        clearTimeout(t)
        if (!resp.ok) {
          setHostTestMsg({ ok: false, text: `电脑端返回异常 (HTTP ${resp.status})，请确认地址是否正确` })
          setTestingHost(false)
          return
        }
        const h = await resp.json().catch(() => ({}))
        setHostTestMsg({ ok: true, text: `连接成功！已识别 ${h.engine || 'AutoForge'} v${h.version || ''}` })
      } catch {
        setHostTestMsg({
          ok: false,
          text: '暂未连上电脑：请确认电脑端 AutoForge 已启动，且手机与电脑在同一 Wi-Fi（或已开启电脑端 4G/5G 穿透）',
        })
        setTestingHost(false)
        return
      } finally {
        setTestingHost(false)
      }
    }

    const item: SavedPCHost = {
      id: `pc_${Date.now().toString(36)}`,
      name: overrideName.trim() || parsed.name,
      baseUrl: parsed.baseUrl,
      pin: finalPin,
    }
    const next = [...hosts.filter((x) => x.baseUrl !== item.baseUrl), item]
    setHosts(next)
    saveHostsList(next)
    setActiveHost(item.id)
    setActiveHostId(item.id)
    if (finalPin) setStoredPin(finalPin)
    setHostName('')
    setHostUrl('')
    setHostPin('')
    setRelayDevId('')
    setShowHostDrawer(false)
    showToast(`已绑定并连接至「${item.name}」`, true)
    setTimeout(() => window.location.reload(), 200)
  }

  const handleOneTapPasteConnect = async () => {
    setHostTestMsg(null)
    let raw = hostUrl.trim()
    if (!raw && navigator.clipboard?.readText) {
      try {
        raw = (await navigator.clipboard.readText()).trim()
        if (raw) setHostUrl(raw)
      } catch {
        setHostTestMsg({ ok: false, text: '请在上方输入框长按粘贴电脑端复制的配对链接，再点击连接。' })
        return
      }
    }
    if (!raw) {
      setHostTestMsg({ ok: false, text: '剪贴板为空，请先在电脑端点击「一键复制配对链接」。' })
      return
    }
    await connectWithRawString(raw, true, hostName, hostPin)
  }

  const addPCHost = async (verifyFirst = true) => {
    if (pairMode === 'relay_code') {
      const dom = relayDomain.trim().replace(/\/+$/, '')
      const dev = relayDevId.trim().replace(/^\/+|\/+$/g, '')
      if (!dom || !dev) return
      const protoDom = dom.startsWith('http://') || dom.startsWith('https://') ? dom : `https://${dom}`
      await connectWithRawString(`${protoDom}/d/${dev}`, verifyFirst, hostName || dev, hostPin)
      return
    }
    await connectWithRawString(hostUrl, verifyFirst, hostName, hostPin)
  }

  // First-Run Onboarding Screen for freshly installed Android APK (1-Step QR Scan or 1-Tap Paste!)
  if (needsInitialHost) {
    return (
      <div className="min-h-[100dvh] w-screen af-ambient-bg text-slate-100 flex flex-col justify-center p-5">
        <div className="w-full max-w-md mx-auto rounded-2xl border border-white/[0.12] bg-[#0f1524]/92 backdrop-blur-2xl shadow-glass p-6 space-y-5">
          <div className="flex items-center gap-3">
            <div className="w-11 h-11 rounded-2xl bg-gradient-to-br from-sky-400 to-blue-600 flex items-center justify-center shadow-[0_6px_20px_rgba(56,189,248,0.3)] shrink-0">
              <Sparkles className="w-5 h-5 text-white" />
            </div>
            <div>
              <h1 className="text-base font-bold text-white">连接你的 AutoForge 电脑</h1>
              <p className="text-[11.5px] text-slate-400">扫一扫二维码或粘贴配对链接，1 步秒连</p>
            </div>
          </div>

          {/* Primary 1-Step Action: Scan PC QR Code */}
          <button
            type="button"
            disabled={testingHost}
            onClick={() => {
              setHostTestMsg(null)
              setShowQrScanner(true)
            }}
            className="w-full py-3.5 px-4 rounded-xl bg-gradient-to-r from-sky-500 to-blue-600 hover:from-sky-400 hover:to-blue-500 text-white text-sm font-semibold shadow-[0_8px_24px_rgba(56,189,248,0.28)] flex items-center justify-center gap-2 transition active:scale-[0.99]"
          >
            <QrCode className="w-5 h-5" /> 扫一扫电脑二维码连接
          </button>

          <div className="flex items-center gap-3 text-[11px] text-slate-500">
            <span className="h-px flex-1 bg-white/[0.08]" />
            <span>或粘贴一串配对链接</span>
            <span className="h-px flex-1 bg-white/[0.08]" />
          </div>

          {/* Single-Line Smart Input + 1-Tap Paste & Connect */}
          <div className="space-y-2.5">
            <input
              className="af-input font-mono text-xs py-2.5"
              placeholder="粘贴电脑端复制的配对链接（自动识别地址与 PIN）"
              value={hostUrl}
              onChange={(e) => {
                setHostUrl(e.target.value)
                setPairMode('url')
              }}
            />
            <button
              type="button"
              disabled={testingHost}
              onClick={handleOneTapPasteConnect}
              className="af-btn-secondary w-full py-2.5 text-xs font-medium justify-center border-sky-400/30 text-sky-200"
            >
              {testingHost ? (
                <>
                  <Wifi className="w-4 h-4 animate-pulse text-sky-400" /> 正在连接电脑...
                </>
              ) : hostUrl.trim() ? (
                <>
                  <Wifi className="w-4 h-4 text-sky-400" /> 立即验证并连接
                </>
              ) : (
                <>
                  <ClipboardPaste className="w-4 h-4 text-sky-400" /> 一键粘贴剪贴板并连接
                </>
              )}
            </button>
          </div>

          {hostTestMsg && (
            <div
              className={`rounded-xl px-3.5 py-2.5 text-xs border leading-relaxed space-y-1.5 ${
                hostTestMsg.ok
                  ? 'bg-emerald-500/10 border-emerald-400/30 text-emerald-200'
                  : 'bg-rose-500/10 border-rose-400/30 text-rose-200'
              }`}
            >
              <div>{hostTestMsg.text}</div>
              {!hostTestMsg.ok && hostUrl.trim() && (
                <button
                  type="button"
                  onClick={() => connectWithRawString(hostUrl, false, hostName, hostPin)}
                  className="text-[11px] underline text-slate-300 hover:text-white"
                >
                  跳过检测，强制保存该地址 →
                </button>
              )}
            </div>
          )}

          {/* Collapsible Advanced Manual Setup (hidden by default!) */}
          <div className="pt-1">
            <button
              type="button"
              onClick={() => setShowAdvancedPair((v) => !v)}
              className="w-full flex items-center justify-center gap-1 text-[11px] text-slate-500 hover:text-slate-300 transition py-1"
            >
              <span>高级：手动填写云中继或备注名</span>
              <ChevronDown className={`w-3.5 h-3.5 transition-transform ${showAdvancedPair ? 'rotate-180' : ''}`} />
            </button>
            {showAdvancedPair && (
              <div className="mt-2.5 p-3 rounded-xl bg-white/[0.03] border border-white/[0.08] space-y-2">
                <input
                  className="af-input text-xs"
                  placeholder="电脑备注名（可选，如：公司电脑）"
                  value={hostName}
                  onChange={(e) => setHostName(e.target.value)}
                />
                <div className="grid grid-cols-2 gap-2">
                  <input
                    className="af-input font-mono text-xs"
                    placeholder="中继域名"
                    value={relayDomain}
                    onChange={(e) => {
                      setRelayDomain(e.target.value)
                      setPairMode('relay_code')
                    }}
                  />
                  <input
                    className="af-input font-mono text-xs"
                    placeholder="设备码 pc_xxxx"
                    value={relayDevId}
                    onChange={(e) => {
                      setRelayDevId(e.target.value)
                      setPairMode('relay_code')
                    }}
                  />
                </div>
                <input
                  className="af-input font-mono text-xs"
                  placeholder="6 位口令 PIN（可选）"
                  value={hostPin}
                  onChange={(e) => setHostPin(e.target.value)}
                />
                <button
                  type="button"
                  disabled={testingHost || (!relayDomain.trim() && !hostUrl.trim())}
                  onClick={() => addPCHost(true)}
                  className="af-btn-secondary w-full py-2 text-xs justify-center"
                >
                  连接自定义主机
                </button>
              </div>
            )}
          </div>

          <div className="pt-3 border-t border-white/[0.07] flex items-center justify-between text-[11px] text-slate-500">
            <span>v{APP_VERSION} · 在电脑端右上角点「手机伴侣」取码</span>
            <button
              onClick={() => runMobileUpdateCheck(true)}
              disabled={checkingUpdate}
              className="text-sky-400 hover:underline shrink-0"
            >
              {checkingUpdate ? '检查中...' : '检查更新'}
            </button>
          </div>
        </div>

        {showQrScanner && (
          <QrScannerModal
            onClose={() => setShowQrScanner(false)}
            onDecoded={(decoded) => {
              setShowQrScanner(false)
              setHostUrl(decoded)
              connectWithRawString(decoded, true)
            }}
          />
        )}

        {showUpdateModal && mobileUpdate && (
          <div className="fixed inset-0 z-50 bg-black/75 backdrop-blur-md flex items-center justify-center p-4" onClick={() => setShowUpdateModal(false)}>
            <div className="w-full max-w-sm rounded-2xl border border-white/[0.14] bg-[#0f1626]/95 backdrop-blur-2xl shadow-glass p-5 space-y-3" onClick={(e) => e.stopPropagation()}>
              <div className="text-sm font-semibold text-white">发现新版伴侣 App v{mobileUpdate.latestVersion}</div>
              <pre className="text-xs text-slate-200 whitespace-pre-wrap font-sans leading-relaxed max-h-40 overflow-y-auto m-0">
                {mobileUpdate.notes?.trim() || '包含连接体验升级、稳定性提升与问题修复。'}
              </pre>
              <div className="flex justify-end gap-2 pt-2">
                <button onClick={() => setShowUpdateModal(false)} className="af-btn-ghost text-xs">稍后</button>
                <a href={mobileUpdate.apkUrl || mobileUpdate.releasePage} target="_blank" rel="noreferrer" className="af-btn-primary text-xs">
                  <Download className="w-3.5 h-3.5" /> 立即下载更新 APK
                </a>
              </div>
            </div>
          </div>
        )}
      </div>
    )
  }

  return (
    <div className="h-[100dvh] w-screen af-ambient-bg text-slate-100 flex flex-col overflow-hidden">
      {/* Mobile Top App Bar — Frosted Glass */}
      <header className="shrink-0 px-4 pt-3 pb-2.5 af-glass-chrome border-b flex items-center justify-between gap-2">
        <button onClick={() => setShowHostDrawer(true)} className="flex items-center gap-2.5 text-left min-w-0">
          <div className="w-8 h-8 rounded-xl bg-gradient-to-br from-sky-400 to-blue-600 flex items-center justify-center shadow-[0_2px_10px_rgba(56,189,248,0.28)] shrink-0">
            <Sparkles className="w-4 h-4 text-white" />
          </div>
          <div className="min-w-0">
            <div className="text-[13.5px] font-semibold text-white leading-none truncate">
              {currentHostObj ? currentHostObj.name : isCapacitorNative() ? '点击绑定 PC 主机' : 'AutoForge 伴侣端'}
            </div>
            <div className="text-[10.5px] font-mono mt-1 flex items-center gap-1.5 text-slate-400">
              <span className={`w-1.5 h-1.5 rounded-full ${wsOnline ? 'bg-emerald-400' : 'bg-rose-400'}`} />
              {wsOnline ? '已连 PC' : '重连中'} · 切换主机
            </div>
          </div>
        </button>
        <div className="flex items-center gap-1.5 shrink-0">
          <button
            onClick={enableStrongAlerts}
            className={`af-btn-secondary p-2 ${alertsEnabled ? 'text-emerald-400 border-emerald-500/35' : 'text-amber-300 border-amber-500/35'}`}
            title="开启强提醒声音与系统通知"
          >
            <Volume2 className="w-4 h-4" />
          </button>
          <button onClick={() => setShowHostDrawer(true)} className="af-btn-secondary p-2" title="管理与切换多台电脑主机">
            <Server className="w-4 h-4 text-sky-400" />
          </button>
          {activeRuns.length > 0 && (
            <button
              onClick={async () => {
                await api.stopAllRuns()
                showToast('已远程急停全部 PC 端任务', false)
                refreshAll()
              }}
              className="af-btn-danger py-1.5 px-2.5 text-xs"
            >
              <OctagonX className="w-3.5 h-3.5" /> 急停
            </button>
          )}
          <button onClick={refreshAll} className="af-btn-secondary p-2">
            <RefreshCw className="w-4 h-4" />
          </button>
        </div>
      </header>

      {/* Toast */}
      {toast && (
        <div className={`mx-4 mt-2 px-3.5 py-2.5 rounded-xl text-xs font-medium border ${toast.ok ? 'bg-emerald-950/90 border-emerald-500/50 text-emerald-200' : 'bg-rose-950/90 border-rose-500/50 text-rose-200'}`}>
          {toast.msg}
        </div>
      )}

      {/* Main Scrollable Content */}
      <main className="flex-1 overflow-y-auto p-4 pb-6 space-y-4">
        {/* TAB 1: APPROVALS & CAPTCHAS */}
        {tab === 'approvals' && (
          <>
            {pendingApprovals.length === 0 ? (
              <div className="af-card p-8 text-center space-y-2">
                <CheckCircle2 className="w-10 h-10 mx-auto text-emerald-400/60" />
                <div className="text-sm font-semibold text-slate-200">全部远程协助已清空</div>
                <p className="text-xs text-slate-500">PC 端录制或运行到需要人工识别/核对/反馈的画面时，这里会立即震动弹出截图卡片</p>
              </div>
            ) : (
              pendingApprovals.map((apr) => {
                const pt = clickPts[apr.id]
                return (
                  <div key={apr.id} className="af-card p-4 space-y-3 border-fuchsia-500/60 shadow-lg shadow-fuchsia-500/10">
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-1.5">
                        <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-rose-500 text-white animate-pulse">待反馈</span>
                        <span className="px-2 py-0.5 rounded-full text-[10px] bg-fuchsia-500/15 text-fuchsia-300 border border-fuchsia-500/30">
                          {apr.approval_type === 'text_input'
                            ? '回复后自动反写目标框'
                            : apr.approval_type === 'click_point'
                            ? '点击截图位置回传'
                            : '人工确认'}
                        </span>
                      </div>
                      <span className="text-[11px] font-mono text-slate-400">{apr.created_at.slice(11)}</span>
                    </div>
                    <div>
                      <div className="text-base font-bold text-white">{apr.title}</div>
                      <div className="text-xs text-cyan-300 mt-0.5">流程：{apr.workflow_name}</div>
                      {apr.prompt && <div className="text-xs text-slate-400 mt-1">{apr.prompt}</div>}
                    </div>

                    {apr.screenshot_filename && (
                      <div className="relative rounded-xl overflow-hidden border border-slate-700 bg-black">
                        <img
                          src={resolveMediaUrl(`/media/approvals/${apr.screenshot_filename}`)}
                          alt="screenshot"
                          onClick={(e) => {
                            if (apr.approval_type !== 'click_point') return
                            const rect = e.currentTarget.getBoundingClientRect()
                            setClickPts((prev) => ({
                              ...prev,
                              [apr.id]: {
                                x: (e.clientX - rect.left) / rect.width,
                                y: (e.clientY - rect.top) / rect.height,
                              },
                            }))
                          }}
                          className="w-full max-h-72 object-contain"
                        />
                        {pt && (
                          <div
                            className="absolute w-7 h-7 -ml-3.5 -mt-3.5 rounded-full border-2 border-cyan-300 bg-cyan-400/35 pointer-events-none flex items-center justify-center"
                            style={{ left: `${pt.x * 100}%`, top: `${pt.y * 100}%` }}
                          >
                            <Crosshair className="w-4 h-4 text-white" />
                          </div>
                        )}
                      </div>
                    )}

                    {apr.approval_type === 'text_input' && (
                      <input
                        className="af-input py-3 text-base font-mono tracking-wider"
                        placeholder="输入反馈内容 / 验证码 / 核对结果..."
                        value={codeInputs[apr.id] || ''}
                        onChange={(e) => setCodeInputs((p) => ({ ...p, [apr.id]: e.target.value }))}
                        onKeyDown={(e) => e.key === 'Enter' && submitApproval(apr, true)}
                      />
                    )}

                    {apr.approval_type === 'choice' && apr.options?.length > 0 ? (
                      <div className="grid grid-cols-2 gap-2">
                        {apr.options.map((opt) => (
                          <button key={opt} onClick={() => submitApproval(apr, true, opt)} className="af-btn-primary py-3 text-sm">
                            {opt}
                          </button>
                        ))}
                      </div>
                    ) : (
                      <div className="grid grid-cols-3 gap-2">
                        <button onClick={() => submitApproval(apr, false)} className="af-btn-danger py-3 text-xs">
                          <XCircle className="w-4 h-4" /> 拒绝
                        </button>
                        <button onClick={() => submitApproval(apr, true)} className="af-btn-primary col-span-2 py-3 text-sm font-semibold">
                          <Send className="w-4 h-4" /> {apr.approval_type === 'click_point' ? '提交标定点击位置' : '提交并让 PC 继续'}
                        </button>
                      </div>
                    )}
                  </div>
                )
              })
            )}

            {historyApprovals.length > 0 && (
              <div className="space-y-2 pt-2">
                <div className="text-xs font-semibold text-slate-500">最近已处理 ({historyApprovals.length})</div>
                {historyApprovals.map((a) => (
                  <div key={a.id} className="p-3 rounded-xl bg-obsidian-900/70 border border-slate-800/80 flex items-center justify-between text-xs">
                    <div className="min-w-0">
                      <div className="text-slate-200 truncate">{a.title}</div>
                      <div className="text-[11px] font-mono text-emerald-400 truncate mt-0.5">{a.response_text || a.status}</div>
                    </div>
                    <span className="text-[10px] text-slate-500 shrink-0">{a.resolved_at?.slice(11)}</span>
                  </div>
                ))}
              </div>
            )}
          </>
        )}

        {/* TAB 2: CONSUMABLE DATA POOLS */}
        {tab === 'pools' && (
          <div className="space-y-4">
            {activePool ? (
              <div className="space-y-3">
                <div className="flex items-center justify-between">
                  <button onClick={() => setActivePool(null)} className="text-xs text-cyan-400 font-medium">← 返回全部数据池</button>
                  <button
                    onClick={async () => {
                      const reset = await api.resetPool(activePool.id)
                      setActivePool(reset)
                      await refreshAll()
                      showToast('已复原全部条目为可用', true)
                    }}
                    className="af-btn-secondary text-xs py-1 px-2.5"
                  >
                    <RotateCcw className="w-3.5 h-3.5" /> 复原已用
                  </button>
                </div>

                <div className="af-card p-4 space-y-3">
                  <div className="flex items-center justify-between">
                    <h2 className="text-base font-bold text-white">{activePool.name}</h2>
                    <span className="text-xs font-mono text-emerald-400">可用 {activePool.available_count} / {activePool.total_count}</span>
                  </div>
                  <textarea
                    rows={4}
                    className="af-input font-mono text-xs"
                    placeholder={"直接粘贴新配置（每行一条，或 JSON 对象）\n点击下方按钮立即入池供 PC 端消费"}
                    value={pushText}
                    onChange={(e) => setPushText(e.target.value)}
                  />
                  <button onClick={pushToActivePool} disabled={!pushText.trim()} className="af-btn-primary w-full py-2.5 text-sm">
                    <Plus className="w-4 h-4" /> 立即补充入池
                  </button>
                </div>

                <div className="space-y-1.5">
                  {(activePool.items || []).map((it) => (
                    <div
                      key={it.id}
                      className={`p-3 rounded-xl border text-xs font-mono flex items-center justify-between ${
                        it.status === 'available' ? 'bg-obsidian-900 border-slate-800 text-slate-100' : 'bg-obsidian-900/40 border-slate-800/40 text-slate-500 line-through'
                      }`}
                    >
                      <span className="truncate pr-2">{it.raw_text}</span>
                      <span className={`text-[10px] shrink-0 ${it.status === 'available' ? 'text-emerald-400' : 'text-slate-600'}`}>
                        {it.status === 'available' ? '待用' : '已消'}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            ) : (
              <div className="space-y-3">
                <div className="text-xs text-slate-400">点击任意配置数据池，随时在手机上补充新的账号、兑换码或待处理任务（用完自动消失）</div>
                {pools.map((pl) => (
                  <div key={pl.id} onClick={() => openPool(pl.id)} className="af-card p-4 active:scale-[0.99] transition cursor-pointer space-y-2">
                    <div className="flex items-center justify-between">
                      <span className="text-sm font-bold text-white">{pl.name}</span>
                      <span className="text-[11px] px-2 py-0.5 rounded-full bg-cyan-500/15 text-cyan-300">
                        {pl.mode === 'consume_once' ? '用完即消' : pl.mode === 'cycle' ? '循环' : '随机'}
                      </span>
                    </div>
                    <div className="flex items-center justify-between text-xs font-mono">
                      <span className="text-emerald-400">剩余可用：{pl.available_count} 条</span>
                      <span className="text-slate-500">已用 {pl.consumed_count}</span>
                    </div>
                    <div className="w-full h-1.5 bg-obsidian-950 rounded-full overflow-hidden">
                      <div
                        className="h-full bg-gradient-to-r from-cyan-400 to-emerald-400"
                        style={{ width: `${pl.total_count ? (pl.available_count / pl.total_count) * 100 : 0}%` }}
                      />
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {/* TAB 3: REMOTE DIGITAL EMPLOYEES */}
        {tab === 'workers' && (
          <div className="space-y-3">
            {workflows.map((wf) => (
              <div key={wf.id} className="af-card p-4 flex items-center justify-between gap-3">
                <div className="min-w-0">
                  <div className="text-sm font-semibold text-white truncate">{wf.name}</div>
                  <div className="text-xs text-slate-400 mt-0.5 truncate">{wf.description || `${wf.steps.length} 步骤`}</div>
                </div>
                <button
                  onClick={async () => {
                    try {
                      await api.runWorkflow(wf.id)
                      showToast(`已远程唤醒 PC 执行「${wf.name}」`, true)
                      refreshAll()
                    } catch (e: any) {
                      showToast(e.message, false)
                    }
                  }}
                  className="af-btn-primary py-2 px-3.5 text-xs shrink-0"
                >
                  <Play className="w-3.5 h-3.5 fill-current" /> 启动
                </button>
              </div>
            ))}
          </div>
        )}

        {/* TAB 4: LIVE MONITOR */}
        {tab === 'monitor' && (
          <div className="space-y-3">
            <div className="grid grid-cols-2 gap-3">
              <div className="af-card p-3.5">
                <div className="text-[11px] text-slate-400">今日执行</div>
                <div className="text-xl font-bold font-mono text-white mt-0.5">{stats?.today_runs ?? 0} 次</div>
              </div>
              <div className="af-card p-3.5">
                <div className="text-[11px] text-slate-400">累计成功率</div>
                <div className="text-xl font-bold font-mono text-emerald-400 mt-0.5">{stats?.success_rate ?? 100}%</div>
              </div>
            </div>
            <div className="af-card p-3.5">
              <div className="text-xs font-semibold text-cyan-300 mb-2">实时运行日志流</div>
              <div className="space-y-1 font-mono text-[11px] max-h-96 overflow-y-auto">
                {logs.length === 0 ? (
                  <div className="text-slate-500 py-6 text-center">等待 PC 端任务输出实时日志...</div>
                ) : (
                  logs.map((l, i) => (
                    <div key={i} className="leading-relaxed break-all">
                      <span className="text-slate-600 mr-1.5">{l.timestamp}</span>
                      <span className={l.level === 'error' ? 'text-rose-400' : l.level === 'success' ? 'text-emerald-400' : l.level === 'warn' ? 'text-amber-300' : 'text-slate-200'}>
                        {l.message}
                      </span>
                    </div>
                  ))
                )}
              </div>
            </div>
          </div>
        )}
      </main>

      {/* Multi-PC Host Manager Sheet (for Native App & Multi-Device Users) */}
      {showHostDrawer && (
        <div className="fixed inset-0 z-50 bg-black/70 backdrop-blur-md flex items-end sm:items-center justify-center p-3" onClick={() => setShowHostDrawer(false)}>
          <div className="af-modal w-full max-w-md p-5 space-y-4 max-h-[85vh] overflow-y-auto" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between">
              <div className="text-sm font-semibold text-white flex items-center gap-2">
                <Server className="w-4 h-4 text-sky-400" /> 电脑主机管理与切换
              </div>
              <button onClick={() => setShowHostDrawer(false)} className="af-btn-ghost p-1">
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="space-y-2">
              {!isCapacitorNative() && (
                <button
                  onClick={() => {
                    setActiveHost(null)
                    setActiveHostId(null)
                    setShowHostDrawer(false)
                    window.location.reload()
                  }}
                  className={`w-full p-3 rounded-xl border text-left text-xs flex items-center justify-between ${
                    !activeHostId ? 'bg-sky-500/15 border-sky-400/45 text-white' : 'af-subcard text-slate-300'
                  }`}
                >
                  <span>当前扫码接入的主机（默认）</span>
                  {!activeHostId && <span className="text-sky-400 font-medium">使用中</span>}
                </button>
              )}

              {hosts.map((h) => (
                <div
                  key={h.id}
                  onClick={() => {
                    setActiveHost(h.id)
                    setActiveHostId(h.id)
                    setShowHostDrawer(false)
                    window.location.reload()
                  }}
                  className={`p-3 rounded-xl border flex items-center justify-between gap-2 cursor-pointer ${
                    activeHostId === h.id ? 'bg-sky-500/15 border-sky-400/45' : 'af-subcard'
                  }`}
                >
                  <div className="min-w-0">
                    <div className="text-xs font-semibold text-white truncate">{h.name}</div>
                    <div className="text-[10.5px] font-mono text-slate-400 truncate">{h.baseUrl}</div>
                  </div>
                  <button
                    onClick={(e) => {
                      e.stopPropagation()
                      const next = hosts.filter((x) => x.id !== h.id)
                      setHosts(next)
                      saveHostsList(next)
                      if (activeHostId === h.id) {
                        setActiveHost(null)
                        setActiveHostId(null)
                      }
                    }}
                    className="p-1.5 text-slate-500 hover:text-rose-400"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
              ))}
            </div>

            <div className="af-subcard p-3.5 space-y-2.5">
              <div className="text-xs font-medium text-sky-300">添加新电脑（1 步扫码或粘贴即连）</div>
              <button
                type="button"
                disabled={testingHost}
                onClick={() => {
                  setHostTestMsg(null)
                  setShowQrScanner(true)
                }}
                className="af-btn-primary w-full py-2.5 text-xs justify-center font-semibold"
              >
                <QrCode className="w-4 h-4" /> 扫一扫电脑二维码
              </button>
              <input
                className="af-input font-mono text-xs"
                placeholder="或粘贴电脑端配对链接（自动识别地址与口令）"
                value={hostUrl}
                onChange={(e) => {
                  setHostUrl(e.target.value)
                  setPairMode('url')
                }}
              />
              {hostTestMsg && (
                <div
                  className={`rounded-lg px-3 py-2 text-[11px] border ${
                    hostTestMsg.ok
                      ? 'bg-emerald-500/10 border-emerald-400/30 text-emerald-200'
                      : 'bg-rose-500/10 border-rose-400/30 text-rose-200'
                  }`}
                >
                  {hostTestMsg.text}
                </div>
              )}
              <button
                type="button"
                onClick={handleOneTapPasteConnect}
                disabled={testingHost}
                className="af-btn-secondary w-full py-2 text-xs justify-center"
              >
                <ClipboardPaste className="w-3.5 h-3.5 text-sky-400" />
                {testingHost ? '正在探测连通性...' : hostUrl.trim() ? '验证并添加电脑' : '一键粘贴剪贴板并添加'}
              </button>
            </div>

            <div className="pt-2 border-t border-white/[0.08] flex items-center justify-between text-xs">
              <span className="font-mono text-slate-400">
                伴侣版本 v{APP_VERSION}
                {mobileUpdate?.hasUpdate ? ` → 新版 v${mobileUpdate.latestVersion}` : ''}
              </span>
              <button
                disabled={checkingUpdate}
                onClick={() => runMobileUpdateCheck(true)}
                className="af-btn-secondary py-1 px-2.5 text-[11px]"
              >
                <Download className="w-3 h-3 text-sky-400" /> {checkingUpdate ? '检查中...' : '检查 App 更新'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* In-App QR Scanner Modal (works inside Host Drawer too!) */}
      {showQrScanner && (
        <QrScannerModal
          onClose={() => setShowQrScanner(false)}
          onDecoded={(decoded) => {
            setShowQrScanner(false)
            setHostUrl(decoded)
            connectWithRawString(decoded, true)
          }}
        />
      )}

      {/* Mobile App Auto-Update Modal */}
      {showUpdateModal && mobileUpdate && (
        <div
          className="fixed inset-0 z-50 bg-black/75 backdrop-blur-md flex items-center justify-center p-4"
          onClick={() => setShowUpdateModal(false)}
        >
          <div
            className="w-full max-w-sm rounded-2xl border border-white/[0.14] bg-[#0f1626]/95 backdrop-blur-2xl shadow-glass overflow-hidden"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="px-5 py-4 border-b border-white/[0.08] flex items-center justify-between">
              <div className="flex items-center gap-2.5">
                <div className="w-8 h-8 rounded-xl bg-sky-500/15 border border-sky-400/30 flex items-center justify-center">
                  <Download className="w-4 h-4 text-sky-400" />
                </div>
                <div>
                  <div className="text-sm font-semibold text-white">发现新版伴侣 App</div>
                  <div className="text-[11px] font-mono text-sky-300">
                    v{mobileUpdate.currentVersion} → v{mobileUpdate.latestVersion}
                    {mobileUpdate.apkSizeBytes > 0 ? ` · ${(mobileUpdate.apkSizeBytes / (1024 * 1024)).toFixed(1)}MB` : ''}
                  </div>
                </div>
              </div>
              <button onClick={() => setShowUpdateModal(false)} className="af-btn-ghost p-1">
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="p-5 space-y-3">
              <div className="rounded-xl bg-white/[0.03] border border-white/[0.08] p-3 max-h-44 overflow-y-auto">
                <pre className="text-xs text-slate-200 whitespace-pre-wrap font-sans leading-relaxed m-0">
                  {mobileUpdate.notes?.trim() || '包含连接稳定性提升、通知体验优化与问题修复。'}
                </pre>
              </div>
              <div className="text-[11px] text-slate-400">
                下载新安装包覆盖安装即可升级，已绑定的电脑主机与口令会自动保留。
              </div>
            </div>

            <div className="px-5 py-3.5 border-t border-white/[0.08] flex items-center justify-between gap-2">
              <button
                onClick={() => {
                  dismissVersion(mobileUpdate.latestVersion)
                  setShowUpdateModal(false)
                }}
                className="af-btn-ghost text-xs text-slate-400"
              >
                跳过此版本
              </button>
              <a
                href={mobileUpdate.apkUrl || mobileUpdate.releasePage}
                target="_blank"
                rel="noreferrer"
                className="af-btn-primary text-xs py-2 px-4"
              >
                <Download className="w-3.5 h-3.5" /> 立即下载更新 APK
              </a>
            </div>
          </div>
        </div>
      )}

      {/* Bottom Native App Navigation Bar — Frosted Glass */}
      <nav className="shrink-0 bg-[#0c111b]/85 backdrop-blur-2xl border-t border-white/[0.08] grid grid-cols-4 pb-[env(safe-area-inset-bottom)]">
        {[
          { id: 'approvals', label: '协助', icon: BellRing, badge: pendingApprovals.length },
          { id: 'pools', label: '数据池', icon: Database, badge: 0 },
          { id: 'workers', label: '员工', icon: Cpu, badge: activeRuns.length },
          { id: 'monitor', label: '监控', icon: Terminal, badge: 0 },
        ].map((item) => {
          const Icon = item.icon
          const active = tab === item.id
          return (
            <button
              key={item.id}
              onClick={() => setTab(item.id as any)}
              className={`py-2.5 flex flex-col items-center justify-center gap-1 relative transition ${active ? 'text-sky-400' : 'text-slate-500'}`}
            >
              <div className={`relative px-3.5 py-0.5 rounded-full transition ${active ? 'bg-sky-500/15' : ''}`}>
                <Icon className="w-5 h-5" />
                {item.badge > 0 && (
                  <span className="absolute -top-1 right-0.5 px-1 min-w-[16px] h-4 rounded-full bg-rose-500 text-white text-[10px] font-bold flex items-center justify-center tabular-nums">
                    {item.badge}
                  </span>
                )}
              </div>
              <span className="text-[10.5px] font-medium">{item.label}</span>
            </button>
          )
        })}
      </nav>
    </div>
  )
}
