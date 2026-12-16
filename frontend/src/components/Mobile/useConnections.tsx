import React, { useCallback, useEffect, useState } from 'react'
import { ChevronDown, ClipboardPaste, Download, QrCode, Server, Trash2, Wifi, X } from 'lucide-react'
import { switchLanguage, t as tr } from '../../locale'
import { takeInvitation, type SavedPCHost } from '../../api/client'
import { pairDevice, pollPair, requestPair, saveApprovedDevice } from '../../api/remote'
import { probeMobileHost } from '../../api/mobileProbe'
import { registerCompanionSW } from '../../utils/mobileNotify'
import { APP_VERSION } from '../../constants/release'
import {
  checkMobileAppUpdate,
  dismissVersion,
  getDismissedVersion,
  type MobileUpdateInfo,
} from '../../utils/appUpdater'
import { parsePairingString, readDesktopQr } from '../../utils/pairing'
import { QrScannerModal } from './QrScannerModal'
import { DeviceArt } from './DeviceArt'
import type { Toast } from './useDeviceActions'

const invitation=takeInvitation()
const launchPairing=invitation ? pairDevice(invitation,AbortSignal.timeout(16000))
  .then(()=>({ok:true,msg:'已绑定电脑，可直接使用远程桌面'}))
  .catch(e=>({ok:false,msg:e.message || '绑定失败，请重新扫码'})) : undefined
interface Props {
  hosts: SavedPCHost[]
  activeHostId?: string
  save: (hosts: SavedPCHost[]) => void
  select: (id: string) => void
  remove: (id: string) => void
  showToast: Toast
  onCode?: (code: string) => void
}

export function useConnections({hosts, activeHostId, save, select, remove, showToast, onCode}: Props) {
  const [showHostDrawer, setShowHostDrawer] = useState(false)
  const [hostName, setHostName] = useState('')
  const [hostUrl, setHostUrl] = useState('')
  const [hostPin, setHostPin] = useState('')
  const [pairMode, setPairMode] = useState<'url' | 'relay_code'>('url')
  const [relayDomain, setRelayDomain] = useState('')
  const [relayDevId, setRelayDevId] = useState('')
  const [testingHost, setTestingHost] = useState(false)
  const [pendingApproval, setPendingApproval] = useState<{ baseUrl: string; name: string; pendingId: string; verifyCode: string } | null>(null)
  const [verifyPinInput, setVerifyPinInput] = useState('')
  const probing=React.useRef<AbortController>()
  useEffect(()=>()=>probing.current?.abort(),[])

  const detectPhoneLabel = () => {
    const ua = navigator.userAgent || ''
    if (/iPhone/i.test(ua)) return 'iPhone'
    if (/iPad/i.test(ua)) return 'iPad'
    if (/Android/i.test(ua)) return 'Android 手机'
    return '移动设备'
  }
  function closeHostDrawer(){
    probing.current?.abort()
    setShowHostDrawer(false)
  }
  const [hostTestMsg, setHostTestMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const [mobileUpdate, setMobileUpdate] = useState<MobileUpdateInfo | null>(null)
  const [showUpdateModal, setShowUpdateModal] = useState(false)
  const [checkingUpdate, setCheckingUpdate] = useState(false)
  const [showQrScanner, setShowQrScanner] = useState(false)
  const [showAdvancedPair, setShowAdvancedPair] = useState(false)

  useEffect(()=>{
    let mounted=true
    launchPairing?.then(({msg,ok})=>{if(mounted)showToast(msg,ok)})
    return ()=>{mounted=false}
  },[showToast])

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

  const connectWithRawString = async (rawStr: string, verifyFirst = true, overrideName = '', overridePin = '') => {
    if(readDesktopQr(rawStr)){
      setHostTestMsg({ok:false,text:'这是旧版桌面授权码，请扫描电脑「连接手机」中的连接二维码。'})
      return
    }
    const parsed = parsePairingString(rawStr, overrideName)
    if (!parsed) {
      setHostTestMsg({ ok: false, text: '未能识别配对内容，请扫描电脑端二维码或粘贴完整配对链接。' })
      return
    }
    const finalPin = overridePin.trim() || parsed.pin
    setHostTestMsg(null)

    if (verifyFirst) {
      probing.current?.abort()
      const ctrl=new AbortController()
      probing.current=ctrl
      setTestingHost(true)
      try {
        // Fixed QR Code flow (no PIN and no RFD1 grant in URL): request approval from PC or verify via PIN
        if (!parsed.grant && !finalPin) {
          const reqRes = await requestPair(parsed.baseUrl, detectPhoneLabel(), '', ctrl.signal)
          if (ctrl.signal.aborted) return
          if (reqRes.status === 'approved' && reqRes.binding && reqRes.key) {
            await saveApprovedDevice(reqRes.binding, reqRes.key)
            const approvedPin = reqRes.pin || ''
            const item: SavedPCHost = {
              id: hosts.find(h => h.baseUrl === parsed.baseUrl)?.id ?? `pc_${Date.now().toString(36)}`,
              name: overrideName.trim() || parsed.name,
              baseUrl: parsed.baseUrl,
              pin: approvedPin,
            }
            const next = hosts.some(h => h.id === item.id) ? hosts.map(h => h.id === item.id ? item : h) : [...hosts, item]
            save(next)
            select(item.id)
            setShowHostDrawer(false)
            showToast(`已授权并连接至「${item.name}」`, true)
            return
          }
          if (reqRes.status === 'pending' && reqRes.pending_id && reqRes.verify_code) {
            setPendingApproval({
              baseUrl: parsed.baseUrl,
              name: overrideName.trim() || parsed.name,
              pendingId: reqRes.pending_id,
              verifyCode: reqRes.verify_code,
            })
            setHostTestMsg({ ok: true, text: `请在电脑上点击「同意连接」（核对码 ${reqRes.verify_code}），或在下方输入电脑 6 位口令。` })
            // Poll PC approval for up to 3 minutes
            const deadline = Date.now() + 180_000
            while (!ctrl.signal.aborted && Date.now() < deadline) {
              await new Promise(r => setTimeout(r, 900))
              if (ctrl.signal.aborted) return
              const st = await pollPair(parsed.baseUrl, reqRes.pending_id, ctrl.signal)
              if (st.status === 'approved' && st.binding && st.key) {
                await saveApprovedDevice(st.binding, st.key)
                const approvedPin = st.pin || ''
                const item: SavedPCHost = {
                  id: hosts.find(h => h.baseUrl === parsed.baseUrl)?.id ?? `pc_${Date.now().toString(36)}`,
                  name: overrideName.trim() || parsed.name,
                  baseUrl: parsed.baseUrl,
                  pin: approvedPin,
                }
                const next = hosts.some(h => h.id === item.id) ? hosts.map(h => h.id === item.id ? item : h) : [...hosts, item]
                save(next)
                select(item.id)
                setPendingApproval(null)
                setVerifyPinInput('')
                setShowHostDrawer(false)
                showToast(`电脑已同意！已永久授权「${item.name}」`, true)
                return
              }
              if (st.status === 'rejected' || st.status === 'expired') {
                setPendingApproval(null)
                throw new Error(st.status === 'rejected' ? '电脑端已拒绝本次连接' : '连接请求已超时，请重新扫码')
              }
            }
            setPendingApproval(null)
            return
          }
        }
        const h=await probeMobileHost(parsed.baseUrl,finalPin,ctrl.signal)
        if(ctrl.signal.aborted)return
        if(parsed.grant){
          setHostTestMsg({ok:true,text:'已连接，正在保存设备授权…'})
          const timeout=window.setTimeout(()=>ctrl.abort('timeout'),16000)
          try{
            await pairDevice(parsed.grant,ctrl.signal,{baseUrl:parsed.baseUrl,pin:finalPin})
          }finally{clearTimeout(timeout)}
          if(ctrl.signal.aborted)return
        }
        setHostTestMsg({ ok: true, text: `连接成功！已识别 ${h.engine} v${h.version || ''}` })
      } catch(e) {
        if(ctrl.signal.aborted&&ctrl.signal.reason!=='timeout')return
        setHostTestMsg({
          ok: false,
          text: e instanceof Error && e.name==='Error'?e.message:'暂未连上电脑，请检查网络。使用临时公网地址时，请重新扫描电脑上的最新二维码。',
        })
        return
      } finally {
        if(probing.current===ctrl){
          probing.current=undefined
          setTestingHost(false)
        }
      }
    }

    const item: SavedPCHost = {
      id: hosts.find(h=>h.baseUrl===parsed.baseUrl)?.id ?? `pc_${Date.now().toString(36)}`,
      name: overrideName.trim() || parsed.name,
      baseUrl: parsed.baseUrl,
      pin: finalPin,
    }
    const next = hosts.some(host => host.id === item.id)
      ? hosts.map(host => host.id === item.id ? item : host)
      : [...hosts, item]
    save(next)
    select(item.id)
    setHostName('')
    setHostUrl('')
    setHostPin('')
    setRelayDevId('')
    setShowHostDrawer(false)
    showToast(`已绑定并连接至「${item.name}」`, true)
  }

  const handleOneTapPasteConnect = async (fromScanner=false) => {
    setHostTestMsg(null)
    let raw = fromScanner?'':hostUrl.trim()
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
      setHostTestMsg({ ok: false, text: '剪贴板为空，请先在电脑端点击「复制连接链接」。' })
      return
    }
    await connectWithRawString(raw, true, fromScanner?'':hostName, fromScanner?'':hostPin)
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


  const welcome = !hosts.length ? (
      <div className="pair-screen h-[100dvh] overflow-y-auto w-screen bg-[#f4f6fb] text-[#18181b] flex flex-col p-5">
        <div className="pair-card w-full max-w-md m-auto p-7 space-y-6">
          <div className="pair-hero">
            <DeviceArt/>
            <h1>{tr('Runfold · 连接电脑', 'Connect a PC')}</h1>
            <p>{tr('在电脑工作台打开「连接手机」', 'Open the phone menu in Runfold.')}</p>
          </div>

          {/* Primary 1-Step Action: Scan PC QR Code */}
          <button
            type="button"
            disabled={testingHost}
            onClick={() => {
              setHostTestMsg(null)
              setShowQrScanner(true)
            }}
            className="w-full af-btn-primary"
          >
            <QrCode className="w-5 h-5" /> {tr('扫码连接电脑', 'Scan QR code')}
          </button>

          <div className="flex items-center gap-3 text-xs text-slate-500">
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
              onClick={()=>void handleOneTapPasteConnect()}
              className="af-btn-secondary w-full"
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
              {pendingApproval && (
                <div className="pt-2 border-t border-white/15 space-y-2">
                  <div className="text-base font-mono font-bold tracking-widest text-emerald-700">
                    核对码：{pendingApproval.verifyCode}
                  </div>
                  <div className="flex gap-2">
                    <input
                      className="af-input font-mono text-xs flex-1"
                      type="password"
                      placeholder="或输入电脑 6 位口令免确认"
                      value={verifyPinInput}
                      onChange={e => setVerifyPinInput(e.target.value)}
                    />
                    <button
                      type="button"
                      disabled={!verifyPinInput.trim()}
                      onClick={() => {
                        const target = pendingApproval
                        probing.current?.abort()
                        setPendingApproval(null)
                        void connectWithRawString(target.baseUrl, true, target.name, verifyPinInput.trim())
                      }}
                      className="px-3 py-1.5 rounded-lg bg-[#365ce5] text-white text-xs font-medium shrink-0"
                    >
                      口令直连
                    </button>
                  </div>
                </div>
              )}
              {!hostTestMsg.ok && hostUrl.trim() && !parsePairingString(hostUrl)?.grant && (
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
              <span>{tr('更多连接选项', 'More connection options')}</span>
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
      </div>
  ) : null

  const overlays = <>
      {showHostDrawer && (
        <div className="fixed inset-0 z-50 bg-slate-900/40 backdrop-blur-sm flex items-end sm:items-center justify-center p-3" onClick={closeHostDrawer}>
          <div role="dialog" aria-modal="true" className="af-modal w-full max-w-md p-5 space-y-4 max-h-[85vh] overflow-y-auto" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between">
              <div className="text-sm font-semibold text-[#18181b] flex items-center gap-2">
                <Server className="w-4 h-4 text-[#365ce5]" /> {tr('管理电脑','Manage computers')}
              </div>
              <button aria-label={tr('关闭电脑管理','Close computers')} onClick={closeHostDrawer} className="af-btn-ghost p-1">
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="af-subcard p-3.5 space-y-2.5">
              <div className="text-xs font-medium text-[#2542be]">{tr('添加电脑', 'Add a computer')}</div>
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
                disabled={testingHost}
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
                onClick={()=>void handleOneTapPasteConnect()}
                disabled={testingHost}
                className="af-btn-secondary w-full py-2 text-xs justify-center"
              >
                <ClipboardPaste className="w-3.5 h-3.5 text-sky-400" />
                {testingHost ? tr('正在探测连通性...','Connecting…') : hostUrl.trim() ? tr('验证并添加电脑', 'Verify and add') : tr('粘贴并添加', 'Paste and add')}
              </button>
            </div>

            <div className="mc-list">
              {hosts.map(h => <div className="flex items-center" key={h.id}>
                <button className="mc-row" onClick={() => {closeHostDrawer(); select(h.id)}}>
                  <span className="mc-copy">
                    <strong>{h.name}</strong>
                    <small>{h.baseUrl}</small>
                  </span>
                  {activeHostId === h.id && <span className="mc-label">{tr('使用中','Active')}</span>}
                </button>
                {h.id && <button className="mc-icon" aria-label={tr('移除 ','Remove ') + h.name}
                  onClick={() => {
                    if (!window.confirm(tr('从手机移除这台电脑？','Remove this PC from your phone?') + ' ' + h.name)) return
                    remove(h.id)
                    closeHostDrawer()
                  }}><Trash2 size={17}/></button>}
              </div>)}
            </div>
            <button onClick={switchLanguage} className="mc-link">{tr('切换到 English','切换到中文')}</button>
            <div className="pt-2 border-t border-[#e4e4e7] flex items-center justify-between text-xs">
              <span className="font-mono text-[#71717a]">
                {tr('移动工作台版本','Runfold')} v{APP_VERSION}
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
          onPaste={()=>{setShowQrScanner(false);setShowHostDrawer(!!hosts.length);void handleOneTapPasteConnect(true)}}
          onDecoded={(decoded) => {
            setShowQrScanner(false)
            const code = readDesktopQr(decoded)
            if(code && onCode){
              setShowHostDrawer(false)
              onCode(code)
              return
            }
            if(!code)setHostUrl(decoded)
            setShowHostDrawer(!!hosts.length)
            void connectWithRawString(decoded, true)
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
                  <div className="text-sm font-semibold text-[#18181b]">发现新版 Runfold</div>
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
  </>
  return {
    welcome, overlays,
    scan: () => { setHostTestMsg(null); setShowQrScanner(true) },
    manage: () => { setHostTestMsg(null); setShowHostDrawer(true) },
    pair: (raw: string) => { setHostUrl(raw); setShowHostDrawer(true); void connectWithRawString(raw) },
  }
}
