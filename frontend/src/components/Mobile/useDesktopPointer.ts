import { useLayoutEffect, useRef, useState } from 'react'

type Point={x:number;y:number}
type Projection={
  width:number;height:number;viewWidth:number;viewHeight:number
  origin:Point;zoom:number;dock:boolean;assist:boolean
}

// Keep a single normalized desktop coordinate for the input channel, the arrow
// tip and the control. Only the control offset changes at a screen edge.
export function useDesktopPointer(view:Projection){
  const point=useRef<Point>({x:.5,y:.5})
  const cursor=useRef<HTMLDivElement>(null)
  const paint=useRef<()=>void>(()=>{})
  const pending=useRef({seq:0,at:0})
  const [outside,setOutside]=useState(false)
  const [dockTop,setDockTop]=useState(false)

  useLayoutEffect(()=>{
    paint.current=()=>{
      const el=cursor.current
      const {width,height,viewWidth:w,viewHeight:h,origin,zoom}=view
      if(!el||!width||!height)return
      const p=point.current
      const x=w/2+(p.x-origin.x)*width*zoom
      const y=h/2+(p.y-origin.y)*height*zoom
      const away=x<-.5||y<-.5||x>w+.5||y>h+.5
      if(away!==outside)setOutside(away)
      el.style.left=p.x*100+'%'
      el.style.top=p.y*100+'%'
      // 132px = three 44px targets. Avoid the bottom dock and the handoff
      // buttons. Never clamp the arrow to an incorrect desktop pixel.
      const panel=132, margin=4
      // Move the full-screen toolbar out of the taskbar's way. The extra
      // exit margin avoids jumping between sides on tiny pointer changes.
      const dockHeight=w>=540&&w>h?70:78
      const lift=view.dock&&!away&&y>h-dockHeight-(dockTop?32:8)
      if(lift!==dockTop)setDockTop(lift)
      const header=view.assist?56:0
      const top=lift?dockHeight+header:(view.assist&&x>w-300?header:margin)
      const bottom=h-(view.dock&&!lift?dockHeight:margin)
      let left=Math.min(x+4,w-panel-margin)
      let upper=Math.max(top,Math.min(y+6,bottom-panel))
      if(left<x-10){
        // Leave room for the arrow if a right-edge target would put it
        // on top of a mouse button. The hotspot itself is never shifted.
        if(y+32+panel<=bottom)upper=Math.max(upper,y+32)
        else if(x>panel+margin)left=x-panel-margin
      }
      el.style.setProperty('--arrow-x',x>w-26?'-1':'1')
      el.style.setProperty('--arrow-y',y>h-32?'-1':'1')
      el.style.setProperty('--mouse-x',left-x+'px')
      el.style.setProperty('--mouse-y',upper-y+'px')
    }
    paint.current()
  })

  function move(p:Point){
    point.current=p
    paint.current()
  }
  function sent(seq:number){
    pending.current={seq,at:performance.now()}
  }
  function sync(data:{x:number;y:number;pointer_seq?:number},first:boolean,busy:boolean){
    if(!Number.isFinite(data.x)||!Number.isFinite(data.y))return
    const wait=pending.current
    // A measurement in flight before the final reliable position/up must
    // not snap a moving pointer back. Older desktops do not echo a sequence.
    if(!first && (busy || ((data.pointer_seq??-1)<wait.seq && performance.now()-wait.at<950)))return
    pending.current={seq:0,at:0}
    const x=Math.max(0,Math.min(1,data.x)),y=Math.max(0,Math.min(1,data.y))
    if(x!==point.current.x||y!==point.current.y)move({x,y})
  }
  return {point,cursor,move,sent,sync,outside,dockTop}
}
