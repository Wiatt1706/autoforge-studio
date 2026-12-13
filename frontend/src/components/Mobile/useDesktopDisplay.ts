import { useEffect, useRef, useState, type RefObject } from 'react'

type OrientationControl = ScreenOrientation & {lock?:(mode:'landscape')=>Promise<void>}

// Fullscreen must be requested from a user gesture. WebViews that reject it
// can still use the same edge-to-edge layout without the normal header.
export function useDesktopDisplay(viewport:RefObject<HTMLDivElement>) {
  const [expanded,setExpanded]=useState(false)
  const [landscape,setLandscape]=useState(false)
  const [notice,setNotice]=useState('')
  const attempt=useRef(0)
  const rotated=useRef(false)
  const immersive=useRef(false)
  const timer=useRef(0)
  function explain(message:string){
    clearTimeout(timer.current)
    setNotice(message)
    timer.current=window.setTimeout(()=>setNotice(''),3400)
  }
  function unlock(){
    if(rotated.current){
      try{screen.orientation?.unlock()}catch{/* Already unlocked on exiting fullscreen. */}
      rotated.current=false
    }
    setLandscape(false)
  }
  function leave(){
    ++attempt.current
    immersive.current=false
    clearTimeout(timer.current)
    setNotice('')
    unlock()
    setExpanded(false)
    if(document.fullscreenElement && document.fullscreenElement===viewport.current){
      void document.exitFullscreen().catch(()=>{})
    }
  }
  async function enter(){
    const el=viewport.current
    if(!el)return
    const id=++attempt.current
    immersive.current=true
    setExpanded(true)
    if(document.fullscreenElement===el)return
    try{
      if(!el.requestFullscreen)throw Error()
      await el.requestFullscreen({navigationUI:'hide'})
      if(attempt.current!==id&&document.fullscreenElement===el&&!immersive.current)
        void document.exitFullscreen().catch(()=>{})
    }catch{
      if(attempt.current===id)explain('已铺满可用区域，当前浏览器会保留系统栏')
    }
  }
  async function rotate(){
    if(rotated.current){unlock();return}
    if(!expanded)await enter()
    const id=attempt.current
    if(!immersive.current)return
    try{
      const orientation=screen.orientation as OrientationControl
      if(!orientation?.lock)throw Error()
      await orientation.lock('landscape')
      if(attempt.current!==id){orientation.unlock();return}
      rotated.current=true
      setLandscape(true)
    }catch{
      if(attempt.current===id)explain('请开启手机自动旋转并横放，画面会自动适配')
    }
  }
  useEffect(()=>{
    const el=viewport.current
    function change(){
      if(immersive.current && document.fullscreenElement!==el)leave()
    }
    document.addEventListener('fullscreenchange',change)
    return ()=>{
      document.removeEventListener('fullscreenchange',change)
      ++attempt.current
      clearTimeout(timer.current)
      immersive.current=false
      if(rotated.current){try{screen.orientation?.unlock()}catch{/* Native exit */}}
      if(el && document.fullscreenElement===el)void document.exitFullscreen().catch(()=>{})
    }
  },[])
  return {expanded,enter,leave,rotate,landscape,explain,notice}
}
