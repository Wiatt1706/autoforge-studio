import * as Dialog from '@radix-ui/react-dialog'
import { useEffect, useRef, useState } from 'react'
import { QRCodeSVG } from 'qrcode.react'
import { BellRing, Check, ChevronDown, ClipboardCopy, ExternalLink, Globe2, KeyRound, Keyboard, Link2, LoaderCircle, RefreshCw,
  Monitor, MousePointer2, QrCode, ScanLine, Settings2, ShieldCheck, Smartphone, Wifi, X } from 'lucide-react'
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

function Permission({icon:Icon,title,hint,on,locked,change}:{
  icon:typeof Keyboard; title:string;hint:string;on:boolean;locked:boolean;change:(v:boolean)=>void
}){
  return <button type="button" className="rp-permission" role="switch" aria-checked={on}
    disabled={locked} onClick={()=>change(!on)} aria-label={title}>
    <Icon size={18}/><span><strong>{title}</strong><small>{hint}</small></span>
    <span className="rp-switch" aria-hidden="true"/>
  </button>
}

export function DesktopShare({initial,close,settings,refresh,test}:Props) {
  const [info,setInfo]=useState(initial)
  const [share,setShare]=useState<ShareStatus>()
  const [direct,setDirect]=useState(true)
  const [keyboard,setKeyboard]=useState(true)
  const [clipboard,setClipboard]=useState(true)
  const [working,setWorking]=useState('')
  const [error,setError]=useState('')
  const [syncError,setSyncError]=useState('')
  const [copied,setCopied]=useState('')
  const [workspace,setWorkspace]=useState(false)
  const [manual,setManual]=useState(false)
  const [route,setRoute]=useState<'auto'|'lan'|'remote'>('auto')
  const [retry,setRetry]=useState(0)
  const [licenseOpen,setLicenseOpen]=useState(false)
  const [licenseKey,setLicenseKey]=useState('')
  const [licenseMsg,setLicenseMsg]=useState('')
  const copyTimer=useRef<number>()
  useEffect(()=>()=>clearTimeout(copyTimer.current),[])
  useEffect(()=>{
    if(working) return
    let closed=false
    let timer:number
    async function sync() {
      let delay=3500
      try{
        const [state,network]=await Promise.all([localShare(),api.mobileInfo(AbortSignal.timeout(8000))])
        if(closed)return
        if(network.tunnel?.enabled && network.tunnel.phase!=='ready')delay=1200
        else if(state.pairing||state.busy)delay=1800
        setInfo(network)
        setShare(prev=>({...state,code:state.pairing?prev?.code:undefined}))
        setSyncError('')
      }catch(e:any){
        if(!closed)setSyncError(e.status===403?
          t('请在这台电脑上通过 127.0.0.1 打开工作台，再管理授权。','Open Studio on this PC at 127.0.0.1 to manage access.'):
          t('暂时无法获取设备状态，请检查电脑服务。','Cannot reach the PC service.'))
      }
      if(!closed)timer=window.setTimeout(sync,delay)
    }
    void sync()
    return ()=>{closed=true;clearTimeout(timer)}
  },[working,retry])
  const paired=!!share?.paired
  const live=!!share?.busy
  const pending=!!share?.pairing
  const locked=pending || paired || live
  const activeCode=pending ? share?.code : undefined
  const tunnel=info.tunnel
  const online=!!info.access_mode && info.access_mode!=='lan'
  const progress=!!tunnel?.enabled&&!tunnel.ready
  const localUrl=info.lan_url || (!online?info.mobile_url:'')
  const useLan=!!localUrl&&(route==='lan'||(route==='auto'&&!online))
  const rightsSummary=[
    (locked?share?.direct:direct)?t('主动控制','Direct access'):t('仅流程协助','Assistance only'),
    (locked?share?.keyboard:keyboard)&&t('键盘','Keyboard'),
    (locked?share?.clipboard:clipboard)&&t('剪贴板与文件','Clipboard & files'),
  ].filter(Boolean).join(' · ')
  const needTunnel=!useLan&&!online&&!progress
  const waiting=!useLan&&!online&&progress
  const endpoint=!share || waiting || needTunnel || (!activeCode&&!paired&&!workspace) ? '' :
    buildUniversalPairingLink(useLan?localUrl:info.mobile_url,info.device_name,activeCode)
  const host=info.device_name || info.primary_ip || t('当前电脑','This PC')
  const stateLabel=live?t('共享中','Sharing'):paired?t('已绑定','Paired'):pending&&waiting?t('等待网络','Waiting for network'):pending?t('等待扫码','Waiting'):
    share?t('未绑定','Unpaired'):t('检查中','Checking')
  const networkTitle=useLan?t('局域网','Local network'):info.access_mode==='cloud_relay'?t('云中继','Cloud relay'):
    info.access_mode==='tunnel'?t('公网穿透','Tunnel'):info.access_mode==='custom_public'?t('固定域名','Custom URL'):
    t('跨网连接','Remote')
  const phase=tunnel?.phase
  const limited=tunnel?.rate_limited && phase==='retrying'
  const phaseText=limited?t('临时域名申请受限','Rate limited'):phase==='retrying'?t('正在重连','Reconnecting') :
    phase==='registering'?t('正在连接公网节点','Connecting to edge'):
    phase==='verifying'?t('正在验证公网地址','Verifying address'):
    phase==='rechecking'?t('正在复查原地址','Rechecking address'):t('正在启动穿透','Starting tunnel')
  const canCheck=!limited&&(phase==='verifying'||phase==='retrying'||phase==='rechecking')
  const diagnostic=tunnel?.error || (info.relay?.running&&!info.relay.connected?info.relay.error:'')
  const relayLic=info.relay?.relay_license
  const relayQuota=info.relay?.relay_quota
  const tierLabel=relayLic?.active?(relayLic.tier==='ultra'?'Ultra 尊享版':'Pro 极速版'):t('免费版','Free')
  const usedMb=relayQuota?Math.round(relayQuota.used_bytes/1048576):0
  const limitMb=relayQuota&&relayQuota.limit_bytes>0?Math.round(relayQuota.limit_bytes/1048576):0
  async function activateLicense(){
    const code=licenseKey.trim()
    if(!code)return
    setWorking('license')
    setError('')
    setLicenseMsg('')
    try{
      const res=await redeemLicense(code)
      setLicenseKey('')
      setLicenseOpen(false)
      setLicenseMsg(t(`已激活 ${res.license?.tier==='ultra'?'Ultra':'Pro'}（剩余 ${res.license?.days_left||0} 天）`,
        `Activated ${res.license?.tier||'pro'} (${res.license?.days_left||0}d left)`))
      setInfo(await api.mobileInfo(AbortSignal.timeout(8000)))
    }catch(e:any){
      setError(e.message||t('卡密激活失败','Activation failed'))
    }finally{setWorking('')}
  }
  async function perform(key:'invite'|'permissions'|'disconnect'|'revoke'|'network'|'test'|'check',rights?:{keyboard:boolean;direct:boolean;shortcuts?:boolean;clipboard?:boolean}){
    setWorking(key)
    setError('')
    try {
      if(key==='network'||key==='check'){
        const res=await (key==='check'?api.tunnelCheck():tunnel?.enabled?api.tunnelStop():api.tunnelStart())
        if(key==='network')setRoute(tunnel?.enabled?'auto':'remote')
        setInfo(res.mobile_info)
      } else if(key==='test'){
        await test()
      } else {
        if(key==='invite'&&needTunnel){
          const res=await api.tunnelStart()
          setInfo(res.mobile_info)
        }
        const state=await localShare(key,rights?.keyboard??keyboard,rights?.direct??direct,share?.binding,rights?.shortcuts,
          paired?rights?.clipboard??!!share?.clipboard:clipboard)
        setShare(state)
        setWorkspace(false)
        if(key==='invite'&&!info.pin_enabled)setInfo(await api.mobileInfo(AbortSignal.timeout(8000)))
        refresh()
      }
    } catch(e:any){
      setError(e.status===403?t('授权请求被拒绝。请通过本机地址重新打开工作台。','Please reopen Studio locally.'):e.message)
    } finally {setWorking('')}
  }
  async function copy(key:string,value:string){
    try{
      await navigator.clipboard.writeText(value)
      setCopied(key)
      clearTimeout(copyTimer.current)
      copyTimer.current=window.setTimeout(()=>setCopied(''),2000)
    }catch{setManual(true);setError(t('请手动选中并复制。','Select the text to copy.'))}
  }
  return <Dialog.Root open onOpenChange={v=>{if(!v)close()}}>
    <Dialog.Portal>
      <Dialog.Overlay className="rp-overlay"/>
      <Dialog.Content className="rp-dialog" onOpenAutoFocus={e=>{e.preventDefault();e.currentTarget && (e.currentTarget as HTMLElement).focus()}}>
        <div className="rp-header">
          <span className="rp-mark"><Smartphone size={22}/></span>
          <div><Dialog.Title>{t('连接手机','Pair your phone')}</Dialog.Title>
            <Dialog.Description><Monitor size={13}/>{host}</Dialog.Description></div>
          <Dialog.Close aria-label={t('关闭','Close')} className="rp-icon"><X size={19}/></Dialog.Close>
        </div>
        <div className="rp-scroll">
          <div className="rp-grid">
            <div className="rp-scan">
              <h3><ScanLine size={17}/>{t('扫码连接电脑','Scan to connect')}</h3>
              <div className="rp-qr">
                {endpoint ? <QRCodeSVG size={182} level="M" fgColor="#122143"
                  title={t('电脑连接二维码','Connection QR')} value={endpoint}/> :
                  <div className="rp-wait" role="status">
                    {waiting||working==='invite'?<LoaderCircle className="rp-spin"/>:<QrCode/>}
                    <strong>{waiting?phaseText:working==='invite'?t('正在准备…','Preparing…'):
                      needTunnel?t('跨网连接','Remote access'):t('准备连接','Ready to pair')}</strong>
                    <small>{waiting&&limited?t((tunnel?.retry_in||0)+' 秒后自动重试','Retry in '+(tunnel?.retry_in||0)+'s'):waiting?t('验证通过后即可扫码','Waiting for a verified address'):
                      needTunnel?t('支持 4G、5G 和异地 Wi-Fi','Enable the tunnel for cellular access'):
                      t('点击「生成连接二维码」开始','Create a QR to get started')}</small>
                  </div>}
              </div>
              {endpoint&&<button className="rp-link" onClick={()=>copy('url',endpoint)}>
                {copied==='url'?<Check size={15}/>:<Link2 size={15}/>}{copied==='url'?t('已复制','Copied'):t('复制连接链接','Copy link')}</button>}
              {!paired&&!endpoint&&<a className="rp-download" href="https://runfold.top/#download" target="_blank" rel="noreferrer">
                <Smartphone size={13}/>{t('下载 Runfold 安卓版','Get Runfold for Android')}<ExternalLink size={12}/>
              </a>}
              <small>{waiting?t('公网地址就绪后可扫码','Scan once the address is ready'):activeCode?t('用 Runfold 扫一扫 · 5 分钟有效 · 请勿转发','Scan with Runfold · Private · 5 min'):
                paired?t('仅更新地址，保留原手机权限','Update the address on your paired device'):
                workspace?t('仅连接工作台 · 请勿转发','Workspace only · keep private'):
                t('手机打开「扫一扫」即可连接','Use Scan in the mobile app')}</small>
            </div>
            <section className="rp-access">
              <div className="rp-line"><h3>{t('远程桌面','Remote desktop')}</h3>
                <span className="rp-status" data-active={live||paired} data-wait={pending}>{stateLabel}</span></div>
              <p>{paired?t('绑定设备','Paired device')+' · '+share!.binding.slice(-6)+' · '+t('撤销后可更换手机','Revoke to change phones'):
                t('用自己的手机打开 Runfold，扫码绑定后即可控制这台电脑。','Scan with Runfold on your phone to pair and control this PC.')}</p>
              <details className="rp-rights">
                <summary><ShieldCheck size={17}/><span><strong>{t('设备权限','Device permissions')}</strong>
                  <small>{rightsSummary}</small></span><ChevronDown size={16}/></summary>
                <Permission icon={MousePointer2} title={t('主动控制','Direct access')}
                  hint={(locked?share?.direct:direct)?t('可随时连接，也可响应流程协助','Connect at any time or assist a run'):t('仅在流程请求协助时接管','Only assist a paused run')}
                  on={locked?!!share?.direct:direct} change={v=>paired?perform('permissions',{direct:v,keyboard:!!share?.keyboard,shortcuts:!!share?.shortcuts}):setDirect(v)} locked={pending || live || !!working}/>
                <Permission icon={Keyboard} title={t('键盘输入','Keyboard')}
                  hint={paired && share?.keyboard && !share.shortcuts ? t('原授权仅支持文字和基础按键','Basic keys only') :
                    t('文字和 Win、Ctrl、Shift、Alt 组合键','Text and Win, Ctrl, Shift, Alt shortcuts')}
                  on={locked?!!share?.keyboard:keyboard} change={v=>paired?perform('permissions',{keyboard:v,direct:!!share?.direct}):setKeyboard(v)} locked={pending || live || !!working}/>
                <Permission icon={ClipboardCopy} title={t('剪贴板与文件互传','Clipboard & file transfer')}
                  hint={t('远控期间自动双向同步文字，并支持图片和文件互传','Sync copied text and transfer images or files during remote control')}
                  on={locked?!!share?.clipboard:clipboard} change={v=>paired?perform('permissions',{
                    keyboard:!!share?.keyboard,direct:!!share?.direct,shortcuts:!!share?.shortcuts,clipboard:v
                  }):setClipboard(v)} locked={pending || live || !!working}/>
              </details>
              <div className="rp-controls">
                {paired&&!live&&share?.keyboard&&!share.shortcuts&&
                  <button className="rp-neutral" disabled={!!working} onClick={()=>perform('permissions',{keyboard:true,direct:share.direct})}>
                    {t('为已绑定手机开启组合键','Allow shortcuts on this phone')}</button>}
                {syncError?<button className="rp-neutral" onClick={()=>setRetry(v=>v+1)}>{t('重新检查','Retry')}</button>:
                  <div className="rp-row">
                    {!live&&!paired&&<button disabled={!share||!!working||(waiting&&!!activeCode)} className="rp-primary" onClick={()=>perform('invite')}>
                      <QrCode size={16}/>{waiting&&activeCode?t('等待公网地址','Waiting for URL'):needTunnel?t('开启跨网并生成二维码','Enable tunnel and create QR'):pending?t('刷新二维码','Refresh QR'):t('生成连接二维码','Create connection QR')}</button>}
                    {live&&<button disabled={!!working} className="rp-primary" onClick={()=>perform('disconnect')}>{t('断开本次连接','Disconnect')}</button>}
                    {locked&&<button disabled={!!working} className="rp-neutral" onClick={()=>perform('revoke')}>
                      {pending?t('取消授权','Cancel'):t('撤销授权','Revoke access')}</button>}
                  </div>}
                {manual&&!locked&&info.pin_enabled&&!needTunnel&&!waiting&&
                  <button className="rp-link" disabled={!!working} onClick={()=>setWorkspace(!workspace)}>
                    {workspace?t('收起工作台二维码','Hide workspace QR'):t('仅连接工作台，不授权桌面','Connect workspace only')}</button>}
                <small className="rp-safety"><ShieldCheck size={14}/>{share?.hotkey?
                  t('急停并撤销','Stop and revoke')+' · '+share.hotkey.replace(/\+/g,' + ').toUpperCase():
                  t('仅绑定自己的手机，可随时撤销','Pair only your own phone. Revoke anytime.')}</small>
              </div>
            </section>
          </div>
          {(error||syncError)&&<p className="rp-warning" role="alert">{error||syncError}</p>}
          <div className="rp-network" data-online={online&&!useLan}>
            {waiting?<LoaderCircle className="rp-spin" size={18}/>:useLan?<Wifi size={18}/>:<Globe2 size={18}/>}
            <div><strong>{useLan?t('同一 Wi-Fi','Same Wi-Fi'):waiting?phaseText:t('跨网连接','Remote access')}</strong>
              <small>{useLan?t('手机和电脑需在同一网络','Connect both devices to the same network'):
                online?t('支持移动网络和异地 Wi-Fi','Cellular and Wi-Fi supported'):t('等待公网地址','Waiting for address')}</small></div>
            {useLan&&!online&&!tunnel?.enabled&&<button className="rp-link" disabled={!!working} onClick={()=>perform('network')}>
              {t('开启跨网','Enable remote access')}</button>}
            <button aria-label={t('网络详情','Network details')} className="rp-icon" aria-expanded={manual} onClick={()=>setManual(!manual)}><ChevronDown size={16}/></button>
          </div>
          {manual&&<>
            <div className="rp-routes" role="group" aria-label={t('选择二维码网络','Connection route')}>
              <button aria-pressed={!useLan} onClick={()=>setRoute('remote')}><Globe2 size={14}/>{t('跨网','Remote')}</button>
              <button aria-pressed={useLan} disabled={!localUrl} onClick={()=>setRoute('lan')}><Wifi size={14}/>{t('同一 Wi-Fi','Wi-Fi')}</button>
            </div>
            <div className="rp-line rp-route-detail">
              <strong>{networkTitle}</strong>
              <button className="rp-link" disabled={!!working} onClick={()=>perform('network')}>
                {working==='network'?t('处理中…','Updating…'):tunnel?.enabled?t('关闭穿透','Disable tunnel'):t('开启 4G/5G 穿透','Enable tunnel')}</button>
            </div>
            {info.relay?.connected && <div className="rp-license">
              <div className="rp-license-row">
                <KeyRound size={15}/>
                <div className="rp-license-meta">
                  <strong>{tierLabel}{relayLic?.active && relayLic.days_left>0 && relayLic.days_left<9000 ? ` · 剩余 ${relayLic.days_left} 天` : ''}</strong>
                  <small>{relayQuota?.floor ? t('本月高速中继已用完，当前处于省流保底（P2P直连仍不限流）','Relay floor active (P2P still unlimited)') :
                    limitMb>0 ? t(`本月高速中继 ${usedMb} MB / ${limitMb} MB · P2P直连不限流`,`Relay ${usedMb}/${limitMb} MB · P2P unlimited`) :
                    t('高速中继已就绪 · P2P直连不限流','High-speed relay ready · P2P unlimited')}</small>
                </div>
                <button type="button" className="rp-link" disabled={!!working} onClick={()=>setLicenseOpen(v=>!v)}>
                  {licenseOpen?t('收起','Close'):relayLic?.active?t('续费/换绑','Renew'):t('输入卡密激活','Activate key')}
                </button>
              </div>
              {licenseMsg && <small className="rp-license-ok">{licenseMsg}</small>}
              {licenseOpen && <div className="rp-license-form">
                <input value={licenseKey} onChange={e=>setLicenseKey(e.target.value)} placeholder="RF-PRO-XXXX-XXXX-XXXX"
                  onKeyDown={e=>{if(e.key==='Enter')void activateLicense()}}/>
                <button type="button" className="rp-primary" disabled={!!working||!licenseKey.trim()} onClick={()=>void activateLicense()}>
                  {working==='license'?t('激活中…','Activating…'):t('立即激活','Activate')}
                </button>
              </div>}
            </div>}
          </>}
          {diagnostic && (!useLan||manual) && <div role="status" className="rp-warning rp-diagnostic"><span>{diagnostic}
            {!limited&&!!tunnel?.retry_in&&' · '+t(tunnel.retry_in+' 秒后重试','Retry in '+tunnel.retry_in+'s')}</span>
            {limited&&waiting&&<button onClick={settings}>{t('设置固定域名','Set up fixed address')}</button>}
            {limited&&waiting&&localUrl&&<button onClick={()=>setRoute('lan')}>{t('改用同一 Wi-Fi','Use Wi-Fi')}</button>}
            {canCheck&&<button disabled={!!working} onClick={()=>perform('check')}><RefreshCw size={14}/>{t('立即重试','Retry now')}</button>}</div>}
          {manual && <div className="rp-more">
            {endpoint&&<input readOnly aria-label={t('配对链接','Connection URL')} onFocus={e=>e.target.select()} value={endpoint}/>}
            <p>{share?.turn?t('已配置 TURN 视频中继','TURN configured'):t('同一 Wi-Fi 可优先尝试直连。跨网首次使用会申请临时地址，长期使用可在「网络与通知」设置自己的固定隧道或中继。','Choose Wi-Fi for local access. For a stable remote address, configure your own tunnel or relay in Network settings.')}</p>
            {phase==='ready'&&tunnel&&<p>{t('公网回连正常','Verified public URL')} · {tunnel.protocol} {tunnel.public_url.includes('.trycloudflare.com')&&t(' · 临时域名重连后可能变化',' · Temporary address may change')}</p>}
          </div>}
        </div>
        {manual&&<div className="rp-footer">
          <button onClick={settings}><Settings2 size={15}/>{t('网络与通知','Network settings')}</button>
          <button disabled={!!working} onClick={()=>perform('test')}><BellRing size={15}/>{t('测试协助','Test request')}</button>
          <a href="/mobile" target="_blank" rel="noreferrer"><ExternalLink size={15}/>{t('预览手机端','Preview mobile')}</a>
        </div>}
      </Dialog.Content>
    </Dialog.Portal>
  </Dialog.Root>
}
