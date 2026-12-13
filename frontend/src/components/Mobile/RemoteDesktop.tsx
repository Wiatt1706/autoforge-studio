import { useEffect, useRef, useState } from 'react'
import { flushSync } from 'react-dom'
import { ChevronUp, Crosshair, MonitorSmartphone, PhoneOff, ScanLine, ShieldCheck, X } from 'lucide-react'
import { DesktopDock, TouchLock } from './DesktopDock'
import { DesktopKeyboard } from './DesktopKeyboard'
import { DesktopMouse, PointerArrow } from './DesktopMouse'
import { useDesktopPointer } from './useDesktopPointer'
import { useDesktopDisplay } from './useDesktopDisplay'
import { useDesktopGestures } from './useDesktopGestures'
import { QrScannerModal } from './QrScannerModal'
import { DeviceArt } from './DeviceArt'
import { DesktopQuality, type VideoProfile } from './desktopQuality'
import { readDesktopQr } from '../../utils/pairing'
import { t } from '../../locale'
import { checkRun, deviceState, pairDevice, forgetDevice, requestPause, connectDesktop, type DesktopLink } from '../../api/remote'
import type { ActiveRunInfo } from '../../types'
import './remote.css'

type Point = {x:number; y:number}
const center = {x:.5,y:.5}
export function RemoteDesktop({host,run,exit,paused,initialCode}:{host:string; run?:ActiveRunInfo; exit:()=>void; paused:()=>void;initialCode?:string}) {
  const video = useRef<HTMLVideoElement>(null)
  const viewport = useRef<HTMLDivElement>(null)
  const stage = useRef<HTMLDivElement>(null)
  const link = useRef<DesktopLink>()
  const request = useRef<AbortController>()
  const seq = useRef(0), gesture = useRef(0), tick = useRef(0), frame = useRef(0)
  const tickAt=useRef(0)
  const display=useDesktopDisplay(viewport)
  const {expanded}=display
  const [mouse,setMouse]=useState(true)
  const [collapsed,setCollapsed]=useState(false)
  const [locked,setLocked]=useState(false)
  const field=useRef<HTMLInputElement>(null)
  const [stageLabel,setStageLabel]=useState('')
  const [online,setOnline]=useState(navigator.onLine)
  const [probe,setProbe]=useState(0)
  const [probeFailed,setProbeFailed]=useState(false)
  const [interrupted,setInterrupted]=useState(false)
  const [state,setState] = useState<'idle'|'connecting'|'live'|'stale'|'ending'>('idle')
  const [error,setError] = useState('')
  const [code,setCode] = useState(initialCode||'')
  const [scanning,setScanning]=useState(false)
  const [scanned,setScanned]=useState(!!initialCode)
  const [device,setDevice] = useState<Awaited<ReturnType<typeof deviceState>>>()
  const binding = device?.known ? device.binding : ''
  const [relayOnly,setRelayOnly] = useState(false)
  const needsPause = !!run && !run.assistance
  useEffect(()=>{
    if(state!=='idle'||!online||document.hidden) return
    const ctrl=new AbortController()
    setProbeFailed(false)
    const timer=setTimeout(()=>{ctrl.abort();setProbeFailed(true)},9000)
    deviceState(ctrl.signal).then(d=>{
      if (!ctrl.signal.aborted) {
        setDevice(d)
        if(!d.known)setInterrupted(false)
        if(!d.turn)setRelayOnly(false)
      }
    }).catch(()=>{if(!ctrl.signal.aborted)setProbeFailed(true)})
      .finally(()=>clearTimeout(timer))
    return ()=>{clearTimeout(timer);ctrl.abort()}
  },[state,online,probe])
  const [scale,setZoom] = useState<number|null>(1)
  const [pan,setPan] = useState(center)
  const [shortcuts,setShortcuts]=useState(false)
  const [middle,setMiddle]=useState(false)
  const [drag,setDrag] = useState(false)
  const [keyboard,setKeyboard] = useState(false)
  const [typing,setTyping] = useState(false)
  const [size,setSize] = useState({width:0,height:0,viewWidth:0,viewHeight:0})
  const [network,setNetwork] = useState('正在测速')
  const live = state === 'live'
  const visible = live || state === 'stale'
  const cover=expanded&&size.width&&size.height
    ? Math.min(5,Math.max(1,size.viewWidth/size.width,size.viewHeight/size.height)):1
  const zoom=scale??cover
  const enabled=live&&!locked
  const showMouse=mouse&&!typing&&!locked
  // Pan stores the normalized center of the viewport. Clamp only the axes
  // that overflow, so a portrait display never drags the desktop into a bar.
  const bound=(v:number,view:number,fit:number)=>{
    const edge=fit?Math.min(.5,view/(2*fit*zoom)):.5
    return Math.max(edge,Math.min(1-edge,v))
  }
  const origin={x:bound(pan.x,size.viewWidth,size.width),y:bound(pan.y,size.viewHeight,size.height)}
  const pointer=useDesktopPointer({...size,origin,zoom,dock:expanded&&!collapsed,assist:expanded&&!!run})
  const {point,cursor,move}=pointer
  const gestures=useDesktopGestures({
    middleClick,togglePrecision:()=>setDrag(v=>!v),
    live:enabled,zoom,pan:origin,pinCursor:showMouse&&!pointer.outside,precision:drag,...size,point:()=>point.current,fresh,move,send,
    press(right=false){gesture.current++;return send('down',{right})},
    view(z,p){if(z!==zoom)setZoom(z);setPan(z===1?center:p)},
  })
  const {handlers,cancel,holding,isPinching}=gestures

  function toggleKeyboard(){
    if(!keyboard){display.explain('电脑未授权键盘输入，请在电脑上开启键盘并重新配对');return}
    if(typing){setTyping(false);return}
    // Keep focus within this tap, including on mobile WebKit.
    flushSync(()=>setTyping(true))
    field.current?.focus({preventScroll:true})
  }
  function fillScreen(){
    setZoom(null)
    setPan(point.current)
    setDrag(false)
  }
  function toggleFullscreen(){
    setCollapsed(false)
    setTyping(false)
    if(expanded)display.leave()
    else {fillScreen();void display.enter()}
  }
  function middleClick(){
    if(!enabled||!middle||!fresh())return
    gesture.current++
    send('middle')
  }
  useEffect(()=>{
    if(!live)setTyping(false)
  },[live])
  useEffect(()=>{
    if(!expanded){
      setCollapsed(false)
      setZoom(1)
      setPan(center)
      setDrag(false)
    }
  },[expanded])

  function fresh(){
    return !!frame.current && !!tickAt.current && performance.now()-Math.min(frame.current,tickAt.current)<=550
  }
  function send(op:string, extra:object={}) {
    const motion=op==='move'||op==='hover'
    const channel=motion?link.current?.motion:link.current?.control
    if(channel?.readyState!=='open' || !tick.current) return false
    if(motion && channel.bufferedAmount>1024) return false
    if(op!=='cancel' && !fresh()) return false
    try {
      channel.send(JSON.stringify({op,seq:++seq.current,gesture:gesture.current,tick:tick.current,...point.current,...extra}))
      if(['position','up','middle','scroll','cancel'].includes(op))pointer.sent(seq.current)
      return true
    } catch {
      if(op!=='cancel')fail('连接中断，已停止操作。请重新连接。')
      return false
    }
  }
  function detach() {
    cancel()
    display.leave()
    const prev=link.current
    link.current=undefined
    request.current?.abort()
    request.current=undefined
    if(video.current) video.current.srcObject=null
    tick.current=0
    tickAt.current=0
    frame.current=0
    return prev?.close()
  }
  function fail(message:string) {
    if(link.current)setInterrupted(true)
    void detach()
    setTyping(false)
    setState('idle')
    setError(message)
  }
  function resize() {
    if(!isPinching())cancel()
    const el=video.current, box=stage.current
    if(!el?.videoWidth || !box) return
    const fit=Math.min(box.clientWidth/el.videoWidth,box.clientHeight/el.videoHeight)
    setSize({width:el.videoWidth*fit,height:el.videoHeight*fit,
      viewWidth:box.clientWidth,viewHeight:box.clientHeight})
  }
  useEffect(()=>{
    const vv=window.visualViewport, root=viewport.current
    if(!vv||!root)return
    const fit=()=>{
      if(vv.scale!==1)return
      root.style.height=vv.height+'px'
      root.style.top=vv.offsetTop+'px'
      // Native fullscreen may force height:100% even with the soft keyboard up.
      const inset=Math.max(0,window.innerHeight-vv.height-vv.offsetTop)
      root.style.setProperty('--keyboard-inset',inset+'px')
    }
    fit()
    vv.addEventListener('resize',fit)
    vv.addEventListener('scroll',fit)
    return ()=>{
      vv.removeEventListener('resize',fit)
      vv.removeEventListener('scroll',fit)
    }
  },[])
  useEffect(()=>{
    const obs=new ResizeObserver(resize)
    obs.observe(stage.current!)
    function leave(){if(request.current)fail('手机已切到后台，远程连接已结束')}
    function hide(){if(document.hidden)leave();else setProbe(n=>n+1)}
    function lost(){
      setOnline(false)
      if(request.current)fail('上次连接已中断，请重新连接。')
    }
    function resume(){setOnline(navigator.onLine);setProbe(n=>n+1)}
    document.addEventListener('visibilitychange',hide)
    window.addEventListener('pagehide',leave)
    window.addEventListener('offline',lost)
    window.addEventListener('online',resume)
    window.addEventListener('blur',cancel)
    return ()=>{
      obs.disconnect()
      document.removeEventListener('visibilitychange',hide)
      window.removeEventListener('pagehide',leave)
      window.removeEventListener('offline',lost)
      window.removeEventListener('online',resume)
      window.removeEventListener('blur',cancel)
      void detach()
    }
  },[])

  async function join(pairOnly=false) {
    if(request.current || !navigator.onLine || document.hidden)return
    const secret=code.replace(/\s/g,'').toUpperCase()
    const ctrl=new AbortController()
    request.current=ctrl
    const {signal}=ctrl
    setState('connecting')
    setStageLabel(needsPause?'正在申请暂停…':'正在验证设备…')
    setMouse(true)
    setLocked(false)
    setCollapsed(false)
    setError('')
    setZoom(1)
    setDrag(false)
    setTyping(false)
    setPan(center)
    move(center)
    setNetwork('正在测速')
    const quality=new DesktopQuality()
    let connected=false, checking=false, currentProfile:VideoProfile|undefined
    const first=setTimeout(()=>fail(device?.turn?'连接超时，请尝试切换视频中继后重连':'连接超时。若在使用蜂窝网络，请在电脑端检查 TURN 视频中继配置'),25000)
    signal.addEventListener('abort',()=>clearTimeout(first))
    try {
      if(pairOnly){
        const next=await pairDevice(secret,signal)
        if(!signal.aborted){
          setCode('')
          setDevice(next)
          ctrl.abort()
          request.current=undefined
          setState('idle')
        }
        return
      }
      if(run && needsPause) {
        await requestPause(run.run_id,secret,signal)
        if(!signal.aborted) paused()
        return
      }
      await connectDesktop(secret,run,signal,current=>{
        link.current=current
        setStageLabel(relayOnly?'正在连接视频中继…':'正在建立视频连接…')
        const {pc,control}=current
        const el=video.current!
        let frameId=0, lastTime=0
        let interruptedAt=0, resumeAfter=0
        pc.ontrack=({track})=>{
          if(signal.aborted) return
          setStageLabel('正在接收首帧…')
          el.srcObject=new MediaStream([track])
          void el.play().catch(()=>{if(!signal.aborted)fail('无法播放桌面画面，请检查浏览器权限')})
          const rendered=()=>{
            if(signal.aborted) return
            frame.current=performance.now()
            frameId=el.requestVideoFrameCallback(rendered)
          }
          if(typeof el.requestVideoFrameCallback==='function') frameId=el.requestVideoFrameCallback(rendered)
        }
        pc.onconnectionstatechange=()=>{
          if(signal.aborted)return
          if(pc.connectionState==='disconnected' && connected){
            cancel()
            tickAt.current=0
            if(!interruptedAt)interruptedAt=performance.now()
            setState('stale')
          }else if(pc.connectionState==='connected' && interruptedAt){
            resumeAfter=performance.now()
          }else if(['failed','closed'].includes(pc.connectionState)){
            fail('连接中断，已停止操作。请确认电脑网络和授权状态后重连。')
          }
        }
        control.onclose=()=>{if(!signal.aborted)fail('电脑已结束连接，请检查设备绑定与网络状态')}
        control.onmessage=event=>{
          if(signal.aborted || pc.connectionState==='disconnected')return
          if(interruptedAt && (pc.connectionState!=='connected'||!resumeAfter))return
          const data=JSON.parse(event.data)
          tick.current=data.tick
          setKeyboard(!!data.keyboard)
          setShortcuts(!!data.shortcuts)
          setMiddle(!!data.middle)
          tickAt.current=performance.now()
          currentProfile=data.profile
          if(!frameId && el.currentTime!==lastTime && el.readyState>=2) {
            lastTime=el.currentTime
            frame.current=tickAt.current
          }
          if(interruptedAt && frame.current<=resumeAfter){tickAt.current=0;return}
          if(!fresh())return
          interruptedAt=resumeAfter=0
          if(!send('alive',{low:quality.profile!=='clear',profile:quality.profile}))return
          pointer.sync(data,!connected,gestures.busy())
          if(!connected) {
            clearTimeout(first)
            connected=true
            setCode('')
            resize()
          }
          setState('live')
          if(holding())send('hold')
        }
        const watchdog=setInterval(()=>{
          if(interruptedAt){
            if(performance.now()-interruptedAt>1700)fail('网络中断，已停止操作。请重新连接。')
            return
          }
          if(connected && !fresh()) {
            cancel()
            setState('stale')
            if(performance.now()-Math.min(tickAt.current,frame.current)>2500) fail('画面已过期，已断开连接')
          }
        },100)
        const monitor=setInterval(async()=>{
          if(!connected || signal.aborted || checking) return
          checking=true
          const stats=await pc.getStats().catch(()=>null)
          checking=false
          if(!stats || signal.aborted)return
          setNetwork(quality.measure(stats,control.bufferedAmount+current.motion.bufferedAmount,currentProfile))
        },1500)
        signal.addEventListener('abort',()=>{
          clearInterval(monitor)
          clearInterval(watchdog)
          if(frameId)el.cancelVideoFrameCallback(frameId)
        })
      },relayOnly)
    } catch(e:any) {
      if(!signal.aborted) fail(e.message||'无法连接电脑')
    }
  }

  async function finish(recheck:boolean) {
    if(recheck && (!live || !fresh()))return
    setState('ending')
    await detach()
    try {
      if(recheck && run) await checkRun(run)
      exit()
    } catch(e:any){setState('idle');setError(e.message)}
  }

  const assist=!!run?.assistance && !run.assistance.manual
  const onlyAssist=!!device && !device.direct && (device.pairing || !!binding) && !run?.assistance
  const unsupported=!globalThis.crypto?.subtle?'请用 HTTPS 连接码打开移动工作台，或使用手机应用进行授权。':
    !globalThis.RTCPeerConnection||!globalThis.indexedDB?'当前浏览器缺少视频连接或本地密钥存储能力，请更换浏览器。':''
  const ready=online && !unsupported && (!!binding || /^[A-HJ-NP-Z2-9]{20}$/.test(code.replace(/\s/g,'').toUpperCase()))
  return <div role="dialog" ref={viewport} aria-modal="true" aria-label="远程桌面" className="rf-remote" data-live={visible} data-expanded={visible&&expanded} data-typing={typing} data-assist={!!run} data-dock-top={pointer.dockTop}>
    <div className="rf-remote-head">
      <MonitorSmartphone size={20} className="text-blue-700"/>
      <div className="flex-1 min-w-0"><h2 className="text-sm font-semibold truncate">{host} · 主屏幕</h2>
        <p className="text-xs text-slate-500 truncate">{live?network:run?.workflow_name||'远程桌面'}</p></div>
      {visible && run && <button disabled={!live} className="af-btn-primary text-xs" onClick={()=>finish(true)}>{run.assistance?.retry?'交还并确认':'交还并复查'}</button>}
      <button aria-label="断开并关闭" disabled={state==='ending'} className="af-btn-ghost" onClick={()=>finish(false)}><X size={20}/></button>
    </div>
    <div className="rf-remote-body" data-view={visible}>
      <div className="rf-remote-stage" ref={stage} data-fit={zoom===1} {...handlers()}>
        <div className="rf-remote-picture" style={{width:size.width,height:size.height,
          transform:'translate3d('+((.5-origin.x)*size.width*zoom)+'px,'+((.5-origin.y)*size.height*zoom)+'px,0) scale('+zoom+')'}}>
          <video autoPlay playsInline muted ref={video} onResize={resize}/>
          <div ref={cursor} className="rf-remote-cursor" hidden={pointer.outside}
            style={{transform:'scale('+1/zoom+')'}}>
            <PointerArrow/>
            {visible&&showMouse&&<DesktopMouse gestures={gestures} enabled={enabled} middle={middle} precision={drag}/>}
          </div>
        </div>
        {enabled&&showMouse&&pointer.outside&&<button className="rf-find-mouse"
          onPointerDown={e=>e.stopPropagation()} onClick={()=>{cancel();setPan(point.current)}}>
          <Crosshair size={16}/>回到指针</button>}
        {enabled&&showMouse&&!expanded&&size.viewHeight-size.height*zoom>192&&
          <div className="rf-mouse-tip">{drag?'按住圆心精细拖动 · 松手释放':'滑动圆心移动鼠标 · 长按后拖动'}</div>}
        {state==='stale' && <div role="alert" className="absolute inset-0 grid place-items-center text-white bg-slate-900/70">画面已过期，暂停输入</div>}
      </div>
      {!visible ? <form className="rf-remote-auth" onSubmit={e=>{e.preventDefault();if(ready&&state==='idle'&&!(onlyAssist&&binding))void join(onlyAssist)}}>
        <div className="rf-remote-intro">
          <DeviceArt/>
          <h3>{assist?t('流程协助','Workflow assistance'):onlyAssist?t('绑定手机','Pair your phone'):t('主动控制电脑','Remote desktop')}</h3>
          <p>{needsPause?'「'+run.workflow_name+'」正在运行。申请后将在步骤边界暂停，等待接管。':
            run?.assistance?'处理「'+run.workflow_name+'」后，交还电脑并复查当前步骤。':t('授权后可查看和操作主屏幕，随时断开。','You can see and control the main display. Disconnect anytime.')}</p>
        </div>
        <div className="rf-auth-body">
        {binding ? <p className="rf-bound"><ShieldCheck size={17}/>本机已绑定 · {binding.slice(-6)} · {device?.direct?'可主动控制':'仅流程协助'}</p> :
        <>
          <div className="rf-auth-title"><strong>{t('首次授权','Pair this phone')}</strong>
            <button type="button" onClick={()=>{setScanning(true);setError('')}} disabled={state!=='idle'}><ScanLine size={17}/>{t('扫码填入','Scan code')}</button>
          </div>
          <p>{scanned?t('已识别授权码，请确认目标电脑。','Code scanned. Check the target PC.'):
            t('在电脑「连接手机」中生成配对码，扫码或输入。','Generate a code in Pair phone, then scan or enter it here.')}</p>
          <input className="rf-code-input" aria-label="一次性配对码" type="password" autoComplete="off" autoCapitalize="characters" spellCheck={false}
            placeholder={t('输入 20 位配对码','20-character code')} value={code} onChange={e=>{setCode(e.target.value.replace(/\s/g,'').toUpperCase());setScanned(false)}} disabled={state!=='idle'}/>
        </>}
        {device?.turn && !needsPause && <label className="flex items-center gap-2 mb-3 text-xs text-slate-600">
          <input type="checkbox" checked={relayOnly} disabled={state!=='idle'} onChange={e=>setRelayOnly(e.target.checked)}/>仅用视频中继连接
        </label>}
        {unsupported?<p className="rf-probe-failed py-3" role="alert">{unsupported}</p>:online&&probeFailed&&state==='idle'?
          <div role="status" className="rf-probe-failed">
            <span>{t('暂时无法获取电脑状态','PC status unavailable')}</span>
            <button type="button" onClick={()=>setProbe(n=>n+1)}>{t('重新检测','Retry')}</button>
          </div>:
          (!online||error) && <p role="alert" className="text-xs text-red-700 mb-3">{!online?'网络已断开，恢复网络后可重新连接。':error}</p>}
        {onlyAssist && binding ? <p className="text-sm">收到流程协助后，可从「待我协助」中接管。</p> :
        <button type="submit" className="rf-connect-btn" disabled={state!=='idle'||!ready}>{state==='idle'?(onlyAssist?'绑定手机':needsPause?'申请暂停流程':interrupted&&binding?'重新连接':t('连接电脑','Connect')):state==='ending'?'正在断开…':stageLabel}</button>}
        {!binding && !onlyAssist && state==='idle' && <button className="af-btn-ghost w-full text-sm" type="button" disabled={!ready} onClick={()=>void join(true)}>仅配对，暂不连接</button>}
        {binding && state==='idle' && <button className="af-btn-ghost w-full mt-2 text-xs" type="button" onClick={()=>{
          if(window.confirm('清除本机密钥后，需在电脑上撤销原绑定才能重新配对。确认清除？'))
            forgetDevice(binding).then(()=>setDevice(undefined)).catch(e=>setError(e.message))
        }}>清除本机密钥</button>}
        </div>
      </form> : null}
    </div>
    {visible&&<>
      {typing&&enabled&&keyboard ? <DesktopKeyboard field={field} shortcuts={shortcuts}
        send={send} close={()=>setTyping(false)}/> :
        locked ? <TouchLock unlock={()=>setLocked(false)}/> :
        expanded&&collapsed ?
          <button className="rf-dock-reveal" aria-label="显示工具栏" onClick={()=>setCollapsed(false)}><ChevronUp size={20}/></button> :
          <DesktopDock mouse={showMouse} keyboard={typing} expanded={expanded} zoom={zoom} landscape={display.landscape}
            extra={expanded?[{name:'断开连接',icon:PhoneOff,action:()=>void finish(false)}]:undefined}
            onChange={cancel} onMouse={()=>{setDrag(false);setMouse(v=>!v)}}
            onKeyboard={()=>{if(live)toggleKeyboard()}} onExpand={toggleFullscreen}
            onZoom={gestures.zoomTo}
            onRotate={()=>{fillScreen();void display.rotate()}}
            onLock={()=>{setDrag(false);setLocked(true)}}
            onCollapse={()=>{cancel();setCollapsed(true)}}/>}
      {display.notice&&<div role="status" className="rf-tool-notice">{display.notice}</div>}
    </>}
    {scanning && <QrScannerModal control onClose={()=>setScanning(false)} onDecoded={raw=>{
      setScanning(false)
      const value=readDesktopQr(raw)
      if(!value){setError('请扫描「生成配对码」后显示的桌面授权码。');return}
      setCode(value)
      setScanned(true)
      setError('')
    }}/>}
  </div>
}
