import { useEffect, useRef, useState } from 'react'
import type { DesktopSample } from '../../api/desktopStream'

type Mode='auto'|'keys'|'paste'
type Pending={seq:number;prefix:string;timer:number}
const errors:Record<string,string>={
  paste_required:'远程窗口输入中文或特殊符号，请选择「远程粘贴」',
  clipboard:'电脑剪贴板不可用或内容已变，未粘贴',
  interrupted:'输入中断，可能已输入部分文字，请核对后再发',
  expired:'画面已过期或电脑正在操作，本次文字未输入',
  denied:'电脑未接受这段文字，请检查键盘权限与内容',
  failed:'未能完成输入，请核对电脑输入框和权限',
}

// Drafts stay in memory while the keyboard is collapsed or the route changes.
// Only an acknowledgement of this exact sequence may remove its prefix.
export function useDesktopText(send:(op:string,extra:object)=>number){
  const [draft,setDraft]=useState('')
  const [mode,setMode]=useState<Mode>('auto')
  const [realtime,setRealtime]=useState(false)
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
  function stop(reason:string){
    clearTimeout(pending.current?.timer)
    pending.current=undefined
    deferred.current=undefined
    setSending(false)
    setRealtime(false)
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
    }else stop('发送期间草稿发生变化，已保留，请核对后再发')
  }
  function compositionEnd(next:string){
    composing.current=false
    change(next)
    if(deferred.current)ack(deferred.current)
  }
  function submit(batch:boolean, fastPaste?:(text:string)=>Promise<boolean>){
    const text=value.current
    if(!text||composing.current||pending.current)return
    const multiline=/[\r\n\t]/.test(text)
    const length=Array.from(text).length
    if((multiline||(mode==='paste'&&length>128))&&fastPaste){
      setSending(true)
      setWarning('')
      void fastPaste(text).then(ok=>{
        setSending(false)
        if(ok&&value.current.startsWith(text))change(value.current.slice(text.length))
      })
      return
    }
    if(length>128){
      stop('每次最多输入 128 个字符，已保留完整草稿，请分段发送或用「粘贴手机」')
      return
    }
    if(!confirmed){
      if(batch)send('text',{text})
      else for(const key of text)if(!send('key',{key}))break
      stop('旧版电脑无法确认输入，已保留草稿，请先核对')
      return
    }
    const seq=send('text',{text,mode})
    if(!seq){stop('当前无法输入，已保留草稿');return}
    setSending(true)
    setWarning('')
    pending.current={seq,prefix:text,timer:window.setTimeout(()=>{
      if(pending.current?.seq===seq)stop('未收到电脑确认，已保留草稿，请先核对')
    },10000)}
  }
  function close(){
    composing.current=false
    if(deferred.current)ack(deferred.current)
    setRealtime(false)
    if(pending.current)send('cancel_text',{target:pending.current.seq})
  }
  function disconnect(){
    close()
    if(pending.current)stop('连接已断开，文字未确认，请核对后再发')
    setConfirmed(false)
    setMode('auto')
  }
  useEffect(()=>()=>clearTimeout(pending.current?.timer),[])
  return {draft,change,mode,setMode,realtime,setRealtime,confirmed,sending,warning,composing,
    compositionEnd,submit,ack,close,disconnect,busy:()=>!!pending.current}
}
