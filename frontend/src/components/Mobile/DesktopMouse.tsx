import { ChevronDown, ChevronUp, Crosshair, Grab, Move } from 'lucide-react'
import { FoldGlyph } from '../ui/FoldGlyph'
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

export function PointerArrow({pulse,netState='live',syncPending=false,arming=false}:{
  pulse?:ClickPulse|null
  netState?:'live'|'stale'|'busy'
  syncPending?:boolean
  arming?:boolean
}){
  return <>
    {arming&&<svg className="rf-hold-ring" viewBox="0 0 44 44" aria-hidden="true">
      <circle cx="22" cy="22" r="19"/>
    </svg>}
    {pulse&&<span key={pulse.id} className={'rf-click-ripple rf-click-'+pulse.kind} aria-hidden="true"/>}
    {syncPending&&<span className="rf-pending-dot" aria-hidden="true"/>}
    <svg className="rf-pointer-arrow" data-net={netState} aria-hidden="true" width="18" height="26" viewBox="1.5 1.5 18 26">
      {/* The viewBox starts at the black apex. The white rim paints outside it. */}
      <path d="M1.5 1.5L16.35 16.2Q16.92 16.75 16.75 17.75L15.65 24.1Q15.5 25 14.66 24.55L11.1 22.58Q10.37 22.17 10.08 21.35L6.85 12.5 7.2 19.26Q7.25 19.98 6.57 19.6L4.91 18.68Q4.17 18.27 4.02 17.35Z"
        fill={netState==='live'?'#06080d':'#78350f'} stroke="white" strokeWidth="2.48" strokeLinejoin="round" paintOrder="stroke"/>
    </svg>
  </>
}

export function DesktopMouse({gestures,enabled,netState,syncPending,handedness,middle,precision}:Props) {
  const {hint,blockedPart,wheelHud,wheelEl,activate}=gestures
  const wheelActive=wheelHud.active
  const badge=wheelActive&&(wheelHud.dir!==0||wheelHud.waiting)
    ? wheelHud.waiting ? '同步画面'
      : wheelHud.autoHold ? (wheelHud.dir>0?'持续上滚':'持续下滚')
      : wheelHud.coasting ? (wheelHud.dir>0?'惯性上滑':'惯性下滑')
      : wheelHud.dir>0 ? '向上滚屏' : '向下滚屏'
    : !enabled&&syncPending ? '等待同步'
    : hint==='hold' ? '拖动中'
    : precision&&enabled&&hint!=='fine' ? '精细拖动'
    : ''
  return <div className="rf-mouse-shell" role="group" aria-label="悬浮鼠标"
    data-action={hint} data-precision={precision} data-scrolling={wheelActive}
    data-net={netState} data-pending={syncPending} data-hand={handedness}
    data-wheel-dir={wheelHud.dir} data-wheel-waiting={wheelHud.waiting}>
    <div className="rf-mouse-disc">
      <button type="button" className="rf-orbit-key rf-fine" data-part="fine"
        aria-label="精细拖动" aria-pressed={precision} title="精细拖动"
        onClick={e=>{if(!e.detail)activate('fine')}}><Crosshair size={17}/></button>
      {(['left','right'] as const).map(part=>
        <button key={part} type="button" className={'rf-arc rf-'+part} data-part={part}
          aria-disabled={!enabled} data-blocked={blockedPart===part||undefined}
          aria-label={part==='left'?'左键':'右键'}
          onClick={e=>{if(!e.detail)activate(part)}}>
          <span>{part==='left'?'左':'右'}</span>
        </button>)}
      <button type="button" className="rf-remote-pad" data-part="pad"
        data-blocked={blockedPart==='pad'||undefined}
        aria-label="移动鼠标" title={precision?'按住慢速拖动，再点准星退出':'滑动移动，轻点单击，长按拖动'}
        onClick={e=>{if(!e.detail)activate('pad')}}>
        {hint==='hold'?<Grab size={20}/>:precision?<Crosshair size={21}/>:hint==='point'?<Move size={19}/>:<FoldGlyph/>}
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
    </div>
    {badge&&<span className="rf-mouse-badge" data-waiting={wheelHud.waiting||!enabled} aria-hidden="true">
      {badge}
    </span>}
  </div>
}
