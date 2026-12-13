import { Crosshair, Move, MousePointer2 } from 'lucide-react'
import type { useDesktopGestures } from './useDesktopGestures'

// The visible rings are smaller than their touch targets. The arrow and all
// five hit areas share one origin, the tip of the desktop pointer.
type Props = {
  gestures:ReturnType<typeof useDesktopGestures>
  enabled:boolean
  middle:boolean
  precision:boolean
}

export function PointerArrow(){
  return <svg className="rf-pointer-arrow" aria-hidden="true" width="15" height="19" preserveAspectRatio="xMinYMin meet" viewBox="0 0 25 31">
    <path d="M0 0 L22 16.5 L12.4 17.6 L18 28 L12.8 30.3 L7.7 19.5 L.6 26 Z"
      fill="#101c37" stroke="white" strokeWidth="2.2" strokeLinejoin="round"/>
  </svg>
}

export function DesktopMouse({gestures,enabled,middle,precision}:Props) {
  const {hint,activate}=gestures
  return <div className="rf-mouse-shell" role="group" aria-label="悬浮鼠标"
    data-action={hint} data-precision={precision}>
    <button type="button" className="rf-orbit-key rf-fine" data-part="fine" disabled={!enabled}
      aria-label="精细拖动" aria-pressed={precision} title="精细拖动"
      onClick={e=>{if(!e.detail)activate('fine')}}><Crosshair size={14}/></button>
    {(['left','right'] as const).map(part=>
      <button key={part} type="button" className={'rf-arc rf-'+part} data-part={part}
        disabled={!enabled} aria-label={part==='left'?'左键':'右键'}
        onClick={e=>{if(!e.detail)activate(part)}}>
        <svg viewBox="0 0 44 92" aria-hidden="true">
          <path d="M26 18 Q6 46 26 74" fill="none" stroke="currentColor" strokeWidth="30" strokeLinecap="round"/>
        </svg>
        <span>{part==='left'?'左':'右'}</span>
      </button>)}
    <button type="button" className="rf-remote-pad" data-part="pad" disabled={!enabled}
      aria-label="移动鼠标" title="滑动移动，轻点单击，长按拖动"
      onClick={e=>{if(!e.detail)activate('pad')}}>
      {hint==='hold'||hint==='fine'?<MousePointer2 size={16}/>:<Move size={16}/>}
    </button>
    <button type="button" className="rf-orbit-key rf-wheel" data-part="wheel" disabled={!enabled}
      aria-label={middle?'中键':'滚轮'} title={middle?'上下滑动滚轮，轻点中键':'上下滑动滚轮'}
      onClick={e=>{if(!e.detail)activate('wheel')}}><i/></button>
  </div>
}
