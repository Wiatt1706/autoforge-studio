import { useEffect, useRef, useState } from 'react'
import { flushSync } from 'react-dom'
import { ChevronUp, ClipboardCopy, Crosshair, LoaderCircle, LockKeyhole, MonitorSmartphone, PhoneOff, RefreshCw, ScanLine, ShieldCheck, X } from 'lucide-react'
import { DesktopDock, TouchLock } from './DesktopDock'
import { DesktopKeyboard } from './DesktopKeyboard'
import { DesktopMouse, PointerArrow } from './DesktopMouse'
import { useDesktopPointer } from './useDesktopPointer'
import { useDesktopText } from './useDesktopText'
import { useDesktopClipboard } from './useDesktopClipboard'
import { useDesktopForeground } from './useDesktopForeground'
import { useDesktopDisplay } from './useDesktopDisplay'
import { useDesktopGestures } from './useDesktopGestures'
import { QrScannerModal } from './QrScannerModal'
import { DeviceArt } from './DeviceArt'
import { DesktopQuality, type VideoProfile } from './desktopQuality'
import { readDesktopQr } from '../../utils/pairing'
import { drawTiles, type DesktopSample } from '../../api/desktopStream'
import { t } from '../../locale'
import { checkRun, deviceState, pairDevice, forgetDevice, requestPause, connectDesktop, transientRemoteError, type DesktopLink } from '../../api/remote'
import type { ActiveRunInfo } from '../../types'
import './remote.css'

const center = {x:.5,y:.5}
const retryDelays=[0,500,1200,2500,5000,8000,12000]
export function RemoteDesktop({host,run,exit,paused,initialCode,onPair}:{onPair:(raw:string)=>void;host:string; run?:ActiveRunInfo; exit:()=>void; paused:()=>void;initialCode?:string}) {
  const canvas=useRef<HTMLCanvasElement>(null)
  const [streaming,setStreaming]=useState(false)
  const quick=useRef(!run&&!initialCode)
  const video = useRef<HTMLVideoElement>(null)
  const viewport = useRef<HTMLDivElement>(null)
  const stage = useRef<HTMLDivElement>(null)
  const link = useRef<DesktopLink>()
  const request = useRef<AbortController>()
  const resumeId=useRef('')
  const attempts=useRef(0)
  const hadPicture=useRef(false)
  const unavailable=useRef(false)
  const preferStream=useRef(false)
  const seq = useRef(0), gesture = useRef(0), tick = useRef(0), frame = useRef(0)
  const tickAt=useRef(0)
  const freshness=useRef({frame:550,tick:550})
  const pcBusy=useRef(false)
  const [localBusy,setLocalBusy]=useState(false)
  const offlineAt=useRef(0)
  const display=useDesktopDisplay(viewport)
  const [mouse,setMouse]=useState(true)
  const [collapsed,setCollapsed]=useState(false)
  const [menu,setMenu]=useState(false)
  const [resting,setResting]=useState(false)
  const [mode,setMode]=useState<'auto'|'clear'|'economy'>(()=>{
    try{
      const value=localStorage.getItem('runfold_desktop_saver')
      return value==='1'?'economy':value==='clear'?'clear':'auto'
    }catch{return 'auto'}
  })
  // The connection callbacks live for the entire session.
  const preferences=useRef({resting,mode})
  preferences.current={resting,mode}
  const lastTouch=useRef(0)
  const activity=()=>{lastTouch.current=performance.now()}
  const [locked,setLocked]=useState(false)
  const field=useRef<HTMLInputElement>(null)
  const [stageLabel,setStageLabel]=useState('')
  const [online,setOnline]=useState(navigator.onLine)
  const [probe,setProbe]=useState(0)
  const probeRetries=useRef(0)
  const [probeFailed,setProbeFailed]=useState(false)
  const [interrupted,setInterrupted]=useState(false)
  const [state,setState] = useState<'idle'|'connecting'|'live'|'stale'|'waiting'|'recovering'|'resuming'|'ending'>('idle')
  const recovering=state==='recovering'||state==='resuming'
  const waiting=state==='waiting'
  const pausedView=recovering||waiting
  const [error,setError] = useState('')
  const [code,setCode] = useState(initialCode||'')
  const [scanning,setScanning]=useState(false)
  const [scanned,setScanned]=useState(!!initialCode)
  const [legacy,setLegacy]=useState(!!initialCode)
  const [device,setDevice] = useState<Awaited<ReturnType<typeof deviceState>>>()
  const binding = device?.known ? device.binding : ''
  const [relayOnly,setRelayOnly] = useState(false)
  const needsPause = !!run && !run.assistance
  const {foreground,active:foregroundRef}=useDesktopForeground(()=>{
    if(request.current)fail('手机已切到后台，请返回后重新连接',true)
  })
  useEffect(()=>{
    if(foreground)setOnline(navigator.onLine)
  },[foreground])
  useEffect(()=>{
    if(state!=='idle'||!online||!foreground) return
    const ctrl=new AbortController()
    setProbeFailed(false)
    // Enter during the tap on the desktop card, before waiting for the PC.
    if(quick.current&&!probeRetries.current)queueMicrotask(()=>{if(!ctrl.signal.aborted)void display.enter()})
    let retry:number
    function failed(transient:boolean){
      setProbeFailed(true)
      if(quick.current&&transient&&probeRetries.current<2){
        retry=window.setTimeout(()=>setProbe(n=>n+1),1500*2**probeRetries.current)
        probeRetries.current++
      }else{
        quick.current=false
        display.leave()
      }
    }
    const timer=setTimeout(()=>{ctrl.abort();failed(true)},12000)
    deviceState(ctrl.signal).then(d=>{
      if (!ctrl.signal.aborted&&foregroundRef.current) {
        setDevice(d)
        if(!d.known)setInterrupted(false)
        if(!d.turn)setRelayOnly(false)
        if(quick.current){
          quick.current=false
          if(d.known&&d.direct)void join(false,true)
          else display.leave()
        }
      }
    }).catch(e=>{if(!ctrl.signal.aborted)failed(transientRemoteError(e))})
      .finally(()=>clearTimeout(timer))
    return ()=>{clearTimeout(timer);clearTimeout(retry);ctrl.abort()}
  },[state,online,probe,foreground])
  useEffect(()=>{
    if(state!=='recovering'||!online||!foreground)return
    const timer=window.setTimeout(()=>{
      if(resumeId.current&&foregroundRef.current&&!request.current&&navigator.onLine){
        attempts.current++
        void join(false,true,true)
      }
    },retryDelays[attempts.current])
    return ()=>clearTimeout(timer)
  },[state,online,foreground])
  const [scale,setZoom] = useState<number|null>(1)
  const [pan,setPan] = useState(center)
  const [shortcuts,setShortcuts]=useState(false)
  const [middle,setMiddle]=useState(false)
  const [drag,setDrag] = useState(false)
  const [keyboard,setKeyboard] = useState(false)
  const [batchText,setBatchText]=useState(false)
  const [typing,setTyping] = useState(false)
  const [size,setSize] = useState({width:0,height:0,viewWidth:0,viewHeight:0})
  const [network,setNetwork] = useState('正在测速')
  const [usage,setUsage]=useState('')
  function showUsage(bytes:number){
    if(bytes>0)setUsage(bytes<1000000?Math.ceil(bytes/1000)+' KB':(bytes/1000000).toFixed(1)+' MB')
  }
  const live = state === 'live'
  const visible = live || state === 'stale' || recovering || waiting
  const text=useDesktopText((op,extra)=>send(op,extra)?seq.current:0)
  const clipboard=useDesktopClipboard(version=>send('clipboard',{version})?seq.current:0,display.explain)
  const cover=size.width&&size.height
    ? Math.min(5,Math.max(1,size.viewWidth/size.width,size.viewHeight/size.height)):1
  const zoom=scale??cover
  const enabled=live&&!locked&&!localBusy&&!text.sending
  const showMouse=mouse&&!typing&&!locked
  // Leave room beyond all four desktop edges for the unscaled mouse.
  // Only the view may overscroll. Input coordinates remain in [0, 1].
  const bound=(v:number,view:number,fit:number)=>{
    if(!fit)return .5
    const over=Math.max(0,view/2-8)/(fit*zoom)
    return Math.max(-over,Math.min(1+over,v))
  }
  const origin={x:bound(pan.x,size.viewWidth,size.width),y:bound(pan.y,size.viewHeight,size.height)}
  const pointer=useDesktopPointer({...size,origin,zoom,dock:!collapsed&&!typing&&!resting,assist:!!run,mouse:showMouse})
  const {point,cursor,move}=pointer
  const gestures=useDesktopGestures({
    middleClick,assist:!!run,canView:visible&&!waiting&&!recovering&&!locked&&!resting,togglePrecision:()=>setDrag(v=>!v),
    live:enabled&&!resting,aimOnly:showMouse,zoom,pan:origin,pinCursor:showMouse&&!pointer.outside,precision:drag,...size,point:()=>point.current,fresh,move,send,
    press(right=false){gesture.current++;return send('down',{right})},
    view(z,p){if(z!==zoom)setZoom(z);setPan(p)},
  })
  const {handlers,cancel,holding,isPinching}=gestures

  useEffect(()=>{
    if(!live||typing||menu||locked||clipboard.retry){setResting(false);return}
    activity()
    const timer=window.setInterval(()=>{
      if(!gestures.busy() && performance.now()-lastTouch.current>=5000)setResting(true)
    },250)
    return ()=>clearInterval(timer)
  },[live,typing,menu,locked,clipboard.retry])

  function chooseMode(next:typeof mode){
    const value=next
    setMode(value)
    try{localStorage.setItem('runfold_desktop_saver',value==='economy'?'1':value)}catch{/* Session only */}
    display.explain(value==='auto'?'已恢复自动画质':value==='clear'?'文字优先 · 弱网下帧率可能降低':'已开启省流模式')
  }

  function toggleKeyboard(){
    if(!keyboard){display.explain('电脑未授权键盘输入，请断开后在电脑「连接手机」中开启');return}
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
  function middleClick(){
    if(!enabled||!middle||!fresh())return
    gesture.current++
    send('middle')
  }
  useEffect(()=>{
    if(!visible)setTyping(false)
  },[visible])

  function markStale(){
    // A second interruption must not uncover the pre-lock desktop.
    setState(current=>current==='waiting'?'waiting':'stale')
  }
  function fresh(){
    const now=performance.now()
    return foregroundRef.current && navigator.onLine && !document.hidden && !unavailable.current && !offlineAt.current && !!frame.current && !!tickAt.current &&
      now-frame.current<=freshness.current.frame && now-tickAt.current<=freshness.current.tick
  }
  function send(op:string, extra:object={}) {
    const motion=op==='move'||op==='hover'
    const current=link.current
    const cancelOp=op==='cancel'||op==='cancel_text'
    const waitingHeartbeat=op==='alive'&&unavailable.current&&foregroundRef.current&&!document.hidden&&navigator.onLine
    if(!current || !tick.current || (!cancelOp && !waitingHeartbeat && !fresh()))return false
    if(!cancelOp&&op!=='alive'&&(pcBusy.current||text.busy()))return false
    const data={op,seq:++seq.current,gesture:gesture.current,tick:tick.current,...point.current,...extra}
    try {
      if(current.kind==='stream'){
        if(!current.send(data))return false
      }else{
        const channel=motion?current.motion:current.control
        if(channel.readyState!=='open'||(motion && channel.bufferedAmount>1024))return false
        channel.send(JSON.stringify(data))
      }
      return true
    } catch {
      if(!cancelOp)fail('连接中断，已停止操作。请重新连接。',true)
      return false
    }
  }
  function detach(keepView=false) {
    cancel()
    text.disconnect()
    clipboard.pause(!keepView)
    pcBusy.current=false
    setLocalBusy(false)
    if(!keepView){
      resumeId.current=''
      hadPicture.current=false
      display.leave()
    }
    const prev=link.current
    link.current=undefined
    request.current?.abort()
    request.current=undefined
    const el=video.current, target=canvas.current
    if(target){
      if(!keepView||!foregroundRef.current||unavailable.current)target.width=0
      else if(prev?.kind==='rtc'&&el&&el.readyState>=2){
        // Freeze one local frame only for foreground network recovery.
        target.width=el.videoWidth
        target.height=el.videoHeight
        target.getContext('2d',{alpha:false})?.drawImage(el,0,0)
        setStreaming(true)
      }
    }
    if(el)el.srcObject=null
    unavailable.current=false
    offlineAt.current=0
    tick.current=0
    tickAt.current=0
    frame.current=0
    return prev?.close()
  }
  function fail(message:string,recover=false) {
    if(link.current)setInterrupted(true)
    const retry=recover&&!!resumeId.current&&attempts.current<retryDelays.length
    if(retry&&(link.current?.kind==='stream'||!hadPicture.current))preferStream.current=true
    void detach(retry)
    setTyping(false)
    setMenu(false)
    setResting(false)
    setState(retry?'recovering':'idle')
    setError(message)
  }
  function resize() {
    const box=stage.current
    const compat=link.current?.kind==='stream'
    const width=compat?canvas.current?.width:video.current?.videoWidth
    const height=compat?canvas.current?.height:video.current?.videoHeight
    if(!width || !height || !box)return
    const fit=Math.min(box.clientWidth/width,box.clientHeight/height)
    const next={width:width*fit,height:height*fit,viewWidth:box.clientWidth,viewHeight:box.clientHeight}
    // Encoding changes can round an edge by one pixel. Keep the original
    // projection and the active gesture unless the actual viewport moves.
    setSize(old=>old.viewWidth===next.viewWidth&&old.viewHeight===next.viewHeight&&
      Math.abs(old.width-next.width)<1.5&&Math.abs(old.height-next.height)<1.5?old:next)
  }
  useEffect(()=>{
    const vv=window.visualViewport, root=viewport.current
    if(!vv||!root)return
    const fit=()=>{
      if(vv.scale!==1)return
      root.style.height=vv.height+'px'
      root.style.setProperty('--visible-height',vv.height+'px')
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
    const obs=new ResizeObserver(()=>{if(!isPinching())cancel();resize()})
    obs.observe(stage.current!)
    function lost(){
      setOnline(false)
      if(!request.current)return
      if(!link.current||!tick.current){fail('网络已断开，请在恢复后重新连接',true);return}
      gestures.suspend()
      text.setRealtime(false)
      clipboard.pause()
      if(!offlineAt.current)offlineAt.current=performance.now()
      markStale()
    }
    function resume(){
      if(offlineAt.current)frame.current=0
      setOnline(navigator.onLine)
      setProbe(n=>n+1)
    }
    window.addEventListener('offline',lost)
    window.addEventListener('online',resume)
    window.addEventListener('blur',cancel)
    return ()=>{
      obs.disconnect()
      window.removeEventListener('offline',lost)
      window.removeEventListener('online',resume)
      window.removeEventListener('blur',cancel)
      void detach()
    }
  },[])

  async function join(pairOnly=false,alreadyExpanded=false,resuming=false) {
    if(request.current || !navigator.onLine || document.hidden || !foregroundRef.current)return
    quick.current=false
    if(!pairOnly&&!needsPause&&!alreadyExpanded)void display.enter()
    const secret=resuming?'':code.replace(/\s/g,'').toUpperCase()
    const ctrl=new AbortController()
    request.current=ctrl
    const {signal}=ctrl
    setState(resuming?'resuming':'connecting')
    setStageLabel(needsPause?'正在申请暂停…':'正在验证设备…')
    if(!resuming){
      attempts.current=0
      preferStream.current=false
      setMouse(true)
      setLocked(false)
      setCollapsed(false)
      setZoom(null)
      setPan(center)
      move(center)
    }
    setMenu(false)
    setError('')
    setDrag(false)
    setTyping(false)
    setUsage('')
    setNetwork('正在测速')
    const quality=new DesktopQuality()
    let connected=false, checking=false, currentProfile:VideoProfile|undefined
    const first=setTimeout(()=>fail('连接超时，请检查电脑是否在线或重新扫描最新地址',true),35000)
    signal.addEventListener('abort',()=>clearTimeout(first))
    try {
      if(pairOnly){
        await pairDevice(secret,signal)
        const next=await deviceState(signal)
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
      let interruptedAt=0,resumeAfter=0,routeLostAt=0,switching=false
      const watchdog=setInterval(()=>{
        if(!connected)return
        const now=performance.now()
        if(unavailable.current&&!offlineAt.current&&!interruptedAt&&now-tickAt.current<1800)return
        if(holding()&&now-Math.min(frame.current,tickAt.current)>550)cancel()
        if(offlineAt.current||interruptedAt||!fresh()){
          gestures.suspend()
          text.setRealtime(false)
          markStale()
          const silence=now-(offlineAt.current||interruptedAt||(unavailable.current?tickAt.current:Math.min(tickAt.current,frame.current)))
          if(silence>8500)fail('长时间未收到画面，已停止控制。请重新连接。',true)
          // A closed data channel cannot recover. Give the last heartbeat
          // time to expire on the PC before claiming the signed fallback.
          else if((routeLostAt ? now-routeLostAt>1500 : silence>4300)&&navigator.onLine&&!document.hidden)fallback(true)
        }
      },100)
      signal.addEventListener('abort',()=>clearInterval(watchdog),{once:true})
      function sample(data:DesktopSample){
        if(signal.aborted||!foregroundRef.current||!navigator.onLine||document.hidden)return
        if(offlineAt.current){
          if(!data.unavailable&&frame.current<=offlineAt.current)return
          offlineAt.current=0
        }
        tick.current=data.tick
        tickAt.current=performance.now()
        if(data.unavailable){
          if(!unavailable.current){
            unavailable.current=true
            frame.current=0
            cancel()
            text.disconnect()
            clipboard.pause()
            setTyping(false)
            setResting(false)
            setMenu(false)
          }
          interruptedAt=resumeAfter=0
          if(send('alive',{idle:true,profile:'balanced'})){
            clearTimeout(first)
            attempts.current=0
            connected=true
            setCode('')
            setState('waiting')
          }
          return
        }
        if(unavailable.current){
          unavailable.current=false
          // RTC video and control arrive independently. Wait for a rendered
          // video frame after the desktop reports it can capture again.
          if(link.current?.kind==='rtc'){
            interruptedAt=resumeAfter=tickAt.current
            frame.current=0
            return
          }
        }
        const limit=Math.max(550,Math.min(950,data.frame_ms||550))
        freshness.current={frame:limit,tick:link.current?.kind==='stream'?limit:550}
        text.ack(data.text_ack)
        if(pcBusy.current!==!!data.local_busy){
          pcBusy.current=!!data.local_busy
          setLocalBusy(pcBusy.current)
          if(pcBusy.current){cancel();text.setRealtime(false)}
        }
        if(interruptedAt && frame.current<=resumeAfter){tickAt.current=0;return}
        if(!fresh())return
        interruptedAt=resumeAfter=0
        const {resting:idle,mode}=preferences.current
        const profile=mode==='auto'?quality.profile:mode
        if(!send('alive',{low:profile!=='clear',profile,idle,auto:mode==='auto',local_pointer:!!data.local_pointer}))return
        setKeyboard(!!data.keyboard)
        setBatchText(!!data.batch_text)
        setShortcuts(!!data.shortcuts)
        setMiddle(!!data.middle)
        currentProfile=data.profile
        if(!hadPicture.current){
          hadPicture.current=true
          pointer.seed(data)
          setPan(point.current)
        }
        if(!connected){
          clearTimeout(first)
          attempts.current=0
          connected=true
          setCode('')
          resize()
        }
        clipboard.sample(data,pcBusy.current||holding()||text.busy())
        setState('live')
        if(holding())send('hold')
      }
      function fallback(stalled=false){
        const current=link.current
        if(signal.aborted||switching||(connected&&!stalled)||current?.kind!=='rtc'||!current.fallback)return false
        const upgrade=current.fallback
        current.fallback=undefined
        switching=true
        text.setRealtime(false)
        // Keep the original stall deadline while the HTTPS handshake is
        // in flight. Clearing tickAt alone would measure from page load.
        if(connected&&!interruptedAt)interruptedAt=unavailable.current?tickAt.current:Math.min(tickAt.current,frame.current)
        cancel()
        tickAt.current=0
        if(connected)markStale()
        void upgrade().catch(e=>{if(!signal.aborted)fail(e.message||'兼容通道连接失败',transientRemoteError(e))})
        return true
      }
      await connectDesktop(secret,run,signal,current=>{
        if(signal.aborted)return
        link.current=current
        resumeId.current=current.resumeId
        const el=video.current!
        if(current.kind==='stream'){
          setStageLabel('正在连接加密兼容通道…')
          // Keep the last video frame visible until a decoded replacement
          // can be presented. Inputs remain paused while the route changes.
          const target=canvas.current!
          const ctx=target.getContext('2d',{alpha:false})!
          let lastReport=0, presented=false
          void current.start((image,data,network,bytes)=>{
            if(signal.aborted||link.current!==current)return
            if(image&&data.tiles){
              drawTiles(ctx,image,data.tiles)
            }else if(image&&data.patch){
              ctx.drawImage(image,data.patch[0],data.patch[1])
            }else if(image){
              if(target.width!==image.width||target.height!==image.height){
                target.width=image.width
                target.height=image.height
                resize()
              }
              ctx.drawImage(image,0,0)
              if(!presented){
                presented=true
                setStreaming(true)
                el.srcObject=null
              }
            }
            if(data.unavailable){
              sample(data)
              return
            }
            frame.current=performance.now()
            if(!lastReport||frame.current-lastReport>=750){
              lastReport=frame.current
              setNetwork(network)
              showUsage(quality.bytes+bytes)
            }
            sample(data)
          },(message,recover)=>{if(!signal.aborted&&link.current===current)fail(message,recover)})
          return
        }
        setStageLabel(relayOnly?'正在连接视频中继…':'正在建立视频连接…')
        const {pc,control,motion}=current
        if(!current.local)quality.profile='balanced'
        let frameId=0, lastTime=0
        const active=()=>!signal.aborted&&!switching&&!routeLostAt&&link.current===current
        const routeLost=()=>{
          if(!active())return
          if(!connected&&fallback())return
          if(!connected||!current.fallback){
            fail('视频连接已中断，请检查网络后重新连接',true)
            return
          }
          routeLostAt=performance.now()
          if(!interruptedAt)interruptedAt=routeLostAt
          tickAt.current=0
          cancel()
          markStale()
        }
        pc.ontrack=({track,receiver})=>{
          if(!active())return
          // Prefer a recent desktop frame over smoothing out playback.
          try{if('jitterBufferTarget' in receiver)receiver.jitterBufferTarget=0}catch{/* Older WebViews */}
          setStageLabel('正在接收首帧…')
          el.srcObject=new MediaStream([track])
          void el.play().catch(()=>{if(active()&&!fallback())fail('无法播放桌面画面，请检查浏览器权限')})
          const rendered=()=>{
            if(!active())return
            if(!frame.current)setStreaming(false)
            frame.current=performance.now()
            frameId=el.requestVideoFrameCallback(rendered)
          }
          if(typeof el.requestVideoFrameCallback==='function') frameId=el.requestVideoFrameCallback(rendered)
        }
        pc.onconnectionstatechange=()=>{
          if(!active())return
          if(pc.connectionState==='disconnected' && connected){
            gestures.suspend()
            text.setRealtime(false)
            tickAt.current=0
            resumeAfter=0
            if(!interruptedAt)interruptedAt=performance.now()
            markStale()
          }else if(pc.connectionState==='connected' && interruptedAt){
            resumeAfter=performance.now()
          }else if(['failed','closed'].includes(pc.connectionState)){
            routeLost()
          }
        }
        control.onclose=motion.onclose=routeLost
        control.onmessage=event=>{
          if(!active()||pc.connectionState==='disconnected')return
          if(interruptedAt && (pc.connectionState!=='connected'||!resumeAfter))return
          if(!frameId && el.currentTime!==lastTime && el.readyState>=2){
            if(!frame.current)setStreaming(false)
            lastTime=el.currentTime
            frame.current=performance.now()
          }
          sample(JSON.parse(event.data))
        }
        const monitor=setInterval(async()=>{
          if(!connected || unavailable.current || !active() || checking || preferences.current.resting) return
          checking=true
          const stats=await pc.getStats().catch(()=>null)
          checking=false
          if(!stats || !active())return
          setNetwork(quality.measure(stats,control.bufferedAmount+current.motion.bufferedAmount,currentProfile))
          showUsage(quality.bytes)
        },1500)
        signal.addEventListener('abort',()=>{
          clearInterval(monitor)
          if(frameId)el.cancelVideoFrameCallback(frameId)
        })
      },relayOnly,resuming?resumeId.current:'',preferStream.current)
      if(link.current?.kind==='rtc'&&link.current.fallback&&!signal.aborted){
        const timer=setTimeout(fallback,5500)
        signal.addEventListener('abort',()=>clearTimeout(timer),{once:true})
      }
    } catch(e:any) {
      if(!signal.aborted)fail(e.message||'无法连接电脑',transientRemoteError(e))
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
    !globalThis.indexedDB?'当前浏览器缺少视频连接或本地密钥存储能力，请更换浏览器。':''
  const ready=online && !unsupported && (!!binding || /^[A-HJ-NP-Z2-9]{20}$/.test(code.replace(/\s/g,'').toUpperCase()))
  return <div role="dialog" ref={viewport} aria-modal="true" aria-label="远程桌面" className="rf-remote"
    data-resting={resting} onPointerDownCapture={activity} onPointerUpCapture={activity}
    onPointerCancelCapture={activity} onKeyDownCapture={activity} data-live={visible} data-expanded={visible} data-typing={typing} data-assist={!!run} data-dock-top={pointer.dockTop}>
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
          <video autoPlay playsInline muted ref={video} onResize={resize} hidden={streaming}/>
          <canvas ref={canvas} hidden={!streaming}/>
        </div>
        <div ref={cursor} className="rf-remote-cursor" hidden={pointer.outside||pausedView}>
          <PointerArrow/>
          {visible&&!pausedView&&showMouse&&!resting&&<DesktopMouse gestures={gestures} enabled={enabled} middle={middle} precision={drag}/>}
        </div>
        {enabled&&showMouse&&!resting&&pointer.outside&&<button className="rf-find-mouse"
          onPointerDown={e=>e.stopPropagation()} onClick={()=>{cancel();setPan(point.current)}}>
          <Crosshair size={16}/>回到指针</button>}
        {pausedView?<div className="rf-remote-wait" data-private={waiting||!foreground} role="status">
          {waiting?<LockKeyhole size={28}/>:<LoaderCircle className="animate-spin" size={28}/>}
          <strong>{waiting?'电脑已锁屏或桌面暂不可用':!online?'等待网络恢复':'正在恢复连接…'}</strong>
          <span>{waiting?'请在电脑上解锁或完成系统确认，画面将自动恢复':'已暂停输入，连接后将回到原视图'}</span>
          <button type="button" onClick={()=>void finish(false)}><PhoneOff size={16}/>断开连接</button>
        </div>:state==='stale' ? <div role="alert" className="rf-stale">画面已过期，暂停输入</div>:
          localBusy&&<div role="status" className="rf-stale">电脑端正在操作，稍后恢复手机控制</div>}
      </div>
      {!visible ? <form className="rf-remote-auth" onSubmit={e=>{e.preventDefault();if(ready&&state==='idle'&&!(onlyAssist&&binding))void join(onlyAssist)}}>
        <div className="rf-remote-intro">
          <DeviceArt/>
          <h3>{assist?t('流程协助','Workflow assistance'):onlyAssist?t('绑定手机','Pair your phone'):t('主动控制电脑','Remote desktop')}</h3>
          <p>{needsPause?'「'+run.workflow_name+'」正在运行。申请后将在步骤边界暂停，等待接管。':
            run?.assistance?'处理「'+run.workflow_name+'」后，交还电脑并复查当前步骤。':t('授权后可查看和操作主屏幕，随时断开。','You can see and control the main display. Disconnect anytime.')}</p>
        </div>
        <div className="rf-auth-body">
        {quick.current && !probeFailed && online ? <p role="status" className="rf-bound">正在验证设备…</p> :
         binding ? <p className="rf-bound"><ShieldCheck size={17}/>本机已绑定 · {binding.slice(-6)} · {device?.direct?'可主动控制':'仅流程协助'}</p> :
        <>
          <div className="rf-auth-title"><strong>{t('首次授权','Pair this phone')}</strong>
            <button type="button" onClick={()=>{setScanning(true);setError('')}} disabled={state!=='idle'}><ScanLine size={17}/>{t('扫码填入','Scan code')}</button>
          </div>
          {legacy?<><p>{scanned?t('已识别授权码，请确认目标电脑。','Code scanned. Check the target PC.'):
            t('仅用于旧版电脑提供的授权码。','For codes from older desktop apps.')}</p>
          <input className="rf-code-input" aria-label="一次性配对码" type="password" autoComplete="off" autoCapitalize="characters" spellCheck={false}
            placeholder={t('输入 20 位配对码','20-character code')} value={code} onChange={e=>{setCode(e.target.value.replace(/\s/g,'').toUpperCase());setScanned(false)}} disabled={state!=='idle'}/></>:
          <><p>在电脑「连接手机」生成二维码。扫码一次，即可保存授权。</p>
            <button className="rf-legacy" type="button" onClick={()=>setLegacy(true)}>使用旧版配对码</button></>}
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
        {!binding&&!legacy ? null : onlyAssist && binding ? <p className="text-sm">收到流程协助后，可从「待我协助」中接管。</p> :
        <button type="submit" className="rf-connect-btn" disabled={state!=='idle'||!ready}>{state==='idle'?(onlyAssist?'绑定手机':needsPause?'申请暂停流程':interrupted&&binding?'重新连接':t('连接电脑','Connect')):state==='ending'?'正在断开…':stageLabel}</button>}
        {!binding && legacy && !onlyAssist && state==='idle' && <button className="af-btn-ghost w-full text-sm" type="button" disabled={!ready} onClick={()=>void join(true)}>仅配对，暂不连接</button>}
        {binding && state==='idle' && <button className="af-btn-ghost w-full mt-2 text-xs" type="button" onClick={()=>{
          if(window.confirm('清除本机密钥后，需在电脑上撤销原绑定才能重新配对。确认清除？'))
            forgetDevice(binding).then(()=>setDevice(undefined)).catch(e=>setError(e.message))
        }}>清除本机密钥</button>}
        </div>
      </form> : null}
    </div>
    {visible&&!pausedView&&<>
      {resting ? <button type="button" aria-label="轻触恢复工具" className="rf-wake"
        onClick={()=>{activity();if(pointer.outside)setPan(point.current);setResting(false)}}>
        {pointer.outside&&<span><Crosshair size={15}/>找回指针</span>}
      </button> :
        typing&&!locked&&keyboard ? <DesktopKeyboard field={field} batchText={batchText} shortcuts={shortcuts}
          send={send} ready={live&&!localBusy} text={text} close={()=>{text.close();setTyping(false)}}/> :
        locked ? <TouchLock unlock={()=>setLocked(false)}/> :
        collapsed ?
          <button className="rf-dock-reveal" aria-label="显示工具栏" onClick={()=>setCollapsed(false)}><ChevronUp size={20}/></button> :
          <DesktopDock usage={usage} open={menu} setOpen={setMenu} mode={mode} onMode={chooseMode} mouse={showMouse} keyboard={typing} network={network} zoom={zoom} landscape={display.landscape}
            extra={[
              {name:'复制到手机',icon:ClipboardCopy,disabled:!live,action:()=>clipboard.allowed?clipboard.request():
                display.explain('请在电脑「连接手机」中开启「读取电脑剪贴板」，旧版电脑需先更新')},
              ...(clipboard.allowed?[{name:'同步剪贴板',icon:RefreshCw,action:clipboard.toggle,selected:clipboard.sync,disabled:!live}]:[]),
              {name:'断开连接',icon:PhoneOff,action:()=>void finish(false)},
            ]}
            onChange={cancel} onMouse={()=>{setDrag(false);setMouse(v=>!v);display.explain(mouse?'直接触控 · 轻点画面单击':'轻点画面定位，点鼠标圆心单击')}}
            onKeyboard={()=>{if(live)toggleKeyboard()}} onFill={fillScreen}
            onZoom={gestures.zoomTo} onFit={()=>{setZoom(1);setPan(center)}}
            onRotate={()=>{fillScreen();void display.rotate()}}
            onLock={()=>{setDrag(false);setLocked(true)}}
            onCollapse={()=>{cancel();setCollapsed(true)}}/>}
      {live&&clipboard.retry?<div className="rf-tool-notice rf-clipboard-confirm">
        <button type="button" onClick={()=>void clipboard.copy()}>点此写入手机剪贴板</button>
        <button type="button" aria-label="取消复制" onClick={clipboard.clear}><X size={16}/></button>
      </div>:display.notice&&<div role="status" className="rf-tool-notice">{display.notice}</div>}
    </>}
    {scanning && <QrScannerModal control onPaste={()=>{setScanning(false);setLegacy(true)}} onClose={()=>setScanning(false)} onDecoded={raw=>{
      setScanning(false)
      const value=readDesktopQr(raw)
      if(!value){onPair(raw);return}
      setLegacy(true)
      setCode(value)
      setScanned(true)
      setError('')
    }}/>}
  </div>
}
