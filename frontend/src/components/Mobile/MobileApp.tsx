import { switchLanguage } from '../../locale'
import { t as tr } from '../../locale'
import { WorkflowAssistant } from '../WorkflowEditor/WorkflowAssistant'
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
import { RunfoldIcon } from '../ui/BrandIcons'
import type { ApprovalItem, DashboardStats, DataPool, RunLogEntry, Workflow } from '../../types'

export const MobileApp: React.FC = () => {
  const [tab, setTab] = useState<'approvals' | 'pools' | 'workers' | 'monitor'>('approvals')
  const [pinLocked, setPinLocked] = useState(false)
  const [pinInput, setPinInput] = useState('')
  const [pinError, setPinError] = useState<string | null>(null)
  const [pinSubmitting, setPinSubmitting] = useState(false)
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

  // Register PWA Service Worker + silent APK update check
  useEffect(() => {
    registerCompanionSW()
    const updT = setTimeout(() => {
      runMobileUpdateCheck(false)
    }, 2000)
    return () => clearTimeout(updT)
  }, [runMobileUpdateCheck])

  const refreshAll = useCallback(async (): Promise<boolean> => {
    if (needsInitialHost) return false
    try {
      const [aprs, pls, wfs, st] = await Promise.all([
        api.listApprovals(),
        api.listPools(),
        api.listWorkflows(),
        api.getStats(),
      ])
      setPinLocked(false)
      setPinError(null)
      setApprovals(aprs)
      setPools(pls)
      setWorkflows(wfs)
      setStats(st)
      if (activePool) {
        const fresh = await api.getPool(activePool.id).catch(() => null)
        if (fresh) setActivePool(fresh)
      }
      return true
    } catch (e: any) {
      if (e?.pinRequired || e?.status === 401) {
        setPinLocked(true)
      }
      return false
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
            `Runfold 远程协助：${evt.data.title}`,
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
      if (ws) {
        ws.onopen = ws.onclose = ws.onerror = ws.onmessage = null
        ws.close()
      }
    }
  }, [refreshAll, showToast, needsInitialHost])

  const handleVerifyPin = async () => {
    const clean = pinInput.trim()
    if (!clean) {
      setPinError(tr('请输入电脑端显示的访问口令，或直接选择下方重新连接 / 切换主机','Enter the PIN shown on the PC or switch computers.'))
      return
    }
    setPinSubmitting(true)
    setPinError(null)
    try {
      setStoredPin(clean)
      setHosts(listSavedHosts())
      const ok = await refreshAll()
      if (!ok) {
        setPinError(tr('口令验证未通过，请核对电脑端最新口令，或直接扫码重新连接。','Could not verify the PIN. Check the code or scan again.'))
      } else {
        setPinInput('')
        showToast(tr('口令验证通过，已恢复连接','Connected'), true)
      }
    } finally {
      setPinSubmitting(false)
    }
  }

  const switchToHost = (id: string | null) => {
    setActiveHost(id)
    setActiveHostId(id)
    setPinLocked(false)
    setPinInput('')
    setPinError(null)
    setShowHostDrawer(false)
    window.location.reload()
  }

  const removeHostById = (id: string) => {
    const next = hosts.filter((x) => x.id !== id)
    setHosts(next)
    saveHostsList(next)
    if (activeHostId === id) {
      const fallback = next[0]?.id || null
      setActiveHost(fallback)
      setActiveHostId(fallback)
      setPinLocked(false)
      setPinInput('')
      setPinError(null)
      setShowHostDrawer(false)
      if (fallback) {
        window.location.reload()
      }
    }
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
        setHostTestMsg({ ok: true, text: `连接成功！已识别 ${h.engine || 'Runfold'} v${h.version || ''}` })
      } catch {
        setHostTestMsg({
          ok: false,
          text: '暂未连上电脑：请确认电脑端 Runfold 已启动，且手机与电脑在同一 Wi-Fi（或已开启电脑端 4G/5G 穿透）',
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
    setPinLocked(false)
    setPinInput('')
    setPinError(null)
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
      <div className="pair-screen h-[100dvh] overflow-y-auto w-screen bg-[#f4f6fb] text-[#18181b] flex flex-col p-5">
        <div className="w-full max-w-md m-auto rounded-[28px] bg-white shadow-[0_16px_48px_-12px_rgba(15,23,42,0.1)] p-7 space-y-6">
          <div className="flex items-center gap-3.5">
            <RunfoldIcon className="w-12 h-12 shrink-0 drop-shadow-sm" />
            <div>
              <h1 className="text-[17px] font-semibold text-[#18181b] tracking-tight">{tr('Runfold · 连接电脑', 'Connect a PC')}</h1>
              <p className="text-xs text-[#71717a] mt-0.5">{tr('在电脑工作台打开「手机伴侣」', 'Open the phone menu in Runfold.')}</p>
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
            className="w-full py-3.5 px-4 rounded-2xl bg-[#365ce5] hover:bg-[#2542be] text-white af-on-color text-sm font-semibold shadow-[0_8px_24px_-6px_rgba(54,92,229,0.45)] flex items-center justify-center gap-2 transition active:scale-[0.985]"
          >
            <QrCode className="w-5 h-5" /> {tr('扫码连接电脑', 'Scan QR code')}
          </button>

          <div className="flex items-center gap-3 text-[11px] text-[#a1a1aa]">
            <span className="h-px flex-1 bg-[#f1f3f5]" />
            <span>{tr('或粘贴一串配对链接', 'or use a pairing link')}</span>
            <span className="h-px flex-1 bg-[#f1f3f5]" />
          </div>

          {/* Single-Line Smart Input + 1-Tap Paste & Connect */}
          <div className="space-y-2.5">
            <input
              className="af-input font-mono text-xs py-2.5"
              placeholder={tr('粘贴电脑端配对链接', 'Paste your pairing link')}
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
                  <Wifi className="w-4 h-4 animate-pulse text-sky-400" /> {tr('正在连接电脑...', 'Connecting…')}
                </>
              ) : hostUrl.trim() ? (
                <>
                  <Wifi className="w-4 h-4 text-sky-400" /> {tr('立即验证并连接', 'Connect')}
                </>
              ) : (
                <>
                  <ClipboardPaste className="w-4 h-4 text-sky-400" /> {tr('粘贴并连接', 'Paste and connect')}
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
                  className="text-[11px] underline text-[#52525b] hover:text-[#18181b]"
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
              className="w-full flex items-center justify-center gap-1 text-[11px] text-[#71717a] hover:text-[#18181b] transition py-1"
            >
              <span>{tr('高级：手动填写云中继或备注名', 'More connection options')}</span>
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
            <button onClick={switchLanguage}>v{APP_VERSION} · {tr('English','中文')}</button>
            <button
              onClick={() => runMobileUpdateCheck(true)}
              disabled={checkingUpdate}
              className="text-sky-400 hover:underline shrink-0"
            >
              {checkingUpdate ? tr('检查中...','Checking…') : tr('检查更新', 'Check for updates')}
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
          <div className="fixed inset-0 z-50 bg-slate-900/40 backdrop-blur-sm flex items-center justify-center p-4" onClick={() => setShowUpdateModal(false)}>
            <div className="w-full max-w-sm rounded-3xl border border-slate-200 bg-white shadow-2xl p-5 space-y-3" onClick={(e) => e.stopPropagation()}>
              <div className="text-sm font-semibold text-[#202124]">发现新版伴侣 App v{mobileUpdate.latestVersion}</div>
              <pre className="text-xs text-[#3c4043] whitespace-pre-wrap font-sans leading-relaxed max-h-40 overflow-y-auto m-0">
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
    <div className="companion h-[100dvh] w-screen bg-[#f4f6fb] text-[#18181b] flex flex-col overflow-hidden">
      {/* Mobile Top App Bar — Airy iOS / Google Luxury Glass */}
      <header className="shrink-0 px-4 pt-3.5 pb-3 bg-white/85 backdrop-blur-xl shadow-[0_1px_0_rgba(15,23,42,0.04)] flex items-center justify-between gap-2">
        <button onClick={() => setShowHostDrawer(true)} className="flex items-center gap-3 text-left min-w-0">
          <RunfoldIcon className="w-9 h-9 shrink-0 drop-shadow-sm" />
          <div className="min-w-0">
            <div className="text-[14px] font-semibold text-[#18181b] leading-none truncate">
              {currentHostObj ? currentHostObj.name : isCapacitorNative() ? tr('点击绑定 PC 主机', 'Connect a PC') : 'Runfold'}
            </div>
            <div className="text-[11px] font-mono mt-1.5 flex items-center gap-1.5 text-[#71717a]">
              <span
                className={`w-1.5 h-1.5 rounded-full ${
                  pinLocked ? 'bg-[#d97706]' : wsOnline ? 'bg-[#16a34a]' : 'bg-[#dc2626]'
                }`}
              />
              {pinLocked ? tr('待验证 PIN · 切换主机', 'PIN required') : wsOnline ? tr('已连 PC · 切换主机', 'PC connected') : tr('重连中 · 切换主机', 'Reconnecting…')}
            </div>
          </div>
        </button>
        <div className="flex items-center gap-1.5 shrink-0">
          <button
            onClick={enableStrongAlerts}
            className={`w-9 h-9 rounded-xl flex items-center justify-center transition ${alertsEnabled ? 'text-[#16a34a] bg-[#f0fdf4]' : 'text-[#b45309] bg-[#fffbeb]'}`}
            title="开启强提醒声音与系统通知"
          >
            <Volume2 className="w-4 h-4" />
          </button>
          <button onClick={() => setShowHostDrawer(true)} className="w-9 h-9 rounded-xl bg-[#f4f5f7] hover:bg-[#e5e7eb] flex items-center justify-center transition" title="管理与切换多台电脑主机">
            <Server className="w-4 h-4 text-[#365ce5]" />
          </button>
          {activeRuns.length > 0 && (
            <button
              onClick={async () => {
                await api.stopAllRuns()
                showToast('已远程急停全部 PC 端任务', false)
                refreshAll()
              }}
              className="h-9 px-3 rounded-xl bg-[#fef2f2] text-[#dc2626] text-xs font-medium inline-flex items-center gap-1"
            >
              <OctagonX className="w-3.5 h-3.5" /> {tr('急停', 'Stop')}
            </button>
          )}
          <button onClick={switchLanguage} className="text-xs px-1 font-semibold">{tr('EN','中文')}</button>
          <button aria-label={tr('刷新','Refresh')} onClick={refreshAll} className="w-9 h-9 rounded-xl bg-[#f4f5f7] hover:bg-[#e5e7eb] flex items-center justify-center transition">
            <RefreshCw className="w-4 h-4 text-[#52525b]" />
          </button>
        </div>
      </header>

      {/* Toast */}
      {toast && (
        <div className={`mx-4 mt-2.5 px-4 py-2.5 rounded-2xl text-xs font-medium shadow-sm ${toast.ok ? 'bg-[#e6f4ea] text-[#137333]' : 'bg-[#fce8e6] text-[#c5221f]'}`}>
          {toast.msg}
        </div>
      )}

      {/* Main Scrollable Content */}
      <main key={tab} className="flex-1 overflow-y-auto px-4 pt-4 pb-6 space-y-4">
        {/* Per-Device Non-Blocking PIN Gate (only gates the currently selected PC, never locks out the whole app) */}
        {pinLocked ? (
          <div className="max-w-md mx-auto space-y-3.5 pt-2">
            <div className="rounded-[24px] bg-white border border-[#e4e4e7] shadow-[0_12px_36px_-12px_rgba(15,23,42,0.08)] p-5 space-y-4">
              <div className="flex items-start justify-between gap-3">
                <div className="flex items-center gap-3 min-w-0">
                  <div className="w-11 h-11 rounded-2xl bg-[#fffbeb] border border-[#fde68a] flex items-center justify-center shrink-0">
                    <Lock className="w-5 h-5 text-[#d97706]" />
                  </div>
                  <div className="min-w-0">
                    <div className="text-[15px] font-semibold text-[#18181b] truncate">
                      {currentHostObj ? currentHostObj.name : tr('当前电脑主机','Current PC')}
                    </div>
                    <div className="text-[11px] font-mono text-[#71717a] truncate mt-0.5">
                      {currentHostObj?.baseUrl || tr('当前连接会话','Current session')}
                    </div>
                  </div>
                </div>
                <span className="shrink-0 px-2 py-0.5 rounded-full text-[10.5px] font-medium bg-[#fffbeb] text-[#b45309] border border-[#fde68a]">
                  {tr('仅此主机待验证','PIN required')}
                </span>
              </div>

              <p className="text-xs text-[#52525b] leading-relaxed">
                {tr('请输入此电脑的新口令，或重新扫码配对。你也可以切换到另一台电脑。','Enter the current PIN for this PC, scan a pairing code again, or switch to another computer.')}
              </p>

              <div className="space-y-2.5">
                <input
                  type="password"
                  inputMode="numeric"
                  className="af-input text-center text-base tracking-[0.25em] font-mono py-2.5"
                  placeholder={tr('输入 6 位访问口令', 'Enter the 6-digit PIN')}
                  value={pinInput}
                  onChange={(e) => {
                    setPinInput(e.target.value)
                    if (pinError) setPinError(null)
                  }}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') handleVerifyPin()
                  }}
                />
                {pinError && (
                  <div className="rounded-xl bg-[#fef2f2] border border-[#fecaca] px-3 py-2 text-[11.5px] text-[#b91c1c]">
                    {pinError}
                  </div>
                )}
                <button
                  type="button"
                  disabled={pinSubmitting}
                  onClick={handleVerifyPin}
                  className="af-btn-primary w-full py-2.5 text-sm justify-center"
                >
                  {pinSubmitting ? tr('正在验证口令...','Checking PIN…') : tr('验证并解锁此主机','Unlock this PC')}
                </button>
              </div>

              <div className="pt-3 border-t border-[#f1f3f5] space-y-2">
                <div className="text-[11px] text-[#71717a]">{tr('不想输口令？可随时绕过此主机：','Other ways to connect')}</div>
                <div className="grid grid-cols-2 gap-2">
                  <button
                    type="button"
                    onClick={() => {
                      setHostTestMsg(null)
                      setShowQrScanner(true)
                    }}
                    className="af-btn-secondary py-2.5 text-xs justify-center"
                  >
                    <QrCode className="w-3.5 h-3.5 text-[#365ce5]" /> {tr('扫一扫重连','Scan again')}
                  </button>
                  <button
                    type="button"
                    onClick={() => setShowHostDrawer(true)}
                    className="af-btn-secondary py-2.5 text-xs justify-center"
                  >
                    <Server className="w-3.5 h-3.5 text-[#365ce5]" /> {tr('切换 / 添加主机','Switch or add a PC')}
                  </button>
                </div>
                {currentHostObj && (
                  <button
                    type="button"
                    onClick={() => removeHostById(currentHostObj.id)}
                    className="w-full py-2 rounded-xl text-[11.5px] text-[#dc2626] hover:bg-[#fef2f2] transition inline-flex items-center justify-center gap-1.5"
                  >
                    <Trash2 className="w-3.5 h-3.5" /> {tr('断开并移除','Disconnect and remove')} {currentHostObj.name}
                  </button>
                )}
              </div>
            </div>

            {hosts.filter((h) => h.id !== activeHostId).length > 0 && (
              <div className="rounded-[20px] bg-white border border-[#e4e4e7] p-4 space-y-2.5 shadow-sm">
                <div className="text-xs font-semibold text-[#18181b]">{tr('一键切换到其他已保存的电脑','Saved computers')}</div>
                <div className="space-y-2">
                  {hosts
                    .filter((h) => h.id !== activeHostId)
                    .map((h) => (
                      <button
                        key={h.id}
                        type="button"
                        onClick={() => switchToHost(h.id)}
                        className="w-full p-2.5 rounded-xl bg-[#fafafa] hover:bg-[#ebf1ff] border border-[#e4e4e7] hover:border-[#c2d3ff] flex items-center justify-between gap-2 text-left transition"
                      >
                        <div className="min-w-0">
                          <div className="text-xs font-semibold text-[#18181b] truncate">{h.name}</div>
                          <div className="text-[10.5px] font-mono text-[#71717a] truncate">{h.baseUrl}</div>
                        </div>
                        <span className="shrink-0 text-[11px] font-medium text-[#365ce5]">{tr('切换', 'Switch')}</span>
                      </button>
                    ))}
                </div>
              </div>
            )}
          </div>
        ) : (
        <>
        {tab === 'approvals' && (
          <section className="glass overview">
            <span>{tr('RUNFOLD  /  随行工作台', 'RUNFOLD  /  COMPANION')}</span>
            <h1>{!wsOnline ? tr('正在连接电脑', 'Connecting to PC') : pendingApprovals.length ? tr('有新的协助请求', 'Review needed') : activeRuns.length ? tr('流程运行中', 'Work in progress') : tr('工作台已就绪', 'Ready to work')}</h1>
            <div className="grid grid-cols-3">
              <button onClick={() => setTab('monitor')}>{tr('今日执行', 'Runs today')}<strong>{stats?.today_runs ?? '—'}</strong></button>
              <button onClick={() => setTab('workers')}>{tr('运行中', 'Active')}<strong>{stats ? activeRuns.length : '—'}</strong></button>
              <button onClick={() => setTab('pools')}>{tr('数据池', 'Data pools')}<strong>{stats ? pools.length : '—'}</strong></button>
            </div>
          </section>
        )}
        <h2 className="text-base font-semibold">{({approvals:tr('待我协助', 'Inbox'),workers:tr('流程工作站', 'Workflows'),pools:tr('数据池', 'Data pools'),monitor:tr('运行监控', 'Activity')})[tab]}</h2>
        {tab === 'approvals' && (
          <>
            {pendingApprovals.length === 0 ? (
              <div className="rounded-3xl bg-white p-10 text-center space-y-2.5 shadow-[0_2px_16px_rgba(15,23,42,0.045)]">
                <div className="w-12 h-12 rounded-2xl bg-[#f0fdf4] mx-auto flex items-center justify-center">
                  <CheckCircle2 className="w-6 h-6 text-[#16a34a]" />
                </div>
                <div className="text-[15px] font-semibold text-[#18181b]">{wsOnline ? tr('暂无待办', 'All caught up') : tr('等待同步', 'Waiting for sync')}</div>
                <p className="text-xs text-[#71717a] leading-relaxed text-balance">{tr('需要核对画面或填写内容时，电脑会发来截图。', 'When a workflow needs your input, you’ll see it here.')}</p>
                <button className="rounded-full bg-blue-50 text-blue-700 text-sm font-semibold px-5 py-3" onClick={() => wsOnline ? setTab('workers') : setShowHostDrawer(true)}>
                  {wsOnline ? tr('查看流程', 'View workflows') : tr('管理连接', 'Manage connection')}
                </button>
              </div>
            ) : (
              pendingApprovals.map((apr) => {
                const pt = clickPts[apr.id]
                return (
                  <div key={apr.id} className="rounded-2xl bg-white border border-[#ddd6fe] shadow-sm p-4 space-y-3">
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-1.5">
                        <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-[#dc2626] text-white af-on-color animate-pulse">{tr('待反馈', 'Pending')}</span>
                        <span className="px-2 py-0.5 rounded-full text-[10px] bg-[#f5f3ff] text-[#6d28d9] border border-[#ddd6fe]">
                          {apr.approval_type === 'text_input'
                            ? tr('回复后自动反写目标框', 'Text request')
                            : apr.approval_type === 'click_point'
                            ? tr('点击截图位置回传', 'Pick a point')
                            : tr('人工确认', 'Approval')}
                        </span>
                      </div>
                      <span className="text-[11px] font-mono text-[#71717a]">{apr.created_at.slice(11)}</span>
                    </div>
                    <div>
                      <div className="text-base font-bold text-[#18181b]">{apr.title}</div>
                      <div className="text-xs text-[#2542be] mt-0.5">{tr('流程：', 'Workflow · ')}{apr.workflow_name}</div>
                      {apr.prompt && <div className="text-xs text-[#52525b] mt-1">{apr.prompt}</div>}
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
                        placeholder={tr('输入反馈内容 / 验证码 / 核对结果...','Enter a response or code')}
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
                          <XCircle className="w-4 h-4" /> {tr('拒绝', 'Reject')}
                        </button>
                        <button onClick={() => submitApproval(apr, true)} className="af-btn-primary col-span-2 py-3 text-sm font-semibold">
                          <Send className="w-4 h-4" /> {apr.approval_type === 'click_point' ? tr('提交标定点击位置', 'Send location') : tr('提交并让 PC 继续', 'Approve and resume')}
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
                  <div key={a.id} className="p-3 rounded-xl bg-white border border-[#e4e4e7] flex items-center justify-between text-xs">
                    <div className="min-w-0">
                      <div className="text-[#18181b] font-medium truncate">{a.title}</div>
                      <div className="text-[11px] font-mono text-[#15803d] truncate mt-0.5">{a.response_text || a.status}</div>
                    </div>
                    <span className="text-[10px] text-[#71717a] shrink-0">{a.resolved_at?.slice(11)}</span>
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
                  <button onClick={() => setActivePool(null)} className="text-xs text-cyan-400 font-medium">{tr('← 返回全部数据池', '← All pools')}</button>
                  <button
                    onClick={async () => {
                      const reset = await api.resetPool(activePool.id)
                      setActivePool(reset)
                      await refreshAll()
                      showToast('已复原全部条目为可用', true)
                    }}
                    className="af-btn-secondary text-xs py-1 px-2.5"
                  >
                    <RotateCcw className="w-3.5 h-3.5" /> {tr('复原已用', 'Reset used items')}
                  </button>
                </div>

                <div className="rounded-2xl bg-white shadow-[0_2px_16px_rgba(15,23,42,0.045)]">
                  <div className="flex items-center justify-between">
                    <h2 className="text-base font-bold text-[#18181b]">{activePool.name}</h2>
                    <span className="text-xs font-mono text-[#15803d]">可用 {activePool.available_count} / {activePool.total_count}</span>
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
                        it.status === 'available' ? 'bg-white border-[#e4e4e7] text-[#18181b]' : 'bg-[#f4f4f5] border-[#e4e4e7] text-[#a1a1aa] line-through'
                      }`}
                    >
                      <span className="truncate pr-2">{it.raw_text}</span>
                      <span className={`text-[10px] shrink-0 ${it.status === 'available' ? 'text-[#15803d]' : 'text-[#a1a1aa]'}`}>
                        {it.status === 'available' ? '待用' : '已消'}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            ) : (
              <div className="space-y-3">
                <div className="text-xs text-[#71717a]">{tr('点击任意数据池，随时在手机上补充新的账号、兑换码或待处理任务', 'Select a pool to add more items.')}</div>
                {pools.map((pl) => (
                  <div key={pl.id} onClick={() => openPool(pl.id)} className="rounded-2xl bg-white shadow-[0_2px_16px_rgba(15,23,42,0.045)] p-4 active:scale-[0.99] transition cursor-pointer space-y-2">
                    <div className="flex items-center justify-between">
                      <span className="text-sm font-bold text-[#18181b]">{pl.name}</span>
                      <span className="text-[11px] px-2 py-0.5 rounded-full bg-[#ebf1ff] text-[#2542be] border border-[#c2d3ff]">
                        {pl.mode === 'consume_once' ? '用完即消' : pl.mode === 'cycle' ? '循环' : '随机'}
                      </span>
                    </div>
                    <div className="flex items-center justify-between text-xs font-mono">
                      <span className="text-[#15803d]">剩余可用：{pl.available_count} 条</span>
                      <span className="text-[#71717a]">已用 {pl.consumed_count}</span>
                    </div>
                    <div className="w-full h-1.5 bg-[#f4f4f5] rounded-full overflow-hidden">
                      <div
                        className="h-full bg-[#365ce5] rounded-full"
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
            <WorkflowAssistant mobile key={activeHostId} target={getActiveHost()?.name || tr('当前电脑', 'Current PC')}
              onApply={async (plan) => {
                const created = await api.createWorkflow({ name: plan.name, steps: plan.steps })
                setWorkflows(prev => [created, ...prev.filter(w => w.id !== created.id)])
                showToast('流程已保存，确认后可点启动', true)
              }} />
            {workflows.map((wf) => (
              <div key={wf.id} className="rounded-2xl bg-white shadow-[0_2px_16px_rgba(15,23,42,0.045)] p-4 flex items-center justify-between gap-3">
                <div className="min-w-0">
                  <div className="text-sm font-semibold text-[#18181b] truncate">{wf.name}</div>
                  <div className="text-xs text-[#71717a] mt-0.5 truncate">{wf.description || `${wf.steps.length} 步骤`}</div>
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
                  <Play className="w-3.5 h-3.5 fill-current" /> {tr('启动', 'Run')}
                </button>
              </div>
            ))}
          </div>
        )}

        {/* TAB 4: LIVE MONITOR */}
        {tab === 'monitor' && (
          <div className="space-y-3">
            <div className="grid grid-cols-2 gap-3">
              <div className="rounded-3xl bg-white p-4 shadow-[0_2px_16px_rgba(15,23,42,0.045)]">
                <div className="text-[11px] text-[#71717a]">{tr('今日执行', 'Runs today')}</div>
                <div className="text-xl font-bold font-mono text-[#18181b] mt-0.5">{stats?.today_runs ?? 0}</div>
              </div>
              <div className="rounded-3xl bg-white p-4 shadow-[0_2px_16px_rgba(15,23,42,0.045)]">
                <div className="text-[11px] text-[#71717a]">{tr('累计成功率', 'Success rate')}</div>
                <div className="text-xl font-bold font-mono text-[#15803d] mt-0.5">{stats ? stats.success_rate + "%" : "—"}</div>
              </div>
            </div>
            <div className="rounded-3xl bg-white p-4 shadow-[0_2px_16px_rgba(15,23,42,0.045)]">
              <div className="text-xs font-semibold text-[#2542be] mb-2">{tr('实时运行日志流', 'Live log')}</div>
              <div className="space-y-1 font-mono text-[11px] max-h-96 overflow-y-auto">
                {logs.length === 0 ? (
                  <div className="text-[#a1a1aa] py-6 text-center">{tr('等待 PC 端任务输出实时日志...', 'Waiting for activity…')}</div>
                ) : (
                  logs.map((l, i) => (
                    <div key={i} className="leading-relaxed break-all">
                      <span className="text-[#a1a1aa] mr-1.5">{l.timestamp}</span>
                      <span className={l.level === 'error' ? 'text-[#dc2626]' : l.level === 'success' ? 'text-[#15803d]' : l.level === 'warn' ? 'text-[#b45309]' : 'text-[#18181b]'}>
                        {l.message}
                      </span>
                    </div>
                  ))
                )}
              </div>
            </div>
          </div>
        )}
        </>
        )}
      </main>

      {/* Multi-PC Host Manager Sheet (for Native App & Multi-Device Users) */}
      {showHostDrawer && (
        <div className="fixed inset-0 z-50 bg-slate-900/40 backdrop-blur-sm flex items-end sm:items-center justify-center p-3" onClick={() => setShowHostDrawer(false)}>
          <div className="af-modal w-full max-w-md p-5 space-y-4 max-h-[85vh] overflow-y-auto" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between">
              <div className="text-sm font-semibold text-[#18181b] flex items-center gap-2">
                <Server className="w-4 h-4 text-[#365ce5]" /> {tr('电脑主机管理与切换','Manage computers')}
              </div>
              <button onClick={() => setShowHostDrawer(false)} className="af-btn-ghost p-1">
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="space-y-2">
              {!isCapacitorNative() && (
                <button
                  onClick={() => switchToHost(null)}
                  className={`w-full p-3 rounded-xl border text-left text-xs flex items-center justify-between ${
                    !activeHostId ? 'bg-[#ebf1ff] border-[#c2d3ff] text-[#2542be] font-medium' : 'bg-[#fafafa] border-[#e4e4e7] text-[#3f3f46]'
                  }`}
                >
                  <span>{tr('当前扫码接入的主机（默认）','Current browser connection')}</span>
                  {!activeHostId && <span className="text-[#2542be] font-semibold">{tr('使用中','Active')}</span>}
                </button>
              )}

              {hosts.map((h) => (
                <div
                  key={h.id}
                  onClick={() => switchToHost(h.id)}
                  className={`p-3 rounded-xl border flex items-center justify-between gap-2 cursor-pointer ${
                    activeHostId === h.id ? 'bg-[#ebf1ff] border-[#c2d3ff]' : 'bg-[#fafafa] border-[#e4e4e7]'
                  }`}
                >
                  <div className="min-w-0">
                    <div className="text-xs font-semibold text-[#18181b] truncate flex items-center gap-1.5">
                      <span className="truncate">{h.name}</span>
                      {activeHostId === h.id && pinLocked && (
                        <span className="shrink-0 px-1.5 py-0.5 rounded bg-[#fffbeb] text-[#b45309] border border-[#fde68a] text-[9.5px] font-medium">
                          {tr('待验证 PIN','PIN required')}
                        </span>
                      )}
                    </div>
                    <div className="text-[10.5px] font-mono text-[#71717a] truncate">{h.baseUrl}</div>
                  </div>
                  <button
                    onClick={(e) => {
                      e.stopPropagation()
                      removeHostById(h.id)
                    }}
                    className="p-1.5 text-[#71717a] hover:text-[#dc2626]"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
              ))}
            </div>

            <div className="af-subcard p-3.5 space-y-2.5">
              <div className="text-xs font-medium text-[#2542be]">{tr('添加新电脑（1 步扫码或粘贴即连）', 'Add a computer')}</div>
              <button
                type="button"
                disabled={testingHost}
                onClick={() => {
                  setHostTestMsg(null)
                  setShowQrScanner(true)
                }}
                className="af-btn-primary w-full py-2.5 text-xs justify-center font-semibold"
              >
                <QrCode className="w-4 h-4" /> {tr('扫一扫电脑二维码','Scan pairing code')}
              </button>
              <input
                className="af-input font-mono text-xs"
                placeholder={tr('粘贴配对链接', 'Paste pairing link')}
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
                      ? 'bg-[#f0fdf4] border-[#bbf7d0] text-[#15803d]'
                      : 'bg-[#fef2f2] border-[#fecaca] text-[#b91c1c]'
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
                {testingHost ? tr('正在探测连通性...','Connecting…') : hostUrl.trim() ? tr('验证并添加电脑', 'Verify and add') : tr('粘贴并添加', 'Paste and add')}
              </button>
            </div>

            <div className="pt-2 border-t border-[#e4e4e7] flex items-center justify-between text-xs">
              <span className="font-mono text-[#71717a]">
                {tr('伴侣版本','Companion')} v{APP_VERSION}
                {mobileUpdate?.hasUpdate ? ` → 新版 v${mobileUpdate.latestVersion}` : ''}
              </span>
              <button
                disabled={checkingUpdate}
                onClick={() => runMobileUpdateCheck(true)}
                className="af-btn-secondary py-1 px-2.5 text-[11px]"
              >
                <Download className="w-3 h-3 text-[#365ce5]" /> {checkingUpdate ? tr('检查中...','Checking…') : '检查 App 更新'}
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
          className="fixed inset-0 z-50 bg-slate-900/40 backdrop-blur-sm flex items-center justify-center p-4"
          onClick={() => setShowUpdateModal(false)}
        >
          <div
            className="af-modal w-full max-w-sm overflow-hidden"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="px-5 py-4 border-b border-[#e4e4e7] flex items-center justify-between">
              <div className="flex items-center gap-2.5">
                <div className="w-8 h-8 rounded-xl bg-[#ebf1ff] border border-[#c2d3ff] flex items-center justify-center">
                  <Download className="w-4 h-4 text-[#2542be]" />
                </div>
                <div>
                  <div className="text-sm font-semibold text-[#18181b]">发现新版伴侣 App</div>
                  <div className="text-[11px] font-mono text-[#2542be]">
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
              <div className="rounded-xl bg-[#fafafa] border border-[#e4e4e7] p-3 max-h-44 overflow-y-auto">
                <pre className="text-xs text-[#27272a] whitespace-pre-wrap font-sans leading-relaxed m-0">
                  {mobileUpdate.notes?.trim() || '包含连接稳定性提升、通知体验优化与问题修复。'}
                </pre>
              </div>
              <div className="text-[11px] text-[#71717a]">
                下载新安装包覆盖安装即可升级，已绑定的电脑主机与口令会自动保留。
              </div>
            </div>

            <div className="px-5 py-3.5 border-t border-[#e4e4e7] bg-[#fafafa] flex items-center justify-between gap-2">
              <button
                onClick={() => {
                  dismissVersion(mobileUpdate.latestVersion)
                  setShowUpdateModal(false)
                }}
                className="af-btn-ghost text-xs text-[#71717a]"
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

      {/* Bottom Native App Navigation Bar — Airy iOS Frosted Glass */}
      <nav className="shrink-0 bg-white/90 backdrop-blur-2xl shadow-[0_-4px_24px_rgba(15,23,42,0.06)] grid grid-cols-4 px-2 pt-1.5 pb-[max(0.5rem,env(safe-area-inset-bottom))]">
        {[
          { id: 'approvals', label: tr('协助', 'Inbox'), icon: BellRing, badge: pendingApprovals.length },
          { id: 'pools', label: tr('数据池', 'Data pools'), icon: Database, badge: 0 },
          { id: 'workers', label: tr('工作站', 'Workflows'), icon: Cpu, badge: activeRuns.length },
          { id: 'monitor', label: tr('监控', 'Activity'), icon: Terminal, badge: 0 },
        ].map((item) => {
          const Icon = item.icon
          const active = tab === item.id
          return (
            <button
              key={item.id}
              aria-current={active ? "page" : undefined}
              onClick={() => setTab(item.id as any)}
              className={`py-1.5 flex flex-col items-center justify-center gap-1 relative transition ${active ? 'text-[#365ce5]' : 'text-[#71717a]'}`}
            >
              <div className={`relative px-4 py-1 rounded-full transition ${active ? 'bg-[#ebf1ff]' : ''}`}>
                <Icon className="w-5 h-5" />
                {item.badge > 0 && (
                  <span className="absolute -top-1 right-0.5 px-1 min-w-[16px] h-4 rounded-full bg-[#dc2626] text-white af-on-color text-[10px] font-bold flex items-center justify-center tabular-nums">
                    {item.badge}
                  </span>
                )}
              </div>
              <span className="text-[11px] font-medium">{item.label}</span>
            </button>
          )
        })}
      </nav>
    </div>
  )
}
