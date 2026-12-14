import { useEffect, useRef, useState } from 'react'
import type { DesktopSample } from '../../api/desktopStream'

type Pending={seq:number;prefix:string;timer:number}
const errors:Record<string,string>={
  paste_required:'远程窗口输入中文需要电脑授权组合键',
  clipboard:'电脑剪贴板不可用或内容已变，未粘贴',
  interrupted:'输入中断，可能已输入部分文字，请核对后再发',
  expired:'画面已过期或电脑正在操作，本次文字未输入',
  denied:'电脑未接受这段文字，请检查键盘权限与内容',
  failed:'未能完成输入，请核对电脑输入框和权限',
}

export function useDesktopText(send:(op:string,extra:object)=>number){
  const [draft,setDraft]=useState('')
  const queued=useRef<Array<()=>void>>([])
  const [sending,setSending]=useState(false)
  const [warning,setWarning]=useState('')
  const [confirmed,setConfirmed]=useState(false)
  const pending=useRef<Pending>()
  const value=useRef('')
  const composing=useRef(false)
  const deferred=useRef<DesktopSample['text_ack']>()

  function change(next:string){
    value.current=next
    setDraft(next)
    setWarning('')
  }
  function pause(){
    queued.current=[]
    composing.current=false
    if(pending.current)change(pending.current.prefix)
    else change('')
  }
  function stop(reason:string){
    clearTimeout(pending.current?.timer)
    pending.current=undefined
    deferred.current=undefined
    setSending(false)
    pause()
    setWarning(reason)
  }
  function ack(result:DesktopSample['text_ack']){
    setConfirmed(!!result)
    const entry=pending.current
    if(!result||!entry||entry.seq!==result.seq||result.status==='pending')return
    if(result.status!=='ok'){
      stop(errors[result.status]||'输入结果未知，请先核对电脑')
      return
    }
    clearTimeout(entry.timer)
    if(composing.current){deferred.current=result;return}
    pending.current=deferred.current=undefined
    setSending(false)
    if(value.current.startsWith(entry.prefix)){
      change(value.current.slice(entry.prefix.length))
      if(!value.current)queued.current.splice(0).forEach(run=>run())
    }else stop('输入期间文字发生变化，请核对后再发')
  }
  function compositionEnd(next:string){
    composing.current=false
    change(next)
    if(deferred.current)ack(deferred.current)
  }
  function submit(batch:boolean){
    const text=Array.from(value.current).slice(0,128).join('')
    if(!text||composing.current||pending.current)return
    if(!confirmed){
      if(batch)send('text',{text})
      else for(const key of text)if(!send('key',{key}))break
      stop('旧版电脑无法确认输入，请先核对')
      return
    }
    const seq=send('text',{text,mode:'auto'})
    if(!seq){stop('当前无法输入，请重试');return}
    setSending(true)
    setWarning('')
    pending.current={seq,prefix:text,timer:window.setTimeout(()=>{
      if(pending.current?.seq===seq)stop('未收到电脑确认，请先核对')
    },10000)}
  }
  function close(){
    composing.current=false
    if(deferred.current)ack(deferred.current)
    pause()
  }
  function disconnect(){
    close()
    if(pending.current){
      send('cancel_text',{target:pending.current.seq})
      stop('连接已断开，文字未确认，请核对后再发')
    }
    setConfirmed(false)
    pause()
  }
  useEffect(()=>()=>clearTimeout(pending.current?.timer),[])
  function afterText(action:()=>void){
    if(pending.current||value.current)queued.current.push(action)
    else action()
  }
  return {draft,change,pause,afterText,sending,warning,composing,
    compositionEnd,submit,ack,close,disconnect,busy:()=>!!pending.current}
}
