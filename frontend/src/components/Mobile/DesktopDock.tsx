import { ChevronDown, Ellipsis, Keyboard, LockKeyhole, Mouse, RotateCw, Scan, UnlockKeyhole, ZoomIn, type LucideIcon } from 'lucide-react'

export type DesktopTool = {
  name:string
  icon:LucideIcon
  action:()=>void
  selected?:boolean
  disabled?:boolean
}
type Props = {
  mouse:boolean; keyboard:boolean; network:string; zoom:number; landscape:boolean
  onMouse:()=>void; onKeyboard:()=>void; onFill:()=>void; onFit:()=>void
  onZoom:(value:number)=>void; onRotate:()=>void
  onCollapse:()=>void; onLock:()=>void
  open:boolean; setOpen:(v:boolean)=>void
  mode:'auto'|'clear'|'economy'; onMode:(value:Props['mode'])=>void; usage:string
  onChange:()=>void
  extra?:DesktopTool[]
}

export function DesktopDock(props:Props){
  const {mouse,keyboard,network,zoom,landscape}=props
  const {open,setOpen}=props
  const items:DesktopTool[]=[
    {name:'鼠标',icon:Mouse,action:props.onMouse,selected:mouse},
    {name:'键盘',icon:Keyboard,action:props.onKeyboard,selected:keyboard},
    {name:Number(zoom.toFixed(1))+'×',icon:ZoomIn,action:()=>props.onZoom(zoom>=4?1:Math.floor(zoom)+1)},
    {name:'更多',icon:Ellipsis,action:()=>setOpen(!open),selected:open},
  ]
  const tools:DesktopTool[]=[
    {name:zoom===1?'铺满画面':'适应屏幕',icon:Scan,action:zoom===1?props.onFill:props.onFit},
    {name:landscape?'自动旋转':'横屏显示',icon:RotateCw,action:props.onRotate,selected:landscape},
    {name:'锁定触控',icon:LockKeyhole,action:props.onLock},
    ...(props.extra||[]),
  ]
  const button=({name,icon:Icon,action,selected,disabled}:DesktopTool)=>
    <button key={name} type="button" title={name} aria-label={name} aria-pressed={selected} disabled={disabled}
      onClick={()=>{props.onChange();setOpen(false);action()}}>
      {Icon===ZoomIn?<span className="rf-zoom-level">{name}</span>:
        <><Icon size={20} strokeWidth={1.85}/><span>{name}</span></>}
    </button>
  return <>
    {open&&<>
      <button className="rf-dock-dismiss" aria-label="关闭更多工具" onClick={()=>setOpen(false)}/>
      <section className="rf-more-tools" aria-label="更多工具">
        <div>{tools.map(button)}</div>
        <div className="rf-quality" role="group" aria-label="画质">
          {(['auto','clear','economy'] as const).map(value=>
            <button key={value} type="button" aria-pressed={props.mode===value}
              onClick={()=>{props.onChange();setOpen(false);props.onMode(value)}}>
              {{auto:'自动画质',clear:'文字优先',economy:'省流模式'}[value]}
            </button>)}
        </div>
        <p>{network}{props.usage&&<span>画面约 {props.usage}</span>}</p>
        <small>{mouse?'轻点画面定位，点圆心单击':'直接轻点画面单击'} · 闲置后轻触唤醒</small>
      </section>
    </>}
    <div className="rf-dock" role="group" aria-label="桌面工具">
      {items.map(button)}
      <button type="button" aria-label="隐藏工具栏" onClick={()=>{setOpen(false);props.onCollapse()}}><ChevronDown size={19}/></button>
    </div>
  </>
}

export function TouchLock({unlock}:{unlock:()=>void}){
  return <div className="rf-touch-lock">
    <button onClick={unlock}><UnlockKeyhole size={17}/>解除触控锁定</button>
  </div>
}
