import * as Dialog from '@radix-ui/react-dialog'
import { useEffect, useRef, useState } from 'react'
import { QRCodeSVG } from 'qrcode.react'
import { BellRing, Check, ChevronDown, Copy, ExternalLink, Globe2, Keyboard, Link2,
  Monitor, MousePointer2, QrCode, ScanLine, Settings2, ShieldCheck, Smartphone, Wifi, X } from 'lucide-react'
import { api } from '../api/client'
import { localShare, type ShareStatus } from '../api/remote'
import { t } from '../locale'
import type { MobileInfo } from '../types'
import { buildUniversalPairingLink, desktopQr } from '../utils/pairing'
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
  const [keyboard,setKeyboard]=useState(false)
  const [working,setWorking]=useState('')
  const [error,setError]=useState('')
  const [syncError,setSyncError]=useState('')
  const [copied,setCopied]=useState('')
  const [showCode,setShowCode]=useState(false)
  const [manual,setManual]=useState(false)
  const [retry,setRetry]=useState(0)
  const copyTimer=useRef<number>()
  useEffect(()=>()=>clearTimeout(copyTimer.current),[])
  useEffect(()=>{
    if(working) return
    let closed=false
    let timer:number
    async function sync() {
      try{
        const [state,network]=await Promise.all([localShare(),api.mobileInfo()])
        if(closed)return
        setInfo(network)
        setShare(prev=>({...state,code:state.pairing?prev?.code:undefined}))
        if(!state.pairing)setShowCode(false)
        setSyncError('')
      }catch(e:any){
        if(!closed)setSyncError(e.status===403?
          t('请在这台电脑上通过 127.0.0.1 打开工作台，再管理授权。','Open Studio on this PC at 127.0.0.1 to manage access.'):
          t('暂时无法获取设备状态，请检查电脑服务。','Cannot reach the PC service.'))
      }
      if(!closed)timer=window.setTimeout(sync,3000)
    }
    void sync()
    return ()=>{closed=true;clearTimeout(timer)}
  },[working,retry])
  const paired=!!share?.paired
  const live=!!share?.busy
  const pending=!!share?.pairing
  const locked=pending || paired || live
  const activeCode=showCode && pending ? share?.code : undefined
  const tunnel=info.tunnel
  const online=info.access_mode && info.access_mode!=='lan'
  const endpoint=buildUniversalPairingLink(info.mobile_url,info.device_name)
  const host=info.device_name || info.primary_ip || t('当前电脑','This PC')
  const stateLabel=live?t('共享中','Sharing'):paired?t('已绑定','Paired'):pending?t('等待配对','Pairing'):
    share?t('未绑定','Unpaired'):t('检查中','Checking')
  const networkTitle=info.access_mode==='cloud_relay'?t('云中继','Cloud relay'):
    info.access_mode==='tunnel'?t('公网穿透','Tunnel'):info.access_mode==='custom_public'?t('固定域名','Custom URL'):
    t('局域网','Local network')
  const progress=tunnel?.enabled&&!tunnel.ready
  const diagnostic=tunnel?.error || (info.relay?.running&&!info.relay.connected?info.relay.error:'')
  async function perform(key:'pair'|'disconnect'|'revoke'|'network'|'test'){
    setWorking(key)
    setError('')
    try {
      if(key==='network'){
        const res=await (tunnel?.enabled?api.tunnelStop():api.tunnelStart())
        setInfo(res.mobile_info)
      } else if(key==='test'){
        await test()
      } else {
        const state=await localShare(key,locked?share!.keyboard:keyboard,locked?share!.direct:direct)
        setShare(state)
        setShowCode(!!state.code)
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
              <h3><ScanLine size={17}/>{activeCode?t('扫描授权码','Scan for control'):t('扫码连接电脑','Scan to connect')}</h3>
              <p>{activeCode?t('使用已连接手机的「扫一扫」','Scan with the connected phone'):
                t('使用 Runfold 移动工作台扫一扫','Use the scanner in Runfold Mobile')}</p>
              <div className="rp-qr">
                <QRCodeSVG size={165} level="M" fgColor="#122143"
                  title={activeCode?t('远程桌面授权二维码','Desktop access QR'):t('电脑连接二维码','Connection QR')}
                  value={activeCode?desktopQr(activeCode):endpoint}/>
              </div>
              {pending && share?.code ? <button className="rp-link" onClick={()=>setShowCode(!showCode)}>
                <QrCode size={15}/>{activeCode?t('切换到电脑连接码','Show connection QR'):t('切换到桌面授权码','Show control QR')}</button> :
                <button className="rp-link" onClick={()=>copy('url',endpoint)}>
                  {copied==='url'?<Check size={15}/>:<Link2 size={15}/>}{copied==='url'?t('已复制','Copied'):t('复制配对链接','Copy pairing link')}</button>}
              <small>{activeCode?t('仅限本人扫码 · 5 分钟内有效','Private · valid for 5 minutes'):
                t('连接信息含访问口令，请勿转发','Contains your PIN. Keep it private.')}</small>
            </div>
            <section className="rp-access">
              <div className="rp-line"><h3>{t('远程桌面','Remote desktop')}</h3>
                <span className="rp-status" data-active={live||paired} data-wait={pending}>{stateLabel}</span></div>
              <p>{paired?t('绑定设备','Paired device')+' · '+share!.binding.slice(-6)+' · '+t('撤销后可更换手机','Revoke to change phones'):
                t('绑定后可查看和操作主屏幕，重启后仍有效。','Pairing grants access to your main screen, even after restart.')}</p>
              <div className="rp-rights">
                <Permission icon={MousePointer2} title={t('主动控制','Direct access')}
                  hint={(locked?share?.direct:direct)?t('可随时连接，也可响应流程协助','Connect at any time or assist a run'):t('仅在流程请求协助时接管','Only assist a paused run')}
                  on={locked?!!share?.direct:direct} change={setDirect} locked={locked || !!working}/>
                <Permission icon={Keyboard} title={t('键盘输入','Keyboard')}
                  hint={t('文字、回车、退格、Tab 和 Esc','Text, Enter, Backspace, Tab and Esc')}
                  on={locked?!!share?.keyboard:keyboard} change={setKeyboard} locked={locked || !!working}/>
              </div>
              <div className="rp-controls">
                {pending && share?.code && <div className="rp-secret">
                  <code>{share.code.match(/.{4}/g)?.join(' ')}</code>
                  <button aria-label={t('复制配对码','Copy pairing code')} onClick={()=>copy('code',share.code!)}>
                    {copied==='code'?<Check size={15}/>:<Copy size={15}/>}</button></div>}
                {syncError?<button className="rp-neutral" onClick={()=>setRetry(v=>v+1)}>{t('重新检查','Retry')}</button>:
                  !info.pin_enabled&&!locked?<button className="rp-primary" onClick={settings}>{t('先设置手机访问口令','Set a mobile PIN')}</button>:
                  <div className="rp-row">
                    {!live&&!paired&&<button disabled={!share||!!working} className="rp-primary" onClick={()=>perform('pair')}>
                      <QrCode size={16}/>{pending?t('重新生成','Regenerate'):t('生成配对码','Generate pairing code')}</button>}
                    {live&&<button disabled={!!working} className="rp-primary" onClick={()=>perform('disconnect')}>{t('断开本次连接','Disconnect')}</button>}
                    {locked&&<button disabled={!!working} className="rp-neutral" onClick={()=>perform('revoke')}>
                      {pending?t('取消配对','Cancel pairing'):t('撤销授权','Revoke access')}</button>}
                  </div>}
                <small className="rp-safety"><ShieldCheck size={14}/>{share?.hotkey?
                  t('急停并撤销','Stop and revoke')+' · '+share.hotkey.replace(/\+/g,' + ').toUpperCase():
                  t('仅绑定自己的手机，可随时撤销','Pair only your own phone. Revoke anytime.')}</small>
              </div>
            </section>
          </div>
          {(error||syncError)&&<p className="rp-warning" role="alert">{error||syncError}</p>}
          <div className="rp-network">
            {online?<Globe2 size={18}/>:<Wifi size={18}/>}
            <div><strong>{networkTitle}</strong><small>{progress?t('正在检查公网连接…','Checking tunnel…'):online?
              (share?.turn?t('视频中继可用','TURN configured'):t('未配置视频中继，跨网画面可能受限','No TURN configured. Video may be limited.')):
              t('请连接同一网络','Use the same Wi-Fi')}</small></div>
            <button className="rp-link" disabled={!!working} onClick={()=>perform('network')}>
              {working==='network'?t('处理中…','Updating…'):tunnel?.enabled?t('关闭穿透','Disable tunnel'):t('开启 4G/5G 穿透','Enable tunnel')}</button>
            <button aria-label={t('网络详情','Network details')} className="rp-icon" aria-expanded={manual} onClick={()=>setManual(!manual)}><ChevronDown size={16}/></button>
          </div>
          {diagnostic && <p role="status" className="rp-warning">{diagnostic}</p>}
          {manual && <div className="rp-more">
            <input readOnly aria-label={t('配对链接','Connection URL')} onFocus={e=>e.target.select()} value={endpoint}/>
            {online&&info.lan_url&&<button className="rp-link" onClick={()=>copy('lan',info.lan_url!)}>
              {copied==='lan'?t('已复制','Copied'):t('复制局域网链接','Copy LAN link')}</button>}
            <p>{share?.turn?t('已配置 TURN 视频中继','TURN configured'):t('未配置 TURN 视频中继，部分蜂窝网络可能无法显示画面。','No TURN. Video may fail on cellular.')}</p>
            {tunnel?.ready&&<p>{t('公网回连正常','Verified public URL')} · {tunnel.protocol} {tunnel.public_url.includes('.trycloudflare.com')&&t(' · 临时域名重连后可能变化',' · Temporary address may change')}</p>}
          </div>}
        </div>
        <div className="rp-footer">
          <button onClick={settings}><Settings2 size={15}/>{t('网络与通知','Network settings')}</button>
          <button disabled={!!working} onClick={()=>perform('test')}><BellRing size={15}/>{t('测试协助','Test request')}</button>
          <a href="/mobile" target="_blank" rel="noreferrer"><ExternalLink size={15}/>{t('预览手机端','Preview mobile')}</a>
        </div>
      </Dialog.Content>
    </Dialog.Portal>
  </Dialog.Root>
}
