import { useRef, useState, type PointerEvent } from 'react'

type Point = { x:number; y:number }
type Part = 'left'|'right'|'pad'|'wheel'|'fine'
type Mode = 'direct'|'pan'|'point'|'hold'|'fine'|'wheel'|'pinch'|'toggle'|'left'|'right'
type Contact = {
  id:number; target:Element; mode:Mode; part?:Part; start:Point; last:Point; origin:Point; moved:boolean; time:number
  pending?:Point
  second?:{id:number; last:Point; distance:number; anchor:Point; offset:Point; zoom:number}
}
type Options = {
  live:boolean; zoom:number; pan:Point; width:number; height:number
  viewWidth:number; viewHeight:number; precision:boolean; pinCursor:boolean; aimOnly:boolean; point:()=>Point; fresh:()=>boolean
  send:(op:string, extra?:object)=>boolean; press:(right?:boolean)=>boolean
  togglePrecision:()=>void; middleClick:()=>void
  grip:(active:boolean)=>void; move:(pt:Point)=>void; view:(zoom:number, pan:Point)=>void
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
    opt.current.grip(false)
    setHint(undefined)
  }
  // Aiming is entirely local until release. A stale picture must stop a
  // real drag immediately, but need not pull a moving finger off its target.
  const aiming=()=>contact.current?.mode==='point'&&contact.current.moved
  const suspend=()=>{if(!aiming())cancel()}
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
    if(!o.live||!o.fresh()||!o.width||!o.height||e.button!==0)return
    const p=xy(e), current=contact.current
    if(current){
      if(current.target!==e.currentTarget || current.id===e.pointerId)return
      if(current.second || holding()){cancel();return}
      window.clearTimeout(timer.current)
      if(raf.current)cancelAnimationFrame(raf.current)
      raf.current=0
      e.currentTarget.setPointerCapture(e.pointerId)
      o.grip(false)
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
    const mode:Mode=part==='pad'?(o.precision?'fine':'point'):
      part==='fine'?'toggle':part??((o.zoom>1||e.pointerType==='touch')?'pan':'direct')
    if(mode==='direct'){
      const r=picture(e.currentTarget)
      if(p.x<r.left||p.x>r.right||p.y<r.top||p.y>r.bottom)return
    }
    const c:Contact={id:e.pointerId,target:e.currentTarget,mode,part,start:p,last:p,
      origin:mode==='pan'?o.pan:o.point(),moved:false,time:e.timeStamp}
    contact.current=c
    if(part==='pad'||part==='left'||part==='right')o.grip(true)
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
    if(!aiming()&&(!o.live || !o.fresh())){cancel();return}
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
        if(contact.current===c && opt.current.fresh())twoFinger(c)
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
      if(c.moved&&o.zoom>1){
        const pan=()=>{
          raf.current=0
          if(contact.current===c&&o.fresh())o.view(o.zoom,{
            x:c.origin.x-(c.last.x-c.start.x)/(o.width*o.zoom),
            y:c.origin.y-(c.last.y-c.start.y)/(o.height*o.zoom),
          })
        }
        if(final){cancelAnimationFrame(raf.current);pan()}
        else if(!raf.current)raf.current=requestAnimationFrame(pan)
      }
      if(final){
        clear()
        if(!c.moved && e.timeStamp-c.time<450){
          const r=picture(c.target)
          if(p.x>=r.left&&p.x<=r.right&&p.y>=r.top&&p.y<=r.bottom){
            o.move(relative(p,c.target))
            if(o.aimOnly&&e.pointerType==='touch')o.send('position')
            else click()
          }
        }
      }
      return
    }
    // Coalesce high-rate touch events to the display cadence. A pointerup
    // always commits its own coordinates synchronously, even before rAF.
    const project=(p:Point)=>{
      const o=opt.current
      if(c.mode==='direct'){
        o.move(relative(c.moved?p:c.start,c.target))
      }else{
        // One CSS pixel of finger travel moves the visible arrow one CSS pixel,
        // at any zoom. Fine dragging is the only intentionally slower mode.
        const gain=(c.mode==='fine' ? .36 : 1)/o.zoom
        const last=o.point()
        const next={x:clamp(last.x+(p.x-c.last.x)*gain/o.width),
          y:clamp(last.y+(p.y-c.last.y)*gain/o.height)}
        o.move(next)
        c.last=p
        if(o.zoom>1){
          // Follow the cursor only as it approaches an edge of the zoomed view.
          const follow=(v:number,origin:number,span:number)=>{
            const edge=span*.4/o.zoom
            return Math.max(v-edge,Math.min(v+edge,origin))
          }
          const x=follow(next.x,o.pan.x,o.viewWidth/o.width)
          const y=follow(next.y,o.pan.y,o.viewHeight/o.height)
          if(x!==o.pan.x||y!==o.pan.y)o.view(o.zoom,{x,y})
        }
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
      if(!raf.current)raf.current=requestAnimationFrame(()=>{
        raf.current=0
        if(contact.current!==c||!c.pending)return
        project(c.pending)
        if(holding())opt.current.send('move')
      })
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
