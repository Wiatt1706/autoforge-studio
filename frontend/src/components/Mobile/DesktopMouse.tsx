import { ChevronDown, ChevronUp, Crosshair, MousePointer2, Move } from 'lucide-react'
import type { ClickPulse, useDesktopGestures } from './useDesktopGestures'

// Ergonomic floating handle anchored below-right of the pointer tip so the
// user's thumb never blocks the click hotspot. Moving/aiming stays free even
// under network lag, while remote-action keys reflect link health honestly.
type Props = {
  gestures:ReturnType<typeof useDesktopGestures>
  enabled:boolean
  netState:'live'|'stale'|'busy'
  syncPending:boolean
  handedness:'right'|'left'
  middle:boolean
  precision:boolean
}

export function PointerArrow({pulse,netState='live',syncPending=false}:{
  pulse?:ClickPulse|null
  netState?:'live'|'stale'|'busy'
  syncPending?:boolean
}){
  return <>
    {pulse&&<span key={pulse.id} className={'rf-click-ripple rf-click-'+pulse.kind} aria-hidden="true"/>}
    {syncPending&&<span className="rf-pending-dot" aria-hidden="true"/>}
    <svg className="rf-pointer-arrow" data-net={netState} aria-hidden="true" width="16" height="20" preserveAspectRatio="xMinYMin meet" viewBox="0 0 25 31">
      <path d="M0 0 L22 16.5 L12.4 17.6 L18 28 L12.8 30.3 L7.7 19.5 L.6 26 Z"
        fill={netState==='live'?'#0f1c38':'#78350f'} stroke="white" strokeWidth="2.4" strokeLinejoin="round"/>
    </svg>
  </>
}

export function DesktopMouse({gestures,enabled,netState,syncPending,handedness,middle,precision}:Props) {
  const {hint,arming,blockedPart,wheelHud,wheelEl,activate}=gestures
  const wheelActive=wheelHud.active
  const scrollBadge=wheelActive&&(wheelHud.dir!==0||wheelHud.waiting)
    ? wheelHud.waiting ? '同步画面'
      : wheelHud.autoHold ? (wheelHud.dir>0?'持续上滚':'持续下滚')
      : wheelHud.coasting ? (wheelHud.dir>0?'惯性上滑':'惯性下滑')
      : wheelHud.dir>0 ? '向上滚屏' : '向下滚屏'
    : !enabled&&syncPending ? '已预瞄 · 等待同步'
    : ''
  return <div className="rf-mouse-shell" role="group" aria-label="悬浮鼠标"
    data-action={hint} data-precision={precision} data-scrolling={wheelActive}
    data-net={netState} data-pending={syncPending} data-hand={handedness}
    data-wheel-dir={wheelHud.dir} data-wheel-waiting={wheelHud.waiting}
    data-arming={arming||undefined}>
    <button type="button" className="rf-orbit-key rf-fine" data-part="fine"
      aria-label="精细拖动" aria-pressed={precision} title="精细拖动"
      onClick={e=>{if(!e.detail)activate('fine')}}><Crosshair size={14}/></button>
    {(['left','right'] as const).map(part=>
      <button key={part} type="button" className={'rf-arc rf-'+part} data-part={part}
        aria-disabled={!enabled} data-blocked={blockedPart===part||undefined}
        aria-label={part==='left'?'左键':'右键'}
        onClick={e=>{if(!e.detail)activate(part)}}>
        <svg viewBox="0 0 46 98" aria-hidden="true">
          <path d="M29 17 Q5 49 29 81" fill="none" stroke="currentColor" strokeWidth="30" strokeLinecap="round"/>
        </svg>
        <span>{part==='left'?'左':'右'}</span>
      </button>)}
    <button type="button" className="rf-remote-pad" data-part="pad"
      data-blocked={blockedPart==='pad'||undefined}
      aria-label="移动鼠标" title="滑动移动，轻点单击，长按拖动"
      onClick={e=>{if(!e.detail)activate('pad')}}>
      {arming==='pad'&&<svg className="rf-hold-ring" viewBox="0 0 44 44" aria-hidden="true">
        <circle cx="22" cy="22" r="19"/>
      </svg>}
      {hint==='hold'||hint==='fine'?<MousePointer2 size={17}/>:precision?<Crosshair size={16}/>:<Move size={17}/>}
    </button>
    <button ref={wheelEl} type="button" className="rf-orbit-key rf-wheel" data-part="wheel"
      aria-disabled={!enabled} data-blocked={blockedPart==='wheel'||undefined}
      aria-label={middle?'中键':'滚轮'} title={middle?'上下滑动或拉住持续滚屏，轻点中键':'上下滑动或拉住持续滚屏'}
      data-auto={wheelHud.autoHold} data-coasting={wheelHud.coasting} data-level={wheelHud.level}
      onClick={e=>{if(!e.detail)activate('wheel')}}>
      <span className="rf-wheel-rail" aria-hidden="true">
        <ChevronUp size={11} className="rf-wheel-arrow rf-up"/>
        <span className="rf-wheel-drum"><i/></span>
        <ChevronDown size={11} className="rf-wheel-arrow rf-down"/>
      </span>
    </button>
    {scrollBadge&&<span className="rf-wheel-badge" data-waiting={wheelHud.waiting||!enabled} aria-hidden="true">
      {scrollBadge}
    </span>}
  </div>
}
