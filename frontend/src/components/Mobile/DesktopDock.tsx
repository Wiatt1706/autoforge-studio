import { ChevronDown, Ellipsis, FileUp, Hand, Keyboard, LockKeyhole, Mouse, RotateCw, Scan, UnlockKeyhole, ZoomIn, type LucideIcon } from 'lucide-react'
import type { GripSize } from './useDesktopPointer'

export type DesktopTool = {
  name:string
  icon:LucideIcon
  action:()=>void
  selected?:boolean
  disabled?:boolean
  danger?:boolean
}
export type SignalLevel = 'good'|'fair'|'poor'
type Props = {
  mouse:boolean; keyboard:boolean; network:string; signal:SignalLevel; zoom:number; landscape:boolean
  canTransfer?:boolean; onTransfer?:()=>void
  onMouse:()=>void; onKeyboard:()=>void; onFill:()=>void; onFit:()=>void
  onZoom:(value:number)=>void; onRotate:()=>void
  onCollapse:()=>void; onLock:()=>void
  open:boolean; setOpen:(v:boolean)=>void
  mode:'auto'|'clear'|'economy'; onMode:(value:Props['mode'])=>void; usage:string
  onChange:()=>void
  grip:GripSize; onGrip:(size:GripSize)=>void
  primary?:DesktopTool[]
  extra?:DesktopTool[]
}

export function DesktopDock(props:Props){
  const {mouse,keyboard,network,signal,zoom,landscape}=props
  const {open,setOpen}=props
  const items:DesktopTool[]=[
    {name:mouse?'鼠标':'直触',icon:mouse?Mouse:Hand,action:props.onMouse,selected:true},
    {name:'键盘',icon:Keyboard,action:props.onKeyboard,selected:keyboard},
    ...(props.canTransfer&&props.onTransfer?[{name:'传文件',icon:FileUp,action:props.onTransfer}]:[]),
    {name:Number(zoom.toFixed(1))+'×',icon:ZoomIn,action:()=>props.onZoom(zoom>=4?1:Math.floor(zoom)+1)},
    {name:'更多',icon:Ellipsis,action:()=>setOpen(!open),selected:open},
  ]
  const tools:DesktopTool[]=[
    {name:zoom===1?'铺满画面':'适应屏幕',icon:Scan,action:zoom===1?props.onFill:props.onFit},
    {name:landscape?'自动旋转':'横屏显示',icon:RotateCw,action:props.onRotate,selected:landscape},
    ...(props.primary||[]),
    {name:'锁定触控',icon:LockKeyhole,action:props.onLock},
  ]
  const dockButton=({name,icon:Icon,action,selected,disabled}:DesktopTool)=>
    <button key={name} type="button" title={name} aria-label={name} aria-pressed={selected} disabled={disabled}
      className={name==='更多'?'rf-dock-more':undefined}
      onClick={()=>{props.onChange();setOpen(false);action()}}>
      {Icon===ZoomIn?<span className="rf-zoom-level">{name}</span>:
        <><Icon size={20} strokeWidth={1.85}/><span>{name}</span></>}
      {name==='更多'&&<i className="rf-signal-dot" data-signal={signal} aria-hidden="true"/>}
    </button>
  const tileButton=({name,icon:Icon,action,selected,disabled}:DesktopTool)=>
    <button key={name} type="button" title={name} aria-label={name} aria-pressed={selected} disabled={disabled}
      onClick={()=>{props.onChange();setOpen(false);action()}}>
      <Icon size={19} strokeWidth={1.85}/><span>{name}</span>
    </button>
  const pillButton=({name,icon:Icon,action,selected,disabled,danger}:DesktopTool)=>
    <button key={name} type="button" title={name} aria-label={name} aria-pressed={selected} disabled={disabled}
      data-danger={danger||undefined}
      onClick={()=>{props.onChange();setOpen(false);action()}}>
      <Icon size={15} strokeWidth={1.9}/><span>{name}</span>
    </button>
  return <>
    {open&&<>
      <button className="rf-dock-dismiss" aria-label="关闭更多工具" onClick={()=>setOpen(false)}/>
      <section className="rf-more-tools" aria-label="更多工具">
        <div className="rf-more-grid">{tools.map(tileButton)}</div>
        {mouse&&<div className="rf-quality" role="group" aria-label="鼠标大小">
          {(['compact','standard','large'] as const).map(value=>
            <button key={value} type="button" aria-pressed={props.grip===value}
              onClick={()=>{props.onChange();props.onGrip(value);setOpen(false)}}>
              {{compact:'紧凑鼠标',standard:'标准鼠标',large:'大号鼠标'}[value]}
            </button>)}
        </div>}
        <div className="rf-quality" role="group" aria-label="画质">
          {(['auto','clear','economy'] as const).map(value=>
            <button key={value} type="button" aria-pressed={props.mode===value}
              onClick={()=>{props.onChange();setOpen(false);props.onMode(value)}}>
              {{auto:'自动画质',clear:'文字优先',economy:'省流模式'}[value]}
            </button>)}
        </div>
        {!!props.extra?.length&&<div className="rf-more-pills">{props.extra.map(pillButton)}</div>}
        <p><span className="rf-net-line"><i className="rf-signal-dot" data-signal={signal}/>{network}</span>{props.usage&&<span>画面约 {props.usage}</span>}</p>
        <small>{mouse?'滑圆心移动，轻点单击，长按拖动。上方准星切换精细拖动，下方滚轮上下滑动。':'单指轻点或拖动滑块，双指缩放平移。'}闲置后轻触唤醒。</small>
      </section>
    </>}
    <div className="rf-dock" role="group" aria-label="桌面工具">
      {items.map(dockButton)}
      <button type="button" aria-label="隐藏工具栏" onClick={()=>{setOpen(false);props.onCollapse()}}><ChevronDown size={19}/></button>
    </div>
  </>
}

export function TouchLock({unlock}:{unlock:()=>void}){
  return <div className="rf-touch-lock">
    <button onClick={unlock}><UnlockKeyhole size={17}/>解除触控锁定</button>
  </div>
}
