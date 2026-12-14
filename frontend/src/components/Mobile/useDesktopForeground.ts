import { useEffect, useRef, useState } from 'react'
import { isCapacitorNative } from '../../runtime'

// Native and browser events may arrive in either order, or both fire for
// the same transition. Stop input synchronously, resume once both agree.
export function useDesktopForeground(leave:()=>void){
  const active=useRef(!document.hidden)
  const [foreground,setForeground]=useState(active.current)
  const onLeave=useRef(leave)
  onLeave.current=leave
  useEffect(()=>{
    let shown=true,nativeActive=true,disposed=false
    const update=()=>{
      const next=shown&&nativeActive&&!document.hidden
      if(disposed||next===active.current)return
      active.current=next
      if(!next)onLeave.current()
      setForeground(next)
    }
    const hide=()=>{shown=false;update()}
    const show=()=>{shown=true;update()}
    document.addEventListener('visibilitychange',update)
    window.addEventListener('pagehide',hide)
    window.addEventListener('pageshow',show)
    const app=isCapacitorNative()&&(window as any).Capacitor?.Plugins?.App
    const listener=app?.addListener?.('appStateChange',({isActive}:{isActive:boolean})=>{
      nativeActive=isActive
      update()
    })
    update()
    return ()=>{
      disposed=true
      document.removeEventListener('visibilitychange',update)
      window.removeEventListener('pagehide',hide)
      window.removeEventListener('pageshow',show)
      if(listener)void Promise.resolve(listener).then(handle=>handle.remove()).catch(()=>{})
    }
  },[])
  return {active,foreground}
}
