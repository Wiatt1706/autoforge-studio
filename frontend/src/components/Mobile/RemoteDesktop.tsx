import { useEffect, useRef, useState, type PointerEvent as Touch } from 'react'
import { ArrowDown, ArrowUp, Crosshair, Hand, Keyboard, MonitorSmartphone, MousePointer2, ScanLine, ShieldCheck, X, ZoomIn } from 'lucide-react'
import { QrScannerModal } from './QrScannerModal'
import { DeviceArt } from './DeviceArt'
import { DesktopQuality, type VideoProfile } from './desktopQuality'
import { readDesktopQr } from '../../utils/pairing'
import { t } from '../../locale'
import { checkRun, deviceState, pairDevice, forgetDevice, requestPause, connectDesktop, type DesktopLink } from '../../api/remote'
import type { ActiveRunInfo } from '../../types'
import './remote.css'

type Point = {x:number; y:number}
type Gesture = {id:number; from:Point; start:Point; mode:'direct'|'pan'|'position'|'drag'}
const clamp = (n:number)=>Math.min(1, Math.max(0,n))
const center = {x:.5,y:.5}
export function RemoteDesktop({host,run,exit,paused,initialCode}:{host:string; run?:ActiveRunInfo; exit:()=>void; paused:()=>void;initialCode?:string}) {
  const video = useRef<HTMLVideoElement>(null)
  const stage = useRef<HTMLDivElement>(null)
  const link = useRef<DesktopLink>()
  const request = useRef<AbortController>()
  const seq = useRef(0), gesture = useRef(0), tick = useRef(0), frame = useRef(0)
  const point = useRef<Point>(center)
  const active = useRef<Gesture>()
  const motionFrame=useRef(0), tickAt=useRef(0)
  const [online,setOnline]=useState(navigator.onLine)
  const [probe,setProbe]=useState(0)
  const [probeFailed,setProbeFailed]=useState(false)
  const [interrupted,setInterrupted]=useState(false)
  const cursor = useRef<HTMLSpanElement>(null), actual = useRef<HTMLSpanElement>(null)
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
  const [zoom,setZoom] = useState(1)
  const [pan,setPan] = useState(center)
  const [panning,setPanning] = useState(false)
  const [drag,setDrag] = useState(false)
  const [keyboard,setKeyboard] = useState(false)
  const [typing,setTyping] = useState(false)
  const [text,setText] = useState('')
  const [size,setSize] = useState({width:0,height:0})
  const [network,setNetwork] = useState('正在测速')
  const live = state === 'live'
  const visible = live || state === 'stale'

  function move(p:Point) {
    point.current=p
    if(cursor.current) {
      cursor.current.style.left=p.x*100+'%'
      cursor.current.style.top=p.y*100+'%'
    }
  }
  function fresh(){
    return !!frame.current && !!tickAt.current && performance.now()-Math.min(frame.current,tickAt.current)<=550
  }
  function send(op:string, extra:object={}) {
    const channel=op==='move'?link.current?.motion:link.current?.control
    if(channel?.readyState!=='open' || !tick.current) return false
    if(op==='move' && channel.bufferedAmount>1024) return false
    if(op!=='cancel' && !fresh()) return false
    try {
      channel.send(JSON.stringify({op,seq:++seq.current,gesture:gesture.current,tick:tick.current,...point.current,...extra}))
      return true
    } catch {
      if(op!=='cancel')fail('连接中断，已停止操作。请重新连接。')
      return false
    }
  }
  function clearMotion(){
    if(motionFrame.current)cancelAnimationFrame(motionFrame.current)
    motionFrame.current=0
  }
  function cancel() {
    clearMotion()
    if(active.current?.mode==='direct'||active.current?.mode==='drag')send('cancel')
    active.current=undefined
  }
  function detach() {
    cancel()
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
    setText('')
    setTyping(false)
    setState('idle')
    setError(message)
  }
  function resize() {
    cancel()
    const el=video.current, box=stage.current
    if(!el?.videoWidth || !box) return
    const fit=Math.min(box.clientWidth/el.videoWidth,box.clientHeight/el.videoHeight)
    box.style.setProperty('--natural-height',box.clientWidth*el.videoHeight/el.videoWidth+'px')
    setSize({width:el.videoWidth*fit,height:el.videoHeight*fit})
  }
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
    setError('')
    setZoom(1)
    setPanning(false)
    setDrag(false)
    setTyping(false)
    setText('')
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
        const {pc,control}=current
        const el=video.current!
        let frameId=0, lastTime=0
        pc.ontrack=({track})=>{
          if(signal.aborted) return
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
          if(!signal.aborted && ['failed','closed','disconnected'].includes(pc.connectionState))
            fail('连接中断，已停止操作。请确认电脑网络和授权状态后重连。')
        }
        control.onclose=()=>{if(!signal.aborted)fail('电脑已结束连接，请检查设备绑定与网络状态')}
        control.onmessage=event=>{
          if(signal.aborted) return
          const data=JSON.parse(event.data)
          tick.current=data.tick
          setKeyboard(!!data.keyboard)
          tickAt.current=performance.now()
          currentProfile=data.profile
          if(!frameId && el.currentTime!==lastTime && el.readyState>=2) {
            lastTime=el.currentTime
            frame.current=tickAt.current
          }
          if(!fresh())return
          if(!send('alive',{low:quality.profile!=='clear',profile:quality.profile}))return
          if(!connected) {
            clearTimeout(first)
            connected=true
            setCode('')
            resize()
          }
          setState('live')
          if(actual.current) {
            actual.current.style.left=data.x*100+'%'
            actual.current.style.top=data.y*100+'%'
          }
          if(active.current?.mode==='direct'||active.current?.mode==='drag') send('hold')
        }
        const watchdog=setInterval(()=>{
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

  function direct(e:Touch) {
    const r=video.current!.getBoundingClientRect()
    return {x:clamp((e.clientX-r.left)/r.width),y:clamp((e.clientY-r.top)/r.height)}
  }
  function down(e:Touch,mode:Gesture['mode']) {
    if(!live || !e.isPrimary || active.current || !fresh())return
    e.currentTarget.setPointerCapture(e.pointerId)
    if(mode==='direct')move(direct(e))
    active.current={id:e.pointerId,mode,from:mode==='pan'?pan:point.current,start:{x:e.clientX,y:e.clientY}}
    if(mode==='drag'||mode==='direct'){
      gesture.current++
      if(!send('down'))active.current=undefined
    }
  }
  function update(e:Touch,final=false) {
    const a=active.current
    if(!a || e.pointerId!==a.id)return
    if(!fresh()){cancel();return}
    const dx=e.clientX-a.start.x,dy=e.clientY-a.start.y
    if(a.mode==='pan') {
      setPan({x:clamp(a.from.x-dx/(size.width*(zoom-1))),y:clamp(a.from.y-dy/(size.height*(zoom-1)))})
    } else {
      const gain=(a.mode==='drag'?.36:1)/zoom
      move(a.mode==='direct'?direct(e):{x:clamp(a.from.x+dx*gain/size.width),y:clamp(a.from.y+dy*gain/size.height)})
      if(a.mode!=='position'){
        if(final){
          clearMotion()
          if(!send('up'))cancel()
        }else if(!motionFrame.current){
          motionFrame.current=requestAnimationFrame(()=>{
            motionFrame.current=0
            if(active.current===a)send('move')
          })
        }
      }
    }
    if(final)active.current=undefined
  }
  function handlers(mode:Gesture['mode']) {
    return {onPointerDown:(e:Touch)=>down(e,mode),onPointerMove:(e:Touch)=>update(e),
      onPointerUp:(e:Touch)=>update(e,true),onPointerCancel:cancel,onLostPointerCapture:cancel}
  }
  function click(right:boolean) {
    if(active.current)return
    gesture.current++
    if(send('down',{right})&&!send('up'))send('cancel')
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
  const ready=online && (!!binding || /^[A-HJ-NP-Z2-9]{20}$/.test(code.replace(/\s/g,'').toUpperCase()))
  return <div role="dialog" aria-modal="true" aria-label="远程桌面" className="rf-remote" data-live={visible}>
    <div className="rf-remote-head">
      <MonitorSmartphone size={20} className="text-blue-700"/>
      <div className="flex-1 min-w-0"><h2 className="text-sm font-semibold truncate">{host} · 主屏幕</h2>
        <p className="text-xs text-slate-500 truncate">{live?network:run?.workflow_name||'远程桌面'}</p></div>
      {visible && keyboard && <button disabled={!live} aria-label="键盘" aria-pressed={typing} className="rf-keyboard" onClick={()=>{cancel();setTyping(!typing)}}><Keyboard size={19}/></button>}
      {visible && run && <button disabled={!live} className="af-btn-primary text-xs" onClick={()=>finish(true)}>{run.assistance?.retry?'交还并确认':'交还并复查'}</button>}
      <button aria-label="断开并关闭" disabled={state==='ending'} className="af-btn-ghost" onClick={()=>finish(false)}><X size={20}/></button>
    </div>
    <div className="rf-remote-body" data-view={visible}>
      <div className="rf-remote-stage" ref={stage} data-fit={zoom===1}>
        <div className="rf-remote-picture" {...handlers(panning?'pan':'direct')} style={{...size,
          transformOrigin:pan.x*100+'% '+pan.y*100+'%',transform:'scale('+zoom+')'}}>
          <video autoPlay playsInline muted ref={video} onResize={resize}/>
          <span className="rf-remote-actual" ref={actual} style={{transform:'translate(-50%,-50%) scale('+1/zoom+')'}}/>
          <span className="rf-remote-cursor" ref={cursor} style={{transform:'translate(-50%,-50%) scale('+1/zoom+')'}}><Crosshair size={25}/></span>
        </div>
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
        {online&&probeFailed&&state==='idle'?
          <div role="status" className="rf-probe-failed">
            <span>{t('暂时无法获取电脑状态','PC status unavailable')}</span>
            <button type="button" onClick={()=>setProbe(n=>n+1)}>{t('重新检测','Retry')}</button>
          </div>:
          (!online||error) && <p role="alert" className="text-xs text-red-700 mb-3">{!online?'网络已断开，恢复网络后可重新连接。':error}</p>}
        {onlyAssist && binding ? <p className="text-sm">收到流程协助后，可从「待我协助」中接管。</p> :
        <button type="submit" className="rf-connect-btn" disabled={state!=='idle'||!ready}>{state==='idle'?(onlyAssist?'绑定手机':needsPause?'申请暂停流程':interrupted&&binding?'重新连接':t('连接电脑','Connect')):state==='ending'?'正在断开…':'正在验证连接…'}</button>}
        {!binding && !onlyAssist && state==='idle' && <button className="af-btn-ghost w-full text-sm" type="button" disabled={!ready} onClick={()=>void join(true)}>仅配对，暂不连接</button>}
        {binding && state==='idle' && <button className="af-btn-ghost w-full mt-2 text-xs" type="button" onClick={()=>{
          if(window.confirm('清除本机密钥后，需在电脑上撤销原绑定才能重新配对。确认清除？'))
            forgetDevice(binding).then(()=>setDevice(undefined)).catch(e=>setError(e.message))
        }}>清除本机密钥</button>}
        </div>
      </form> : <div className="rf-remote-tools">
        <div className="rf-remote-options">
          <button onClick={()=>{cancel();setPan(point.current);setPanning(false);setZoom(zoom===3?1:zoom+1)}}><ZoomIn size={16}/>{zoom}×</button>
          <button aria-pressed={panning} disabled={zoom===1} onClick={()=>setPanning(!panning)}><Hand size={16}/>平移</button>
          <button aria-pressed={drag} onClick={()=>{cancel();setDrag(!drag)}}><MousePointer2 size={16}/>精细拖动</button>
        </div>
        {typing && keyboard ? <div className="space-y-2">
          <form className="flex gap-2" onSubmit={e=>{
            e.preventDefault()
            if(!live)return
            for(const key of text)send('key',{key})
            setText('')
          }}>
            <input className="af-input min-w-0 flex-1" autoComplete="off" maxLength={64} value={text}
              placeholder="在电脑当前焦点输入" onChange={e=>setText(e.target.value)}/>
            <button className="af-btn-primary" disabled={!live || !text}>输入</button>
          </form>
          <div className="rf-remote-options">{['esc','tab','backspace','enter'].map((key,i)=>
            <button key={key} disabled={!live} onClick={()=>send('key',{key})}>{['Esc','Tab','退格','回车'][i]}</button>)}</div>
        </div> : <div className="rf-remote-pad" data-drag={drag} {...handlers(drag?'drag':'position')}>
          <Crosshair size={22}/><strong>{drag?'按住拖动，抬手释放':'滑动定位十字光标'}</strong>
          <span>{drag?'以低速微调落点':'也可直接触摸上方画面'}</span>
        </div>}
        <div className="rf-remote-options">
          <button disabled={!live} onClick={()=>click(false)}>左键</button>
          <button disabled={!live} onClick={()=>click(true)}>右键</button>
          <button disabled={!live} aria-label="向上滚动" onClick={()=>send('scroll',{amount:1})}><ArrowUp size={17}/></button>
          <button disabled={!live} aria-label="向下滚动" onClick={()=>send('scroll',{amount:-1})}><ArrowDown size={17}/></button>
        </div>
      </div>}
    </div>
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
