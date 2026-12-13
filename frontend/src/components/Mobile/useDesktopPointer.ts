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
  const offset=useRef<Point>({x:3,y:4})
  const sliding=useRef(false)
  const paint=useRef<()=>void>(()=>{})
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
      // The pointer has its own layer in viewport pixels. Moving it never
      // changes the desktop surface or forces a layout of the video.
      el.style.transform='translate3d('+x+'px,'+y+'px,0)'
      const panel=w<=360||h<=420?90:96
      const margin=4, dockHeight=62, header=view.assist?56:0
      const dockHalf=Math.min(w/2,126)
      const underDock=Math.abs(x-w/2)<dockHalf+8
      const lift=view.dock&&!away&&underDock&&y>h-dockHeight-(dockTop?24:4)
      if(lift!==dockTop)setDockTop(lift)
      let left=Math.min(x+3,w-panel-margin)
      const meetsDock=left<w/2+dockHalf && left+panel>w/2-dockHalf
      const top=lift&&meetsDock?dockHeight+header:(view.assist&&left+panel>w-170?header:margin)
      const bottom=h-(view.dock&&!lift&&meetsDock?dockHeight:margin)
      let upper=Math.max(top,Math.min(y+4,bottom-panel))
      if(sliding.current){
        // Keep the grip on the same side of the tip until release. Crossing
        // an edge must not flip the touch pad to the other side mid-drag.
        left=Math.max(margin,Math.min(x+offset.current.x,w-panel-margin))
        upper=Math.max(top,Math.min(y+offset.current.y,bottom-panel))
      }else if(left<x-6 || upper<y-6){
        // Keep a gap around the hotspot when the finger approaches an edge.
        if(y+22+panel<=bottom)upper=y+22
        else if(x>panel+margin)left=x-panel-margin
        else if(y>panel+top)upper=y-panel-margin
      }
      if(!sliding.current)offset.current={x:left-x,y:upper-y}
      el.style.setProperty('--arrow-x',x>w-16?'-1':'1')
      el.style.setProperty('--arrow-y',y>h-20?'-1':'1')
      el.style.setProperty('--mouse-size',panel+'px')
      el.style.setProperty('--mouse-x',left-x+'px')
      el.style.setProperty('--mouse-y',upper-y+'px')
    }
    paint.current()
  })

  function move(p:Point){
    point.current=p
    paint.current()
  }
  // Only the first authenticated sample seeds a session. Echoes, host-side
  // pointer warps and transport changes never move the phone's target.
  function seed({x,y}:Partial<Point>){
    if(x!==undefined&&y!==undefined&&Number.isFinite(x)&&Number.isFinite(y))
      move({x:Math.max(0,Math.min(1,x)),y:Math.max(0,Math.min(1,y))})
  }
  function grip(active:boolean){
    if(sliding.current===active)return
    sliding.current=active
    if(!active)paint.current()
  }
  return {point,cursor,move,seed,outside,dockTop,grip}
}
