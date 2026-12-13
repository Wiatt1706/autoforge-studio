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
  const pending=useRef({seq:-1,at:0})
  const confirmed=useRef(-1)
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
      // The cursor cancels the image zoom. Size the pad in screen pixels
      // and move only its controls out of the toolbar and handoff regions.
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
      if(left<x-6 || upper<y-6){
        // Keep a gap around the hotspot when the finger approaches an edge.
        if(y+22+panel<=bottom)upper=y+22
        else if(x>panel+margin)left=x-panel-margin
        else if(y>panel+top)upper=y-panel-margin
      }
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
  function sent(seq:number){
    pending.current={seq,at:performance.now()}
  }
  function sync(data:{x:number;y:number;pointer_seq?:number},first:boolean,busy:boolean){
    if(!Number.isFinite(data.x)||!Number.isFinite(data.y))return
    const wait=pending.current
    // A timeout cannot acknowledge a move. Only legacy hosts without
    // sequence numbers use a time guard. Retain the high-water mark even
    // after accepting a new position (late frames can arrive out of order).
    if(!first){
      if(busy)return
      if(data.pointer_seq!=null){
        if(data.pointer_seq<Math.max(confirmed.current,wait.seq))return
      }else if(wait.seq>=0 && performance.now()-wait.at<1200)return
    }
    confirmed.current=data.pointer_seq??-1
    pending.current={seq:-1,at:0}
    const x=Math.max(0,Math.min(1,data.x)),y=Math.max(0,Math.min(1,data.y))
    if(x!==point.current.x||y!==point.current.y)move({x,y})
  }
  return {point,cursor,move,sent,sync,outside,dockTop}
}
