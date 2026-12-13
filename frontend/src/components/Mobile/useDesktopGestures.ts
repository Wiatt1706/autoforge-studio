import { useRef, useState, type PointerEvent } from 'react'
import { mouseArea } from './useDesktopPointer'

type Point = { x:number; y:number }
type Part = 'left'|'right'|'pad'|'wheel'|'fine'
type Mode = 'direct'|'pan'|'point'|'hold'|'fine'|'wheel'|'pinch'|'toggle'|'left'|'right'
type Contact = {
  id:number; target:Element; mode:Mode; part?:Part; start:Point; last:Point; origin:Point; moved:boolean; time:number
  pending?:Point
  bounds?:DOMRect
  edge?:Point & {at:number}
  viewOnly?:boolean
  second?:{id:number; last:Point; distance:number; anchor:Point; offset:Point; zoom:number}
}
type Options = {
  live:boolean; canView:boolean; zoom:number; pan:Point; width:number; height:number
  viewWidth:number; viewHeight:number; precision:boolean; pinCursor:boolean; aimOnly:boolean; point:()=>Point; fresh:()=>boolean
  send:(op:string, extra?:object)=>boolean; press:(right?:boolean)=>boolean
  togglePrecision:()=>void; middleClick:()=>void
  assist:boolean; move:(pt:Point,pan?:Point)=>void; view:(zoom:number, pan:Point)=>void
}
const clamp=(v:number)=>Math.max(0,Math.min(1,v))
const xy=(e:PointerEvent)=>({x:e.clientX,y:e.clientY})
const distance=(a:Point,b:Point)=>Math.hypot(a.x-b.x,a.y-b.y)
const midpoint=(a:Point,b:Point)=>({x:(a.x+b.x)/2,y:(a.y+b.y)/2})
// Stage gestures also work in the letterbox. Only taps inside the picture click.
const picture=(stage:Element)=>stage.firstElementChild!.getBoundingClientRect()
const relative=(p:Point,stage:Element)=>{
  const r=picture(stage)
  return {x:clamp((p.x-r.left)/r.width),y:clamp((p.y-r.top)/r.height)}
}

// Both the thumb and the arrow have to fit. The desktop coordinate stops
// at the last pixel, but the picture can move past the viewport edge.
function followEdge(value:number,origin:number,extent:number,view:number,finger:number,
  delta:number,speed:number,seconds:number,low:number,high:number){
  const tip=view/2+(value-origin)*extent
  const direction=Math.sign(delta||speed)
  const distance=direction>0?Math.min(view-finger,high-tip):Math.min(finger,tip-low)
  if(!direction||distance>22||(direction>0?value>=1:value<=0))speed=0
  else if(delta)speed=direction*(100+260*clamp(1-distance/22))
  const next=clamp(value+speed*seconds/extent)
  const visible=Math.max(low,Math.min(tip,high))
  return {value:next,origin:origin+(tip-visible)/extent+(next-value),speed}
}

function aim(o:Options,p:Point,finger:Point,dx=0,dy=0,edge?:Contact['edge'],seconds=0){
  const a=mouseArea(o.viewWidth,o.viewHeight,o.assist)
  const x=followEdge(p.x,o.pan.x,o.width*o.zoom,o.viewWidth,finger.x,dx,edge?.x||0,seconds,a.left,a.right)
  const y=followEdge(p.y,o.pan.y,o.height*o.zoom,o.viewHeight,finger.y,dy,edge?.y||0,seconds,a.top,a.bottom)
  const pan={x:x.origin,y:y.origin}
  if(x.origin!==o.pan.x||y.origin!==o.pan.y)o.view(o.zoom,pan)
  // Paint against the same projection that React is about to commit.
  o.move({x:x.value,y:y.value},pan)
  return {x:x.speed,y:y.speed}
}

// Track contacts by pointer ID, never by event order. A late pointerup after
// blur, loss of capture, a stale frame or a two-finger gesture is inert.
export function useDesktopGestures(options:Options) {
  const opt=useRef(options)
  opt.current=options
  const contact=useRef<Contact>()
  const timer=useRef(0), raf=useRef(0)
  const [hint,setHint]=useState<Mode>()
  const holding=()=>['direct','fine','hold'].includes(contact.current?.mode||'')
  const clear=()=>{
    window.clearTimeout(timer.current)
    if(raf.current)cancelAnimationFrame(raf.current)
    raf.current=0
    contact.current=undefined
    setHint(undefined)
  }
  // Aiming is entirely local until release. A stale picture must stop a
  // real drag immediately, but need not pull a moving finger off its target.
  const aiming=()=>contact.current?.mode==='point'&&contact.current.moved
  const suspend=()=>{
    const c=contact.current
    if(c&&(c.mode==='pan'||c.mode==='pinch'))c.viewOnly=true
    else if(!aiming())cancel()
  }
  const cancel=()=>{
    const release=holding()
    clear()
    if(release)opt.current.send('cancel')
  }
  function click(right=false) {
    const o=opt.current
    if(contact.current||!o.live||!o.fresh())return
    if(o.press(right)&&!o.send('up'))o.send('cancel')
  }
  function activate(part:Part){
    const o=opt.current
    if(contact.current||!o.live||!o.fresh())return
    if(part==='fine')o.togglePrecision()
    else if(part==='wheel')o.middleClick()
    else click(part==='right')
  }
  function press(c:Contact,mode:'direct'|'hold'|'fine'){
    const o=opt.current
    if(contact.current!==c)return
    window.clearTimeout(timer.current)
    if(!o.live||!o.fresh()){cancel();return}
    if(mode==='direct')o.move(relative(c.start,c.target))
    if(!o.press(c.part==='right')){clear();return}
    c.mode=mode
    setHint(mode)
  }
  function down(e:PointerEvent) {
    const o=opt.current
    if(!o.canView||!o.width||!o.height||e.button!==0)return
    const viewOnly=!o.live||!o.fresh()
    const p=xy(e), current=contact.current
    if(current){
      if(current.target!==e.currentTarget || current.id===e.pointerId)return
      if(current.second || holding()){cancel();return}
      window.clearTimeout(timer.current)
      if(raf.current)cancelAnimationFrame(raf.current)
      raf.current=0
      e.currentTarget.setPointerCapture(e.pointerId)
      current.mode='pinch'
      current.start=midpoint(current.last,p)
      // With the floating mouse visible, zoom about its tip. In direct touch
      // mode use the fingers' midpoint instead. A two-finger translation
      // still pans the image in either mode without moving the desktop mouse.
      const anchor=o.pinCursor?o.point():relative(current.start,current.target)
      const offset={x:(anchor.x-o.pan.x)*o.width*o.zoom,y:(anchor.y-o.pan.y)*o.height*o.zoom}
      current.second={id:e.pointerId,last:p,distance:Math.max(5,distance(current.last,p)),
        anchor,offset,zoom:o.zoom}
      setHint(current.mode)
      return
    }
    if(!e.isPrimary)return
    e.currentTarget.setPointerCapture(e.pointerId)
    // Capture on the fixed stage, never on a button that moves under the finger.
    const part=(e.target as Element).closest<HTMLElement>('[data-part]')?.dataset.part as Part|undefined
    const mode:Mode=viewOnly?'pan':part==='pad'?(o.precision?'fine':'point'):
      part==='fine'?'toggle':part??((o.zoom>1||e.pointerType==='touch')?'pan':'direct')
    if(mode==='direct'){
      const r=picture(e.currentTarget)
      if(p.x<r.left||p.x>r.right||p.y<r.top||p.y>r.bottom)return
    }
    const c:Contact={id:e.pointerId,target:e.currentTarget,mode,part,viewOnly,start:p,last:p,
      origin:mode==='pan'?o.pan:o.point(),moved:false,time:e.timeStamp}
    if(part)c.bounds=e.currentTarget.getBoundingClientRect()
    contact.current=c
    if(mode==='fine')press(c,'fine')
    else if(mode==='point'||mode==='left'||mode==='right'){
      if(mode!=='point')setHint(mode)
      timer.current=window.setTimeout(()=>press(c,'hold'),380)
    }else if(mode==='direct')press(c,'direct')
    else if(mode==='wheel')setHint(mode)
  }
  function zoomTo(zoom:number) {
    const o=opt.current
    const p=o.point()
    const ratio=o.zoom/zoom
    o.view(zoom,o.pinCursor?{
      x:p.x-(p.x-o.pan.x)*ratio,
      y:p.y-(p.y-o.pan.y)*ratio,
    }:p)
  }
  function twoFinger(c:Contact) {
    const s=c.second!, o=opt.current
    const mid=midpoint(c.last,s.last)
    const zoom=Math.min(5,Math.max(1,s.zoom*distance(c.last,s.last)/s.distance))
    o.view(zoom,{
      x:s.anchor.x-(s.offset.x+mid.x-c.start.x)/(o.width*zoom),
      y:s.anchor.y-(s.offset.y+mid.y-c.start.y)/(o.height*zoom),
    })
  }
  function update(e:PointerEvent,final=false) {
    const c=contact.current, o=opt.current
    if(!c || (e.pointerId!==c.id && e.pointerId!==c.second?.id))return
    if(!o.canView){cancel();return}
    if(!aiming()&&(!o.live||!o.fresh())){
      if(c.mode!=='pan'&&c.mode!=='pinch'){cancel();return}
      c.viewOnly=true
    }
    const p=xy(e)
    if(c.second){
      if(final){
        if(raf.current)twoFinger(c)
        clear()
        return
      }
      if(e.pointerId===c.id)c.last=p
      else c.second.last=p
      if(!raf.current)raf.current=requestAnimationFrame(()=>{
        raf.current=0
        if(contact.current===c && opt.current.canView)twoFinger(c)
      })
      return
    }
    if(c.mode==='wheel'||c.mode==='toggle'){
      if(distance(c.start,p)>5)c.moved=true
      if(c.mode==='wheel'){
        const steps=Math.trunc((c.last.y-p.y)/14)
        if(steps){
          for(let i=0;i<Math.min(3,Math.abs(steps));i++)o.send('scroll',{amount:Math.sign(steps)})
          c.last.y-=steps*14
        }
      }
      if(final){
        clear()
        if(!c.moved)activate(c.part!)
      }
      return
    }
    // A thumb drifting off a side button is a cancelled tap. Only a
    // deliberate long press starts a drag from a mouse button.
    if((c.mode==='left'||c.mode==='right')&&distance(c.start,p)>8){cancel();return}
    if(!c.moved && distance(c.start,p)>(c.mode==='point'?4:6)){
      c.moved=true
      window.clearTimeout(timer.current)
      if(c.mode==='point')setHint('point')
    }
    if(contact.current!==c)return
    if((c.mode==='point'&&!c.moved)||c.mode==='left'||c.mode==='right'){
      if(final){
        clear()
        activate(c.part!)
      }
      return
    }
    if(c.mode==='pan'){
      c.last=p
      if(c.moved&&(o.zoom>1||o.aimOnly||c.viewOnly)){
        const pan=()=>{
          raf.current=0
          if(contact.current===c&&o.canView)o.view(o.zoom,{
            x:c.origin.x-(c.last.x-c.start.x)/(o.width*o.zoom),
            y:c.origin.y-(c.last.y-c.start.y)/(o.height*o.zoom),
          })
        }
        if(final){cancelAnimationFrame(raf.current);pan()}
        else if(!raf.current)raf.current=requestAnimationFrame(pan)
      }
      if(final){
        clear()
        if(!c.viewOnly&&!c.moved && e.timeStamp-c.time<450){
          const r=picture(c.target)
          if(p.x>=r.left&&p.x<=r.right&&p.y>=r.top&&p.y<=r.bottom){
            const target=relative(p,c.target)
            if(o.aimOnly&&e.pointerType==='touch'){
              aim(o,target,p)
              o.send('position')
            }else{
              o.move(target)
              click()
            }
          }
        }
      }
      return
    }
    // Coalesce high-rate touch events to the display cadence. A pointerup
    // always commits its own coordinates synchronously, even before rAF.
    const project=(p:Point,now=0)=>{
      const o=opt.current
      if(c.mode==='direct'){
        const target=relative(c.moved?p:c.start,c.target)
        if(final&&o.aimOnly)aim(o,target,p)
        else o.move(target)
      }else{
        // One CSS pixel of finger travel moves the visible arrow one CSS pixel,
        // at any zoom. Fine dragging is the only intentionally slower mode.
        const gain=c.mode==='fine' ? .36 : 1
        const last=o.point()
        const dx=p.x-c.last.x,dy=p.y-c.last.y
        const w=o.width*o.zoom,h=o.height*o.zoom
        const next={x:clamp(last.x+dx*gain/w),y:clamp(last.y+dy*gain/h)}
        if(c.bounds){
          const edge=c.edge
          const seconds=edge&&now?Math.min(.04,Math.max(0,now-edge.at)/1000)*gain:0
          const speed=aim(o,next,{x:p.x-c.bounds.left,y:p.y-c.bounds.top},dx,dy,edge,seconds)
          c.edge=now&&(speed.x||speed.y)?{...speed,at:now}:undefined
        }else o.move(next)
        c.last=p
      }
    }
    if(final){
      project(p)
      const held=holding()
      clear()
      if(held){if(!o.send('up'))o.send('cancel')}
      else o.send('position')
    }else{
      c.pending=p
      const draw=(now:number)=>{
        raf.current=0
        if(contact.current!==c||!c.pending)return
        const active=opt.current.live&&opt.current.fresh()
        if(!active&&!aiming()){cancel();return}
        project(c.pending,active?now:0)
        if(holding())opt.current.send('move')
        if(c.edge)raf.current=requestAnimationFrame(draw)
      }
      if(!raf.current)raf.current=requestAnimationFrame(draw)
    }
  }
  function interrupted(e:PointerEvent) {
    const c=contact.current
    if(c && (e.pointerId===c.id || e.pointerId===c.second?.id))cancel()
  }
  function handlers(){
    return {onPointerDown:down,onPointerMove:(e:PointerEvent)=>update(e),
      onPointerUp:(e:PointerEvent)=>update(e,true),onPointerCancel:interrupted,onLostPointerCapture:interrupted,
      onContextMenu:(e:React.MouseEvent)=>e.preventDefault()}
  }
  return {handlers,cancel,suspend,activate,holding,hint,zoomTo,busy:()=>!!contact.current,isPinching:()=>contact.current?.mode==='pinch'}
}
