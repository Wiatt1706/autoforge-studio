import { useLayoutEffect, useRef, useState } from 'react'

type Point={x:number;y:number}
type Projection={
  width:number;height:number;viewWidth:number;viewHeight:number
  origin:Point;zoom:number;dock:boolean;assist:boolean;mouse:boolean
}

// The pad is rigid in viewport pixels. Allow the picture to move into the
// surrounding space instead of flipping the arrow or sliding the pad.
export function mouseArea(w:number,h:number,assist:boolean){
  const panel=w<=360||h<=420?90:96
  const top=assist?56:10
  return {panel,left:10,top,right:Math.max(10,w-panel-12),bottom:Math.max(top,h-panel-12)}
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
      const p=point.current
      const x=w/2+(p.x-origin.x)*width*zoom
      const y=h/2+(p.y-origin.y)*height*zoom
      const {panel}=mouseArea(w,h,view.assist)
      const away=x<-.5||y<-.5||x+(view.mouse?panel+3:0)>w+.5||y+(view.mouse?panel+4:0)>h+.5
      if(away!==outside)setOutside(away)
      // The pointer has its own layer in viewport pixels. Moving it never
      // changes the desktop surface or forces a layout of the video.
      el.style.transform='translate3d('+x+'px,'+y+'px,0)'
      const dockHalf=Math.min(w/2,126)
      const underDock=x<w/2+dockHalf+8&&x+panel>w/2-dockHalf-8
      const lift=view.dock&&!away&&underDock&&y+(view.mouse?panel:0)>h-(dockTop?90:72)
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
