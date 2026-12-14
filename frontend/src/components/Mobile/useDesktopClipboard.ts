import { useEffect, useRef, useState } from 'react'
import type { DesktopSample } from '../../api/desktopStream'
import { isCapacitorNative } from '../../runtime'

const errors:Record<string,string>={
  empty:'电脑剪贴板中没有可复制的文字',
  large:'剪贴板文字超过 8 KB，请分段复制',
  changed:'电脑剪贴板已更新，请重新复制',
}

async function writePhone(value:string){
  const native=isCapacitorNative()&&(window as any).Capacitor?.Plugins?.Clipboard
  if(native)await native.write({string:value})
  else await navigator.clipboard.writeText(value)
}

// Only version numbers travel on heartbeats. An explicit request over the
// encrypted control channel fetches one version, never a clipboard history.
export function useDesktopClipboard(send:(version:number)=>number,explain:(message:string)=>void){
  const [allowed,setAllowed]=useState(false)
  const [sync,setSync]=useState(false)
  const [retry,setRetry]=useState(false)
  const enabled=useRef(false)
  const seen=useRef<number>()
  const latest=useRef<number>()
  const pending=useRef(0)
  const held=useRef('')
  const timer=useRef(0)
  function clear(){
    clearTimeout(timer.current)
    pending.current=0
    held.current=''
    setRetry(false)
  }
  function pause(end=false){
    clear()
    seen.current=latest.current=undefined
    if(end){
      enabled.current=false
      setSync(false)
      setAllowed(false)
    }
  }
  function toggle(){
    clear()
    seen.current=latest.current
    enabled.current=!enabled.current
    setSync(enabled.current)
    explain(enabled.current?'本次远控中新复制的文字将覆盖手机剪贴板':'已关闭剪贴板同步')
  }
  function request(manual=true){
    const version=latest.current
    if(!version||pending.current||document.hidden){
      if(manual)explain(pending.current?'正在读取电脑剪贴板':'电脑剪贴板暂不可用')
      return
    }
    const seq=send(version)
    if(!seq){
      if(manual)explain('画面未就绪或电脑正在操作，请稍后再试')
      return
    }
    clear()
    pending.current=seq
    seen.current=version
    timer.current=window.setTimeout(()=>{
      clear()
      explain('未收到剪贴板文字，请稍后再试')
    },4000)
  }
  async function copy(value=held.current){
    if(!value||document.hidden||!pending.current)return
    const seq=pending.current
    try{
      await writePhone(value)
      if(pending.current!==seq)return
      clear()
      explain('已复制到手机剪贴板')
    }catch{
      if(pending.current!==seq)return
      if(held.current){
        clear()
        explain('无法写入剪贴板，请检查浏览器权限或使用手机 App')
        return
      }
      // Some browsers require a user gesture at the exact time of writing.
      held.current=value
      setRetry(true)
      timer.current=window.setTimeout(clear,15000)
    }
  }
  function sample(data:DesktopSample,busy:boolean){
    const version=data.clipboard_version
    setAllowed(version!==undefined)
    if(version===undefined)return
    latest.current=version
    if(seen.current===undefined)seen.current=version
    const result=data.clipboard_result
    if(result&&pending.current&&result.seq===pending.current){
      clearTimeout(timer.current)
      if(result.status==='ok'&&result.text&&!busy&&seen.current===version)void copy(result.text)
      else{
        clear()
        explain(errors[result.status]||'未能复制，请稍后重试')
      }
    }
    if(enabled.current&&!busy&&!pending.current&&version&&version!==seen.current)request(false)
  }
  useEffect(()=>()=>clearTimeout(timer.current),[])
  return {allowed,sync,toggle,request,sample,pause,retry,copy,clear}
}
