import * as Dialog from '@radix-ui/react-dialog'
import { useEffect, useRef, useState } from 'react'
import { QRCodeSVG } from 'qrcode.react'
import {
  BellRing, Check, ChevronDown, ClipboardCopy, ExternalLink, Globe2, KeyRound, Keyboard, Link2, LoaderCircle,
  Monitor, MousePointer2, QrCode, ScanLine, Settings2, ShieldCheck, Smartphone, Sparkles, Trash2, Wifi, X,
} from 'lucide-react'
import { api } from '../api/client'
import { localShare, redeemLicense, type ShareStatus } from '../api/remote'
import { t } from '../locale'
import type { MobileInfo } from '../types'
import { RunfoldIcon } from './ui/BrandIcons'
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

function stripPinAndGrant(rawUrl: string, deviceName?: string): string {
  if (!rawUrl) return ''
  try {
    const u = new URL(rawUrl)
    u.searchParams.delete('pin')
    u.hash = ''
    if (deviceName && !u.searchParams.get('name')) {
      u.searchParams.set('name', deviceName)
    }
    return u.toString()
  } catch {
    return rawUrl.split('#')[0]
  }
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
  const [manual, setManual] = useState(false)
  const [route, setRoute] = useState<'auto' | 'lan' | 'remote'>('auto')
  const [retry, setRetry] = useState(0)
  const [licenseOpen, setLicenseOpen] = useState(false)
  const [licenseKey, setLicenseKey] = useState('')
  const [licenseMsg, setLicenseMsg] = useState('')
  const copyTimer = useRef<number>()
  useEffect(() => () => clearTimeout(copyTimer.current), [])

  useEffect(() => {
    if (working) return
    let closed = false
    let timer: number
    async function sync() {
      let delay = 1500
      try {
        const [state, network] = await Promise.all([localShare(), api.mobileInfo(AbortSignal.timeout(8000))])
        if (closed) return
        if (state.pending_pairs?.length || (network.relay?.running && !network.relay.connected)) delay = 1000
        else if (state.busy) delay = 2000
        else delay = 2500
        setInfo(network)
        setShare(state)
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

  const paired = !!share?.paired
  const live = !!share?.busy
  const relayConnected = !!info.relay?.connected
  const diagnostic = !relayConnected && info.relay?.error
  const relayConnecting = !!info.relay?.running && !relayConnected && !diagnostic
  const online = !!info.access_mode && info.access_mode !== 'lan'
  const localUrl = info.lan_url || (!online ? info.mobile_url : '')
  const useLan = !!localUrl && (route === 'lan' || (route === 'auto' && !online))
  const rightsSummary = [
    (paired ? share?.direct : direct) ? t('主动控制', 'Direct access') : t('仅流程协助', 'Assistance only'),
    (paired ? share?.keyboard : keyboard) && t('键盘', 'Keyboard'),
    (paired ? share?.clipboard : clipboard) && t('剪贴板与文件', 'Clipboard & files'),
  ].filter(Boolean).join(' · ')
  // Fixed QR code: never rotates, no secret or PIN embedded in QR!
  const rawEndpoint = !share || (!useLan && !online) ? '' : (useLan ? localUrl : info.mobile_url)
  const endpoint = stripPinAndGrant(rawEndpoint, info.device_name)
  const host = info.device_name || info.primary_ip || t('当前电脑', 'This PC')
  const devices = share?.devices || []
  const pendingPairs = share?.pending_pairs || []
  const deviceCount = share?.device_count ?? devices.length
  const activeSessions = share?.active_sessions || (live ? 1 : 0)
  const stateLabel = live
    ? t(`已连接 ${activeSessions} 台`, `${activeSessions} live`)
    : paired
      ? t(`已授权 ${deviceCount} 台`, `${deviceCount} paired`)
      : t('固定二维码就绪', 'Ready')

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
    key: 'permissions' | 'disconnect' | 'revoke' | 'test' | 'approve_pair' | 'reject_pair' | 'revoke_device',
    opts?: {
      keyboard?: boolean
      direct?: boolean
      shortcuts?: boolean
      clipboard?: boolean
      binding?: string
      pendingId?: string
    },
  ) {
    setWorking(key)
    setError('')
    try {
      if (key === 'test') {
        await test()
      } else {
        const state = await localShare(
          key,
          opts?.keyboard ?? keyboard,
          opts?.direct ?? direct,
          opts?.binding ?? share?.binding ?? '',
          opts?.shortcuts,
          paired ? opts?.clipboard ?? !!share?.clipboard : clipboard,
          opts?.pendingId ?? '',
        )
        setShare(state)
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
            <span className="rp-mark"><RunfoldIcon className="size-8" /></span>
            <div>
              <Dialog.Title>{t('连接手机', 'Connect mobile')}</Dialog.Title>
              <Dialog.Description><Monitor size={13} />{host}</Dialog.Description>
            </div>
            <Dialog.Close aria-label={t('关闭', 'Close')} className="rp-icon"><X size={19} /></Dialog.Close>
          </div>
          <div className="rp-scroll">
            {/* Pending Mobile Pair Approval Banner */}
            {pendingPairs.length > 0 && (
              <div className="rp-pending-list">
                {pendingPairs.map(req => (
                  <div key={req.pending_id} className="rp-pending-card">
                    <div>
                      <strong>{t('请求连接 · ', 'Connection request · ')}{req.label}</strong>
                      <small>{t('请核对手机上的四位码 ', 'Check this code on your phone ')}<span className="rp-code-pill">{req.verify_code}</span></small>
                    </div>
                    <div className="rp-pending-actions">
                      <button
                        type="button"
                        className="rp-primary"
                        disabled={!!working}
                        onClick={() => void perform('approve_pair', { pendingId: req.pending_id })}
                      >
                        <Check size={14} />{t('同意连接', 'Approve')}
                      </button>
                      <button
                        type="button"
                        className="rp-neutral"
                        disabled={!!working}
                        onClick={() => void perform('reject_pair', { pendingId: req.pending_id })}
                      >
                        {t('拒绝', 'Reject')}
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}

            <div className="rp-grid">
              <div className="rp-scan">
                <h3><ScanLine size={17} />{t('固定二维码 · 扫码直连', 'Fixed QR · Scan to connect')}</h3>
                <div className="rp-qr">
                  {endpoint ? (
                    <QRCodeSVG
                      size={182}
                      level="M"
                      fgColor="#122143"
                      title={t('电脑固定连接二维码', 'Connection QR')}
                      value={endpoint}
                    />
                  ) : (
                    <div className="rp-wait" role="status">
                      {relayConnecting ? <LoaderCircle className="rp-spin" /> : <QrCode />}
                      <strong>{diagnostic ? t('云中继连接失败', 'Relay connection failed') : relayConnecting ? t('正在连接云中继…', 'Connecting relay…') : t('等待网络就绪…', 'Waiting for network…')}</strong>
                      <small>{relayConnecting ? t('正在连接，请稍候', 'Connecting to cloud relay') : t('可切换同一 Wi-Fi', 'Or use same Wi-Fi')}</small>
                    </div>
                  )}
                </div>
                {endpoint && (
                  <button className="rp-link" onClick={() => copy('url', endpoint)}>
                    {copied === 'url' ? <Check size={15} /> : <Link2 size={15} />}
                    {copied === 'url' ? t('已复制', 'Copied') : t('复制固定连接', 'Copy link')}
                  </button>
                )}
                {!paired && !endpoint && (
                  <a className="rp-download" href="https://runfold.top/#download" target="_blank" rel="noreferrer">
                    <Smartphone size={13} />{t('下载 Runfold 安卓版', 'Get Runfold for Android')}<ExternalLink size={12} />
                  </a>
                )}
                <small>
                  {info.mobile_pin
                    ? t(`首次连接时，在电脑上同意请求，或在手机上输入口令 ${info.mobile_pin}。`, `Approve the first request here or enter ${info.mobile_pin} on your phone.`)
                    : t('首次扫码后，请在电脑上确认连接。', 'Approve the first connection on this PC.')}
                </small>
              </div>
              <section className="rp-access">
                <div className="rp-line">
                  <h3>{t('已授权设备', 'Paired devices')}</h3>
                  <span className="rp-status" data-active={live || paired}>{stateLabel}</span>
                </div>
                {devices.length > 0 ? (
                  <div className="rp-device-list">
                    {devices.map(dev => (
                      <div key={dev.binding} className="rp-device-row">
                        <div className="rp-device-meta">
                          <strong>{dev.label} <span className="rp-device-id">· {dev.binding.slice(-6)}</span></strong>
                          <small data-online={dev.online}>{dev.online ? t('远程控制中', 'Connected') : t('已授权 · 可随时重连', 'Paired · Ready to reconnect')}</small>
                        </div>
                        <button
                          type="button"
                          className="rp-device-del"
                          disabled={!!working}
                          title={t('删除该设备授权（下次需重新扫码验证）', 'Remove access and require pairing again')}
                          onClick={() => void perform('revoke_device', { binding: dev.binding })}
                        >
                          <Trash2 size={14} />{t('删除', 'Remove')}
                        </button>
                      </div>
                    ))}
                  </div>
                ) : (
                  <p>{t('已授权的手机和平板会显示在这里。设备可直接重连，直到你删除授权。', 'Paired phones and tablets appear here. They can reconnect until you remove their access.')}</p>
                )}

                <details className="rp-rights">
                  <summary>
                    <ShieldCheck size={17} />
                    <span><strong>{t('控制权限', 'Device permissions')}</strong><small>{rightsSummary}</small></span>
                    <ChevronDown size={16} />
                  </summary>
                  <Permission
                    icon={MousePointer2}
                    title={t('主动控制', 'Direct access')}
                    hint={(paired ? share?.direct : direct) ? t('连接电脑后默认即可直接控制', 'Control anytime after pairing') : t('仅在流程请求协助时接管', 'Only assist a paused run')}
                    on={paired ? !!share?.direct : direct}
                    change={v => paired ? perform('permissions', { direct: v, keyboard: !!share?.keyboard, shortcuts: !!share?.shortcuts }) : setDirect(v)}
                    locked={live || !!working}
                  />
                  <Permission
                    icon={Keyboard}
                    title={t('键盘输入', 'Keyboard')}
                    hint={t('文字和 Win、Ctrl、Shift、Alt 组合键', 'Text and Win, Ctrl, Shift, Alt shortcuts')}
                    on={paired ? !!share?.keyboard : keyboard}
                    change={v => paired ? perform('permissions', { keyboard: v, direct: !!share?.direct }) : setKeyboard(v)}
                    locked={live || !!working}
                  />
                  <Permission
                    icon={ClipboardCopy}
                    title={t('剪贴板与文件互传', 'Clipboard & file transfer')}
                    hint={t('远控期间自动双向同步文字，并支持图片和文件互传', 'Sync copied text and transfer images or files during remote control')}
                    on={paired ? !!share?.clipboard : clipboard}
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
                      {live && (
                        <button disabled={!!working} className="rp-primary" onClick={() => void perform('disconnect')}>
                          {t('断开远程（保留授权）', 'Disconnect')}
                        </button>
                      )}
                      {paired && (
                        <button disabled={!!working} className="rp-neutral" onClick={() => void perform('revoke')}>
                          {t('清空全部设备', 'Revoke all')}
                        </button>
                      )}
                    </div>
                  )}
                  <small className="rp-safety">
                    <ShieldCheck size={14} />
                    {share?.hotkey
                      ? t('急停并撤销', 'Stop and revoke') + ' · ' + share.hotkey.replace(/\+/g, ' + ').toUpperCase()
                      : t('断开远程仅结束画面，删除设备才需重新扫码', 'Disconnect ends view only; delete device to require re-scan')}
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
                      aria-label={t('卡密', 'License key')} placeholder="RF-PRO-XXXX-XXXX-XXXX"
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
                <strong>{useLan ? t('同一 Wi-Fi 直连', 'Same Wi-Fi') : relayConnected ? t('Runfold 云中继已就绪', 'Cloud relay ready')
                  : online ? t('公网连接已就绪', 'Public connection ready') : relayConnecting ? t('正在连接云中继…', 'Connecting relay…') : t('云中继未连接', 'Cloud relay offline')}</strong>
                <small>
                  {useLan
                    ? t('手机和电脑在同一局域网内零流量直连', 'Direct local network connection')
                    : online
                      ? t('支持 4G / 5G 与异地 Wi-Fi', 'Cellular & remote Wi-Fi ready')
                      : relayConnecting ? t('正在建立云中继连接…', 'Connecting to cloud relay…') : t('请检查远程与通知设置', 'Check remote settings')}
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
                  {relayConnected && <p>{share?.turn ? t('已启用广州 TURN 极速专线中继（Pro）', 'Pro TURN relay active') : t('已连接云中继，可跨网络扫码连接。', 'Cloud relay ready for remote connections.')}</p>}
                </div>
              </>
            )}
            {diagnostic && (!useLan || manual) && (
              <div role="status" className="rp-warning rp-diagnostic"><span>{diagnostic}</span></div>
            )}
          </div>
          {manual && (
            <div className="rp-footer">
              <button onClick={settings}><Settings2 size={15} />{t('远程与通知', 'Network settings')}</button>
              <button disabled={!!working} onClick={() => void perform('test')}><BellRing size={15} />{t('测试协助', 'Test request')}</button>
              <a href="/mobile" target="_blank" rel="noreferrer"><ExternalLink size={15} />{t('预览手机端', 'Preview mobile')}</a>
            </div>
          )}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}
