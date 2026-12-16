import * as Dialog from '@radix-ui/react-dialog'
import { useEffect, useRef, useState } from 'react'
import { QRCodeSVG } from 'qrcode.react'
import {
  BellRing, Check, ChevronDown, ClipboardCopy, ExternalLink, Globe2, KeyRound, Keyboard, Link2, LoaderCircle,
  Monitor, MousePointer2, QrCode, ScanLine, Settings2, ShieldCheck, Smartphone, Sparkles, Wifi, X,
} from 'lucide-react'
import { api } from '../api/client'
import { localShare, redeemLicense, type ShareStatus } from '../api/remote'
import { t } from '../locale'
import type { MobileInfo } from '../types'
import { buildUniversalPairingLink } from '../utils/pairing'
import './desktop-share.css'

type Props = {
  initial: MobileInfo
  close: () => void
  settings: () => void
  refresh: () => void
  test: () => Promise<void>
}

function Permission({ icon: Icon, title, hint, on, locked, change }: {
  icon: typeof Keyboard; title: string; hint: string; on: boolean; locked: boolean; change: (v: boolean) => void
}) {
  return (
    <button
      type="button"
      className="rp-permission"
      role="switch"
      aria-checked={on}
      disabled={locked}
      onClick={() => change(!on)}
      aria-label={title}
    >
      <Icon size={18} />
      <span><strong>{title}</strong><small>{hint}</small></span>
      <span className="rp-switch" aria-hidden="true" />
    </button>
  )
}

export function DesktopShare({ initial, close, settings, refresh, test }: Props) {
  const [info, setInfo] = useState(initial)
  const [share, setShare] = useState<ShareStatus>()
  const [direct, setDirect] = useState(true)
  const [keyboard, setKeyboard] = useState(true)
  const [clipboard, setClipboard] = useState(true)
  const [working, setWorking] = useState('')
  const [error, setError] = useState('')
  const [syncError, setSyncError] = useState('')
  const [copied, setCopied] = useState('')
  const [workspace, setWorkspace] = useState(false)
  const [manual, setManual] = useState(false)
  const [route, setRoute] = useState<'auto' | 'lan' | 'remote'>('auto')
  const [retry, setRetry] = useState(0)
  const [licenseOpen, setLicenseOpen] = useState(false)
  const [licenseKey, setLicenseKey] = useState('')
  const [licenseMsg, setLicenseMsg] = useState('')
  const copyTimer = useRef<number>()
  const autoInvited = useRef(false)
  useEffect(() => () => clearTimeout(copyTimer.current), [])

  useEffect(() => {
    if (working) return
    let closed = false
    let timer: number
    async function sync() {
      let delay = 3500
      try {
        const [state, network] = await Promise.all([localShare(), api.mobileInfo(AbortSignal.timeout(8000))])
        if (closed) return
        if (network.relay?.running && !network.relay.connected) delay = 1500
        else if (state.pairing || state.busy) delay = 2000
        setInfo(network)
        setShare(prev => ({ ...state, code: state.pairing ? prev?.code : undefined }))
        setSyncError('')
      } catch (e: any) {
        if (!closed) {
          setSyncError(e.status === 403
            ? t('请在这台电脑上通过 127.0.0.1 打开工作台，再管理授权。', 'Open Studio on this PC at 127.0.0.1 to manage access.')
            : t('暂时无法获取设备状态，请检查电脑服务。', 'Cannot reach the PC service.'))
        }
      }
      if (!closed) timer = window.setTimeout(sync, delay)
    }
    void sync()
    return () => { closed = true; clearTimeout(timer) }
  }, [working, retry])

  // Auto-generate a ready-to-scan QR code immediately on open so users never need an extra click.
  useEffect(() => {
    if (!share || autoInvited.current || working || syncError) return
    if (!share.code) {
      autoInvited.current = true
      void perform('invite')
    }
  }, [share, working, syncError])

  const paired = !!share?.paired
  const live = !!share?.busy
  const pending = !!share?.pairing
  const locked = pending || paired || live
  const activeCode = pending ? share?.code : undefined
  const relayConnected = !!info.relay?.connected
  const relayConnecting = !!info.relay?.running && !relayConnected
  const online = !!info.access_mode && info.access_mode !== 'lan'
  const localUrl = info.lan_url || (!online ? info.mobile_url : '')
  const useLan = !!localUrl && (route === 'lan' || (route === 'auto' && !online))
  const rightsSummary = [
    (locked ? share?.direct : direct) ? t('主动控制', 'Direct access') : t('仅流程协助', 'Assistance only'),
    (locked ? share?.keyboard : keyboard) && t('键盘', 'Keyboard'),
    (locked ? share?.clipboard : clipboard) && t('剪贴板与文件', 'Clipboard & files'),
  ].filter(Boolean).join(' · ')
  const endpoint = !share || (!useLan && !online) || (!activeCode && !paired && !workspace)
    ? ''
    : buildUniversalPairingLink(useLan ? localUrl : info.mobile_url, info.device_name, activeCode)
  const host = info.device_name || info.primary_ip || t('当前电脑', 'This PC')
  const deviceCount = share?.device_count || (paired ? 1 : 0)
  const activeSessions = share?.active_sessions || (live ? 1 : 0)
  const stateLabel = live
    ? t(`已连接 ${activeSessions} 台`, `${activeSessions} live`)
    : paired
      ? t(`已绑定 ${deviceCount} 台`, `${deviceCount} paired`)
      : pending
        ? t('待扫码', 'Ready')
        : share ? t('准备中', 'Preparing') : t('检查中', 'Checking')

  const diagnostic = !relayConnected && info.relay?.running ? info.relay.error : ''
  const relayLic = info.relay?.relay_license
  const relayQuota = info.relay?.relay_quota
  const tierLabel = relayLic?.active ? (relayLic.tier === 'ultra' ? 'Ultra 尊享版' : 'Pro 极速版') : t('免费版', 'Free')
  const usedMb = relayQuota ? Math.round(relayQuota.used_bytes / 1048576) : 0
  const limitMb = relayQuota && relayQuota.limit_bytes > 0 ? Math.round(relayQuota.limit_bytes / 1048576) : 0

  async function activateLicense() {
    const code = licenseKey.trim()
    if (!code) return
    setWorking('license')
    setError('')
    setLicenseMsg('')
    try {
      const res = await redeemLicense(code)
      setLicenseKey('')
      setLicenseOpen(false)
      setLicenseMsg(t(`已激活 ${res.license?.tier === 'ultra' ? 'Ultra 尊享版' : 'Pro 极速版'}（剩余 ${res.license?.days_left || 0} 天）`,
        `Activated ${res.license?.tier || 'pro'} (${res.license?.days_left || 0}d left)`))
      setInfo(await api.mobileInfo(AbortSignal.timeout(8000)))
    } catch (e: any) {
      setError(e.message || t('卡密激活失败', 'Activation failed'))
    } finally { setWorking('') }
  }

  async function perform(
    key: 'invite' | 'permissions' | 'disconnect' | 'revoke' | 'test',
    rights?: { keyboard: boolean; direct: boolean; shortcuts?: boolean; clipboard?: boolean },
  ) {
    setWorking(key)
    setError('')
    try {
      if (key === 'test') {
        await test()
      } else {
        const state = await localShare(
          key,
          rights?.keyboard ?? keyboard,
          rights?.direct ?? direct,
          share?.binding,
          rights?.shortcuts,
          paired ? rights?.clipboard ?? !!share?.clipboard : clipboard,
        )
        setShare(state)
        setWorkspace(false)
        if (key === 'invite' && !info.pin_enabled) setInfo(await api.mobileInfo(AbortSignal.timeout(8000)))
        refresh()
      }
    } catch (e: any) {
      setError(e.status === 403 ? t('授权请求被拒绝。请通过本机地址重新打开工作台。', 'Please reopen Studio locally.') : e.message)
    } finally { setWorking('') }
  }

  async function copy(key: string, value: string) {
    try {
      await navigator.clipboard.writeText(value)
      setCopied(key)
      clearTimeout(copyTimer.current)
      copyTimer.current = window.setTimeout(() => setCopied(''), 2000)
    } catch { setManual(true); setError(t('请手动选中并复制。', 'Select the text to copy.')) }
  }

  return (
    <Dialog.Root open onOpenChange={v => { if (!v) close() }}>
      <Dialog.Portal>
        <Dialog.Overlay className="rp-overlay" />
        <Dialog.Content className="rp-dialog" onOpenAutoFocus={e => { e.preventDefault(); e.currentTarget && (e.currentTarget as HTMLElement).focus() }}>
          <div className="rp-header">
            <span className="rp-mark"><Smartphone size={22} /></span>
            <div>
              <Dialog.Title>{t('连接手机', 'Connect mobile')}</Dialog.Title>
              <Dialog.Description><Monitor size={13} />{host}</Dialog.Description>
            </div>
            <Dialog.Close aria-label={t('关闭', 'Close')} className="rp-icon"><X size={19} /></Dialog.Close>
          </div>
          <div className="rp-scroll">
            <div className="rp-grid">
              <div className="rp-scan">
                <h3><ScanLine size={17} />{t('扫码直连电脑', 'Scan to connect')}</h3>
                <div className="rp-qr">
                  {endpoint ? (
                    <QRCodeSVG
                      size={182}
                      level="M"
                      fgColor="#122143"
                      title={t('电脑连接二维码', 'Connection QR')}
                      value={endpoint}
                    />
                  ) : (
                    <div className="rp-wait" role="status">
                      {relayConnecting || working === 'invite' ? <LoaderCircle className="rp-spin" /> : <QrCode />}
                      <strong>{relayConnecting ? t('正在连接云中继…', 'Connecting relay…') : t('正在生成二维码…', 'Preparing QR…')}</strong>
                      <small>{relayConnecting ? t('官方节点自动接入中，请稍候', 'Connecting to Runfold Cloud Relay') : t('马上就好', 'Just a moment')}</small>
                    </div>
                  )}
                </div>
                {endpoint && (
                  <button className="rp-link" onClick={() => copy('url', endpoint)}>
                    {copied === 'url' ? <Check size={15} /> : <Link2 size={15} />}
                    {copied === 'url' ? t('已复制', 'Copied') : t('复制连接链接', 'Copy link')}
                  </button>
                )}
                {!paired && !endpoint && (
                  <a className="rp-download" href="https://runfold.top/#download" target="_blank" rel="noreferrer">
                    <Smartphone size={13} />{t('下载 Runfold 安卓版', 'Get Runfold for Android')}<ExternalLink size={12} />
                  </a>
                )}
                <small>{t('用 Runfold 扫一扫即连 · 支持多台手机/平板同时连接与操控', 'Scan with Runfold · Supports multiple simultaneous devices')}</small>
              </div>
              <section className="rp-access">
                <div className="rp-line">
                  <h3>{t('远程桌面', 'Remote desktop')}</h3>
                  <span className="rp-status" data-active={live || paired} data-wait={pending}>{stateLabel}</span>
                </div>
                <p>
                  {paired
                    ? t(`已授权 ${deviceCount} 台设备。新手机/平板可直接扫左侧二维码加入，无需断开现有设备。`, `${deviceCount} device(s) paired. Scan the QR code anytime to add another device.`)
                    : t('打开手机 Runfold 扫左侧二维码，即可一步直连控制这台电脑，支持多设备同时操作。', 'Scan the QR code with Runfold on your phone or tablet for instant multi-device control.')}
                </p>
                <details className="rp-rights">
                  <summary>
                    <ShieldCheck size={17} />
                    <span><strong>{t('设备权限', 'Device permissions')}</strong><small>{rightsSummary}</small></span>
                    <ChevronDown size={16} />
                  </summary>
                  <Permission
                    icon={MousePointer2}
                    title={t('主动控制', 'Direct access')}
                    hint={(locked ? share?.direct : direct) ? t('可随时连接，也可响应流程协助', 'Connect anytime or assist a run') : t('仅在流程请求协助时接管', 'Only assist a paused run')}
                    on={locked ? !!share?.direct : direct}
                    change={v => paired ? perform('permissions', { direct: v, keyboard: !!share?.keyboard, shortcuts: !!share?.shortcuts }) : setDirect(v)}
                    locked={live || !!working}
                  />
                  <Permission
                    icon={Keyboard}
                    title={t('键盘输入', 'Keyboard')}
                    hint={t('文字和 Win、Ctrl、Shift、Alt 组合键', 'Text and Win, Ctrl, Shift, Alt shortcuts')}
                    on={locked ? !!share?.keyboard : keyboard}
                    change={v => paired ? perform('permissions', { keyboard: v, direct: !!share?.direct }) : setKeyboard(v)}
                    locked={live || !!working}
                  />
                  <Permission
                    icon={ClipboardCopy}
                    title={t('剪贴板与文件互传', 'Clipboard & file transfer')}
                    hint={t('远控期间自动双向同步文字，并支持图片和文件互传', 'Sync copied text and transfer images or files during remote control')}
                    on={locked ? !!share?.clipboard : clipboard}
                    change={v => paired ? perform('permissions', {
                      keyboard: !!share?.keyboard, direct: !!share?.direct, shortcuts: !!share?.shortcuts, clipboard: v,
                    }) : setClipboard(v)}
                    locked={live || !!working}
                  />
                </details>
                <div className="rp-controls">
                  {syncError ? (
                    <button className="rp-neutral" onClick={() => setRetry(v => v + 1)}>{t('重新检查', 'Retry')}</button>
                  ) : (
                    <div className="rp-row">
                      {!live && (
                        <button disabled={!share || !!working} className="rp-primary" onClick={() => perform('invite')}>
                          <QrCode size={16} />{t('刷新二维码', 'Refresh QR')}
                        </button>
                      )}
                      {live && (
                        <button disabled={!!working} className="rp-primary" onClick={() => perform('disconnect')}>
                          {t('断开全部连接', 'Disconnect all')}
                        </button>
                      )}
                      {paired && (
                        <button disabled={!!working} className="rp-neutral" onClick={() => perform('revoke')}>
                          {t('清空全部授权', 'Revoke all')}
                        </button>
                      )}
                    </div>
                  )}
                  {manual && info.pin_enabled && online && (
                    <button className="rp-link" disabled={!!working} onClick={() => setWorkspace(!workspace)}>
                      {workspace ? t('收起工作台二维码', 'Hide workspace QR') : t('仅连接工作台，不授权桌面', 'Connect workspace only')}
                    </button>
                  )}
                  <small className="rp-safety">
                    <ShieldCheck size={14} />
                    {share?.hotkey
                      ? t('急停并撤销', 'Stop and revoke') + ' · ' + share.hotkey.replace(/\+/g, ' + ').toUpperCase()
                      : t('端到端签名加密，可随时一键清空授权', 'End-to-end signed · Revoke all anytime')}
                  </small>
                </div>
              </section>
            </div>
            {(error || syncError) && <p className="rp-warning" role="alert">{error || syncError}</p>}

            {/* Cloud Relay & Pro Upgrade Card */}
            {info.relay?.connected && (
              <div className="rp-license">
                <div className="rp-license-row">
                  <KeyRound size={15} />
                  <div className="rp-license-meta">
                    <strong>
                      {tierLabel}
                      {relayLic?.active && relayLic.days_left > 0 && relayLic.days_left < 9000 ? ` · 剩余 ${relayLic.days_left} 天` : ''}
                    </strong>
                    <small>
                      {relayLic?.active
                        ? (limitMb > 0
                          ? `已解锁广州 200M 极速 UDP 专线 + 2K 超清画质 · 本月高速流量 ${usedMb} MB / ${limitMb} MB`
                          : '已解锁广州 200M 极速 UDP 专线 + 2K 超清画质 · P2P 直连不限流')
                        : relayQuota?.floor
                          ? '免费版 1GB 云中继已用完（已平滑切换 360Kbps 省流保底不断网）· 升级 Pro 解锁广州 200M 极速专线 + 20GB/月'
                          : `免费版：广州 STUN 直连不限流 + 本月中继 ${usedMb} / ${limitMb || 1024} MB · 升级 Pro 解锁广州 200M 极速专线 & 2K/30fps 超清`}
                    </small>
                  </div>
                  <button type="button" className="rp-link" disabled={!!working} onClick={() => setLicenseOpen(v => !v)}>
                    <Sparkles size={13} />{licenseOpen ? t('收起', 'Close') : relayLic?.active ? t('续费/换绑', 'Renew') : t('卡密升级 Pro', 'Activate key')}
                  </button>
                </div>
                {licenseMsg && <small className="rp-license-ok">{licenseMsg}</small>}
                {licenseOpen && (
                  <div className="rp-license-form">
                    <input
                      value={licenseKey}
                      onChange={e => setLicenseKey(e.target.value)}
                      placeholder="输入卡密 RF-PRO-XXXX-XXXX-XXXX"
                      onKeyDown={e => { if (e.key === 'Enter') void activateLicense() }}
                    />
                    <button type="button" className="rp-primary" disabled={!!working || !licenseKey.trim()} onClick={() => void activateLicense()}>
                      {working === 'license' ? t('激活中…', 'Activating…') : t('立即激活', 'Activate')}
                    </button>
                  </div>
                )}
              </div>
            )}

            <div className="rp-network" data-online={online && !useLan}>
              {relayConnecting ? <LoaderCircle className="rp-spin" size={18} /> : useLan ? <Wifi size={18} /> : <Globe2 size={18} />}
              <div>
                <strong>{useLan ? t('同一 Wi-Fi 直连', 'Same Wi-Fi') : relayConnecting ? t('正在连接云中继…', 'Connecting relay…') : t('Runfold 云中继已就绪', 'Cloud relay ready')}</strong>
                <small>
                  {useLan
                    ? t('手机和电脑在同一局域网内零流量直连', 'Direct local network connection')
                    : online
                      ? t('香港信令 + 广州低延迟媒体加速，支持 4G / 5G 与异地 Wi-Fi', 'Cellular & remote Wi-Fi ready out of the box')
                      : t('正在建立云中继连接…', 'Connecting to cloud relay…')}
                </small>
              </div>
              <button aria-label={t('网络详情', 'Network details')} className="rp-icon" aria-expanded={manual} onClick={() => setManual(!manual)}>
                <ChevronDown size={16} />
              </button>
            </div>
            {manual && (
              <>
                <div className="rp-routes" role="group" aria-label={t('选择二维码网络', 'Connection route')}>
                  <button aria-pressed={!useLan} onClick={() => setRoute('remote')}><Globe2 size={14} />{t('云中继（4G/5G/异地）', 'Cloud relay')}</button>
                  <button aria-pressed={useLan} disabled={!localUrl} onClick={() => setRoute('lan')}><Wifi size={14} />{t('同一 Wi-Fi 直连', 'Same Wi-Fi')}</button>
                </div>
                <div className="rp-more">
                  {endpoint && <input readOnly aria-label={t('配对链接', 'Connection URL')} onFocus={e => e.target.select()} value={endpoint} />}
                  <p>{share?.turn ? t('已启用广州 TURN 极速专线中继（Pro）', 'Pro TURN relay active') : t('当前使用免费广州 STUN P2P 直连与云端中继，安装即用无需配置任何穿透或域名。', 'Zero-config Cloud Relay + STUN P2P active.')}</p>
                </div>
              </>
            )}
            {diagnostic && (!useLan || manual) && (
              <div role="status" className="rp-warning rp-diagnostic"><span>{diagnostic}</span></div>
            )}
          </div>
          {manual && (
            <div className="rp-footer">
              <button onClick={settings}><Settings2 size={15} />{t('网络与通知', 'Network settings')}</button>
              <button disabled={!!working} onClick={() => perform('test')}><BellRing size={15} />{t('测试协助', 'Test request')}</button>
              <a href="/mobile" target="_blank" rel="noreferrer"><ExternalLink size={15} />{t('预览手机端', 'Preview mobile')}</a>
            </div>
          )}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}
