import { useState } from 'react'
import { ChevronDown, Ellipsis, Hand, Keyboard, LockKeyhole, Maximize, Minimize, Mouse, RotateCw, Scan, UnlockKeyhole, ZoomIn, type LucideIcon } from 'lucide-react'

export type DesktopTool = {
  name:string
  icon:LucideIcon
  action:()=>void
  selected?:boolean
  disabled?:boolean
}
type Props = {
  mouse:boolean; keyboard:boolean; expanded:boolean; zoom:number; landscape:boolean
  onMouse:()=>void; onKeyboard:()=>void; onExpand:()=>void
  onZoom:(value:number)=>void; onRotate:()=>void
  onCollapse:()=>void; onLock:()=>void
  onChange:()=>void
  extra?:DesktopTool[]
}

export function DesktopDock(props:Props){
  const {mouse,keyboard,expanded,zoom,landscape}=props
  const [open,setOpen]=useState(false)
  const items:DesktopTool[]=[
    {name:'鼠标',icon:Mouse,action:props.onMouse,selected:mouse},
    {name:'键盘',icon:Keyboard,action:props.onKeyboard,selected:keyboard},
    {name:Number(zoom.toFixed(1))+'×',icon:ZoomIn,action:()=>props.onZoom(zoom>=4?1:Math.floor(zoom)+1)},
    {name:expanded?'退出全屏':'全屏',icon:expanded?Minimize:Maximize,action:props.onExpand,selected:expanded},
    {name:'更多',icon:Ellipsis,action:()=>setOpen(!open),selected:open},
  ]
  const tools:DesktopTool[]=[
    {name:'适应屏幕',icon:Scan,action:()=>props.onZoom(1)},
    {name:landscape?'自动旋转':'横屏显示',icon:RotateCw,action:props.onRotate,selected:landscape},
    {name:'锁定触控',icon:LockKeyhole,action:props.onLock},
    ...(props.extra||[]),
  ]
  const button=({name,icon:Icon,action,selected,disabled}:DesktopTool)=>
    <button key={name} type="button" aria-label={name} aria-pressed={selected} disabled={disabled}
      onClick={()=>{props.onChange();setOpen(false);action()}}>
      <Icon size={20} strokeWidth={1.85}/><span>{name}</span>
    </button>
  return <>
    {open&&<>
      <button className="rf-dock-dismiss" aria-label="关闭更多工具" onClick={()=>setOpen(false)}/>
      <section className="rf-more-tools" aria-label="更多工具">
        <div>{tools.map(button)}</div>
        <p><Hand size={14}/>放大后单指平移 · 双指缩放 · 轻点单击</p>
      </section>
    </>}
    <div className="rf-dock" role="group" aria-label="桌面工具">
      {items.map(button)}
      {expanded&&<button type="button" aria-label="隐藏工具栏" onClick={()=>{setOpen(false);props.onCollapse()}}><ChevronDown size={19}/></button>}
    </div>
  </>
}

export function TouchLock({unlock}:{unlock:()=>void}){
  return <div className="rf-touch-lock">
    <button onClick={unlock}><UnlockKeyhole size={17}/>解除触控锁定</button>
  </div>
}
