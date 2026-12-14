import { useEffect, useRef, useState } from 'react'
import { isCapacitorNative } from '../../runtime'

// Native and browser events may arrive in either order, or both fire for
// the same transition. `pagehide` signals an immediate leave while brief
// visibility/app-state switches allow a short grace keep-alive.
export function useDesktopForeground(leave:(immediate:boolean)=>void){
  const active=useRef(!document.hidden)
  const [foreground,setForeground]=useState(active.current)
  const onLeave=useRef(leave)
  onLeave.current=leave
  useEffect(()=>{
    let shown=true,nativeActive=true,disposed=false
    const update=(immediate=false)=>{
      const next=shown&&nativeActive&&!document.hidden
      if(disposed)return
      if(next===active.current){
        if(!next&&immediate)onLeave.current(true)
        return
      }
      active.current=next
      if(!next)onLeave.current(immediate)
      setForeground(next)
    }
    const hide=()=>{shown=false;update(true)}
    const show=()=>{shown=true;update(false)}
    const onVis=()=>update(false)
    document.addEventListener('visibilitychange',onVis)
    window.addEventListener('pagehide',hide)
    window.addEventListener('pageshow',show)
    const app=isCapacitorNative()&&(window as any).Capacitor?.Plugins?.App
    const listener=app?.addListener?.('appStateChange',({isActive}:{isActive:boolean})=>{
      nativeActive=isActive
      update(false)
    })
    update(false)
    return ()=>{
      disposed=true
      document.removeEventListener('visibilitychange',onVis)
      window.removeEventListener('pagehide',hide)
      window.removeEventListener('pageshow',show)
      if(listener)void Promise.resolve(listener).then(handle=>handle.remove()).catch(()=>{})
    }
  },[])
  return {active,foreground}
}
