import { useLayoutEffect, useRef, useState } from 'react'

type Point={x:number;y:number}
export type Handedness='right'|'left'
type Projection={
  width:number;height:number;viewWidth:number;viewHeight:number
  origin:Point;zoom:number;dock:boolean;assist:boolean;mouse:boolean;handedness?:Handedness
}

export const HANDLE_OFFSET_X = 5
export const HANDLE_OFFSET_Y = 6

// The ergonomic handle stays rigid in viewport pixels with clear separation
// from the pointer tip so the thumb never occludes the click hotspot.
export function mouseArea(w:number,h:number,assist:boolean,handedness:Handedness='right'){
  const panel=w<=360||h<=420?98:106
  const top=assist?56:10
  const left=handedness==='left'?Math.min(w-10,panel+HANDLE_OFFSET_X+10):10
  const right=handedness==='left'?Math.max(left,w-10):Math.max(10,w-panel-HANDLE_OFFSET_X-10)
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
  const [nearTop,setNearTop]=useState(false)

  useLayoutEffect(()=>{
    paint.current=(origin=view.origin)=>{
      const el=cursor.current
      const {width,height,viewWidth:w,viewHeight:h,zoom}=view
      if(!el||!width||!height)return
      const hand=view.handedness||'right'
      const p=point.current
      const x=w/2+(p.x-origin.x)*width*zoom
      const y=h/2+(p.y-origin.y)*height*zoom
      const {panel}=mouseArea(w,h,view.assist,hand)
      const minX=view.mouse&&hand==='left'?x-panel-HANDLE_OFFSET_X:x
      const maxX=view.mouse&&hand==='right'?x+panel+HANDLE_OFFSET_X:x
      const away=minX<-.5||y<-.5||maxX>w+.5||y+(view.mouse?panel+HANDLE_OFFSET_Y:0)>h+.5
      if(away!==outside)setOutside(away)
      const closeTop=y<112
      if(closeTop!==nearTop)setNearTop(closeTop)
      // The pointer has its own layer in viewport pixels. Moving it never
      // changes the desktop surface or forces a layout of the video.
      el.style.transform='translate3d('+x+'px,'+y+'px,0)'
      const dockHalf=Math.min(w/2,152)
      const underDock=minX<w/2+dockHalf+8&&maxX>w/2-dockHalf-8
      const lift=view.dock&&!away&&underDock&&y+(view.mouse?panel+HANDLE_OFFSET_Y:0)>h-(dockTop?94:76)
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
  return {point,cursor,move,seed,outside,dockTop,nearTop}
}
