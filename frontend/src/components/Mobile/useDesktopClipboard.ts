import { useEffect, useRef, useState } from 'react'
import type { ClipboardFileItem, ClipboardImageItem, DesktopSample } from '../../api/desktopStream'
import type { DesktopTransfer } from '../../api/remote'
import { isCapacitorNative } from '../../runtime'
import { hapticSuccess } from './haptics'

const SYNC_KEY = 'runfold_clipboard_sync'

const errors:Record<string,string>={
  empty:'电脑剪贴板中没有可复制的文字',
  large:'剪贴板文字超过 8 KB，正在通过安全通道读取…',
  changed:'电脑剪贴板已更新，请重新复制',
}

export type IncomingMedia =
  | { kind: 'files'; version: number; files: ClipboardFileItem[] }
  | { kind: 'image'; version: number; image: ClipboardImageItem }

export type TransferProgress = {
  kind: 'upload' | 'download'
  name: string
  pct: number
}

export type UploadedNotice = {
  names: string[]
  folder: string
  clipboardCopied: boolean
}

export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B'
  if (bytes < 1024) return bytes + ' B'
  if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(bytes < 10 * 1024 ? 1 : 0) + ' KB'
  return (bytes / (1024 * 1024)).toFixed(1) + ' MB'
}

export function previewSnippet(text: string, limit = 26): string {
  const flat = text.replace(/\s+/g, ' ').trim()
  return flat.length > limit ? flat.slice(0, limit) + '…' : flat
}

async function writePhone(value:string){
  const native=isCapacitorNative()&&(window as any).Capacitor?.Plugins?.Clipboard
  if(native)await native.write({string:value})
  else await navigator.clipboard.writeText(value)
}

async function readPhone():Promise<string>{
  const native=isCapacitorNative()&&(window as any).Capacitor?.Plugins?.Clipboard
  if(native){
    const res=await native.read()
    return typeof res?.value==='string'?res.value:''
  }
  if(!navigator.clipboard?.readText)throw new Error('unsupported')
  return await navigator.clipboard.readText()
}

function triggerBrowserDownload(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename || 'download'
  a.style.display = 'none'
  document.body.appendChild(a)
  a.click()
  window.setTimeout(() => {
    URL.revokeObjectURL(url)
    a.remove()
  }, 1500)
}

function initialSyncPref(): boolean {
  try {
    return localStorage.getItem(SYNC_KEY) !== '0'
  } catch {
    return true
  }
}

// Auto-syncs PC clipboard by default when permitted, handles large text (>8KB),
// copied PC files/images, 1-tap Phone->PC paste, and chunked Phone->PC uploads.
export function useDesktopClipboard(
  send:(version:number)=>number,
  explain:(message:string)=>void,
  getTransfer:()=>DesktopTransfer|undefined,
){
  const [allowed,setAllowed]=useState(false)
  const [fileTransfer,setFileTransfer]=useState(false)
  const [sync,setSync]=useState<boolean>(initialSyncPref)
  const [retry,setRetry]=useState(false)
  const [retryPreview,setRetryPreview]=useState('')
  const [pcPreview,setPcPreview]=useState('')
  const [incoming,setIncoming]=useState<IncomingMedia|null>(null)
  const [phoneOffer,setPhoneOffer]=useState('')
  const [progress,setProgress]=useState<TransferProgress|null>(null)
  const [uploaded,setUploaded]=useState<UploadedNotice|null>(null)
  const enabled=useRef<boolean>(sync)
  enabled.current=sync
  const seen=useRef<number>()
  const latest=useRef<number>()
  const pending=useRef(0)
  const held=useRef('')
  const lastSyncedText=useRef('')
  const expectUntil=useRef(0)
  const timer=useRef(0)
  const uploadedTimer=useRef(0)
  const busyTransfer=useRef(false)

  function clear(){
    clearTimeout(timer.current)
    pending.current=0
    held.current=''
    setRetry(false)
    setRetryPreview('')
  }
  function pause(end=false){
    clear()
    seen.current=latest.current=undefined
    expectUntil.current=0
    setIncoming(null)
    setPhoneOffer('')
    setProgress(null)
    if(end){
      clearTimeout(uploadedTimer.current)
      setUploaded(null)
      setPcPreview('')
      setAllowed(false)
      setFileTransfer(false)
    }
  }
  function toggle(){
    clear()
    seen.current=latest.current
    const next=!enabled.current
    enabled.current=next
    setSync(next)
    try{localStorage.setItem(SYNC_KEY,next?'1':'0')}catch{/* ignore */}
    explain(next?'已开启剪贴板自动同步，电脑新复制内容将自动同步到手机':'已关闭自动同步，仍可随时手动获取')
  }
  function expectCopy(){
    // After pressing Ctrl+C / Ctrl+X on the mobile keyboard, automatically
    // bring the new PC clipboard content to the phone even if auto-sync is off.
    expectUntil.current=performance.now()+3000
  }

  async function writeWithFeedback(value:string, seq=0){
    if(!value||document.hidden)return
    lastSyncedText.current=value
    setPcPreview(previewSnippet(value, 24))
    try{
      await writePhone(value)
      if(seq && pending.current!==seq)return
      clear()
      hapticSuccess()
      explain('已复制到手机：'+previewSnippet(value, 22))
    }catch{
      if(seq && pending.current!==seq)return
      if(held.current&&seq){
        clear()
        explain('无法写入剪贴板，请检查浏览器权限或使用手机 App')
        return
      }
      // Some browsers require a user gesture at the exact time of writing.
      held.current=value
      pending.current=seq||-1
      setRetryPreview(previewSnippet(value, 20))
      setRetry(true)
      clearTimeout(timer.current)
      timer.current=window.setTimeout(clear,15000)
    }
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
    await writeWithFeedback(value, seq)
  }

  async function fetchLargeText(version:number){
    const transfer=getTransfer()
    if(!transfer)return
    try{
      const res=await transfer.fetchClipboardText(version)
      if(res.text)await writeWithFeedback(res.text, 0)
    }catch(e:any){
      explain(e?.message||'剪贴板文字过大，未能读取')
    }
  }

  async function pushToPc(text?:string, paste=true):Promise<boolean>{
    const transfer=getTransfer()
    if(!transfer){
      explain('当前连接不支持快速粘贴，请在输入框发送')
      return false
    }
    let content=text
    if(content===undefined){
      try{
        content=await readPhone()
      }catch{
        explain('浏览器限制读取手机剪贴板，请在输入框长按粘贴')
        return false
      }
    }
    if(!content){
      explain('手机剪贴板中没有可粘贴的文字')
      return false
    }
    try{
      const res=await transfer.pushClipboard(content, paste)
      lastSyncedText.current=content
      if(res.version)seen.current=res.version
      setPhoneOffer('')
      hapticSuccess()
      explain(paste&&res.pasted?'已将手机内容粘贴到电脑':'已写入电脑剪贴板，可直接按 Ctrl+V')
      return true
    }catch(e:any){
      explain(e?.message||'发送到电脑失败，请重试')
      return false
    }
  }

  async function checkNativePhoneClipboard(){
    if(!isCapacitorNative()||!allowed||document.hidden)return
    try{
      const text=await readPhone()
      if(text&&text!==lastSyncedText.current&&text.trim()){
        setPhoneOffer(text)
      }
    }catch{/* ignore native read failure */}
  }

  async function downloadIncoming(item?:ClipboardFileItem){
    const cur=incoming
    const transfer=getTransfer()
    if(!cur||!transfer||busyTransfer.current)return
    busyTransfer.current=true
    try{
      if(cur.kind==='image'){
        setProgress({kind:'download',name:'剪贴板图片.png',pct:0})
        const {blob,name}=await transfer.downloadClipboardItem(
          cur.image.id, cur.version, 0, 'clipboard.png',
          pct=>setProgress({kind:'download',name:'剪贴板图片.png',pct}),
        )
        triggerBrowserDownload(blob,name)
        setIncoming(null)
        hapticSuccess()
        explain('已保存电脑图片到手机')
      }else{
        const targets=item?[item]:cur.files
        for(const f of targets){
          setProgress({kind:'download',name:f.name,pct:0})
          const {blob,name}=await transfer.downloadClipboardItem(
            f.id, cur.version, f.size, f.name,
            pct=>setProgress({kind:'download',name:f.name,pct}),
          )
          triggerBrowserDownload(blob,name)
        }
        setIncoming(null)
        hapticSuccess()
        explain(targets.length>1?`已保存 ${targets.length} 个电脑文件`:`已保存 ${targets[0].name}`)
      }
    }catch(e:any){
      explain(e?.message||'下载电脑文件失败，请重试')
    }finally{
      busyTransfer.current=false
      setProgress(null)
    }
  }

  async function uploadFiles(fileList:FileList|File[], paste=false){
    const transfer=getTransfer()
    if(!transfer||busyTransfer.current)return
    const files=Array.from(fileList)
    if(!files.length)return
    if(files.length>20){
      explain('单次最多传输 20 个文件')
      return
    }
    const tooLarge=files.find(f=>f.size>100*1024*1024)
    if(tooLarge){
      explain(`${tooLarge.name} 超过 100 MB 传输上限`)
      return
    }
    busyTransfer.current=true
    setProgress({kind:'upload',name:files[0].name,pct:0})
    try{
      const res=await transfer.uploadFiles(files, paste, (pct, name)=>{
        setProgress({kind:'upload',name:name||files[0].name,pct})
      })
      if(res.version)seen.current=res.version
      hapticSuccess()
      if(paste&&res.pasted){
        explain(res.files.length>1?`已上传并粘贴 ${res.files.length} 个文件`:`已上传并粘贴 ${res.files[0]?.name||''}`)
      }else{
        clearTimeout(uploadedTimer.current)
        setUploaded({
          names:res.files.map(f=>f.name),
          folder:res.folder,
          clipboardCopied:res.clipboard_copied,
        })
        uploadedTimer.current=window.setTimeout(()=>setUploaded(null),14000)
        explain(res.clipboard_copied?'已传到电脑并加入剪贴板，可直接粘贴':'文件已保存到电脑下载目录')
      }
    }catch(e:any){
      explain(e?.message||'传输文件失败，请重试')
    }finally{
      busyTransfer.current=false
      setProgress(null)
    }
  }

  function sample(data:DesktopSample,busy:boolean){
    const version=data.clipboard_version
    setAllowed(version!==undefined)
    setFileTransfer(!!data.file_transfer)
    if(version===undefined)return
    latest.current=version
    if(seen.current===undefined){
      seen.current=version
      return
    }
    const result=data.clipboard_result
    if(result&&pending.current&&result.seq===pending.current){
      clearTimeout(timer.current)
      if(result.status==='ok'&&result.text&&!busy&&seen.current===version){
        void writeWithFeedback(result.text, pending.current)
      }else if(result.status==='large'&&data.file_transfer){
        clear()
        void fetchLargeText(version)
      }else{
        clear()
        explain(errors[result.status]||'未能复制，请稍后重试')
      }
    }
    if(data.clipboard_self){
      seen.current=version
      return
    }
    if(version&&version!==seen.current){
      const shouldSync=enabled.current||performance.now()<expectUntil.current
      if(data.clipboard_kind==='files'&&data.clipboard_files?.length){
        seen.current=version
        expectUntil.current=0
        setIncoming({kind:'files',version,files:data.clipboard_files})
        return
      }
      if(data.clipboard_kind==='image'&&data.clipboard_image){
        seen.current=version
        expectUntil.current=0
        setIncoming({kind:'image',version,image:data.clipboard_image})
        return
      }
      if(data.clipboard_kind==='empty'){
        seen.current=version
        return
      }
      // Text (or legacy PC without clipboard_kind): auto-sync when enabled or after Ctrl+C.
      if(shouldSync&&!busy&&!pending.current){
        expectUntil.current=0
        setIncoming(null)
        request(false)
      }
    }
  }

  useEffect(()=>()=>{
    clearTimeout(timer.current)
    clearTimeout(uploadedTimer.current)
  },[])

  return {
    allowed,fileTransfer,sync,toggle,request,sample,pause,
    retry,retryPreview,copy,clear,
    pcPreview,expectCopy,pushToPc,
    incoming,dismissIncoming:()=>setIncoming(null),downloadIncoming,
    phoneOffer,dismissPhoneOffer:()=>setPhoneOffer(''),checkNativePhoneClipboard,
    progress,uploadFiles,uploaded,dismissUploaded:()=>setUploaded(null),
  }
}
