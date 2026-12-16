import { useLayoutEffect, useRef, useState } from 'react'

type Point={x:number;y:number}
export type Handedness='right'|'left'
export type GripSize='compact'|'standard'|'large'
type Projection={
  width:number;height:number;viewWidth:number;viewHeight:number
  origin:Point;zoom:number;dock:boolean;mouse:boolean;handedness:Handedness
  area:ReturnType<typeof mouseArea>
}

export const HANDLE_OFFSET_X = 5
export const HANDLE_OFFSET_Y = 6

// The ergonomic handle stays rigid in viewport pixels with clear separation
// from the pointer tip so the thumb never occludes the click hotspot.
export function mouseArea(w:number,h:number,assist:boolean,handedness:Handedness,grip:GripSize){
  const narrow=w<=360||h<=420
  const panel={compact:narrow?98:106,standard:narrow?112:124,large:narrow?128:140}[grip]
  const top=assist?56:10
  const left=handedness==='left'?Math.min(w-10,panel+HANDLE_OFFSET_X+10):10
  const right=handedness==='left'?Math.max(left,w-20):Math.max(10,w-panel-HANDLE_OFFSET_X-10)
  return {
    panel,
    left,
    top,
    right,
    bottom:Math.max(top,h-panel-HANDLE_OFFSET_Y-10),
  }
}

export function useDesktopPointer(view:Projection){
  const point=useRef<Point>({x:.5,y:.5})
  const cursor=useRef<HTMLDivElement>(null)
  const paint=useRef<(pan?:Point)=>void>(()=>{})
  const [outside,setOutside]=useState(false)
  const [dockTop,setDockTop]=useState(false)

  useLayoutEffect(()=>{
    paint.current=(origin=view.origin)=>{
      const el=cursor.current
      const {width,height,viewWidth:w,viewHeight:h,zoom}=view
      if(!el||!width||!height)return
      const hand=view.handedness
      const p=point.current
      const x=w/2+(p.x-origin.x)*width*zoom
      const y=h/2+(p.y-origin.y)*height*zoom
      const {panel}=view.area
      // Pan and fit can bring a visible tip closer to the edge than a normal
      // drag can. Tuck the disc inward and down so it clears the arrow tail.
      const preferred=hand==='left'?x-panel-HANDLE_OFFSET_X:x+HANDLE_OFFSET_X
      const gripX=Math.max(5,Math.min(preferred,w-panel-5))
      const tuck=Math.min(24,Math.abs(gripX-preferred))
      const below=y+HANDLE_OFFSET_Y+tuck
      const gripY=below+panel<=h ? below : Math.max(4,y-panel-HANDLE_OFFSET_Y-tuck)
      const minX=view.mouse?Math.min(x,gripX):x
      const maxX=view.mouse?Math.max(x,gripX+panel):x
      const away=x<-.5||y<-.5||x>w+.5||y>h+.5
      if(away!==outside)setOutside(away)
      el.style.setProperty('--grip-x',(gripX-x)+'px')
      el.style.setProperty('--grip-y',(gripY-y)+'px')
      // Keep the 88px loupe clear of the grip even at the top two corners.
      const above=y>=110&&gripY>y
      const side=minX>=110||minX>w-maxX?minX-104:maxX+10
      const lensX=Math.max(6,Math.min(w-94,above?x-44:side))
      el.style.setProperty('--lens-x',(lensX-x)+'px')
      el.style.setProperty('--lens-y',above?'-102px':Math.min(0,h-94-y)+'px')
      el.style.setProperty('--badge-top',gripY<40?'calc(100% + 6px)':'-32px')
      // The pointer has its own layer in viewport pixels. Moving it never
      // changes the desktop surface or forces a layout of the video.
      el.style.transform='translate3d('+x+'px,'+y+'px,0)'
      const dockHalf=Math.min(w/2,152)
      const underDock=minX<w/2+dockHalf+8&&maxX>w/2-dockHalf-8
      const lift=view.dock&&!away&&underDock&&Math.max(y,view.mouse?gripY+panel:0)>h-(dockTop?94:76)
      if(lift!==dockTop)setDockTop(lift)
      el.style.setProperty('--mouse-size',panel+'px')
    }
    paint.current()
  })

  function move(p:Point,pan?:Point){
    point.current=p
    paint.current(pan)
  }
  // Only the first authenticated sample seeds a session. Echoes, host-side
  // pointer warps and transport changes never move the phone's target.
  function seed({x,y}:Partial<Point>){
    if(x!==undefined&&y!==undefined&&Number.isFinite(x)&&Number.isFinite(y))
      move({x:Math.max(0,Math.min(1,x)),y:Math.max(0,Math.min(1,y))})
  }
  return {point,cursor,move,seed,outside,dockTop}
}
