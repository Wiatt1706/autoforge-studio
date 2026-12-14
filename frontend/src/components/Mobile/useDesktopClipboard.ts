import { useEffect, useRef, useState } from 'react'
import type { ClipboardFileItem, ClipboardImageItem, DesktopSample } from '../../api/desktopStream'
import type { DesktopTransfer } from '../../api/remote'
import { isCapacitorNative } from '../../runtime'
import { hapticSuccess } from './haptics'

const SYNC_KEY = 'runfold_clipboard_sync'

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

async function writePhone(value:string){
  const native=isCapacitorNative()&&(window as any).Capacitor?.Plugins?.Clipboard
  if(native)await native.write({string:value,label:'Runfold Sync'})
  else await navigator.clipboard.writeText(value)
}

async function readPhone():Promise<string>{
  const native=isCapacitorNative()&&(window as any).Capacitor?.Plugins?.Clipboard
  if(native){
    const res=await native.read().catch((error:Error)=>{
      if(error.message.includes('no data on the clipboard'))return {value:''}
      throw error
    })
    if(res.type&&!res.type.startsWith('text/'))return ''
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

export function useDesktopClipboard(
  send:(version:number)=>number,
  explain:(message:string)=>void,
  getTransfer:()=>DesktopTransfer|undefined,
  active:()=>boolean,
){
  const [allowed,setAllowed]=useState(false)
  const [fileTransfer,setFileTransfer]=useState(false)
  const [sync,setSync]=useState<boolean>(initialSyncPref)
  const [retry,setRetry]=useState(false)
  const [incoming,setIncoming]=useState<IncomingMedia|null>(null)
  const [progress,setProgress]=useState<TransferProgress|null>(null)
  const [uploaded,setUploaded]=useState<UploadedNotice|null>(null)
  const enabled=useRef<boolean>(sync)
  enabled.current=sync
  const seen=useRef<number>()
  const latest=useRef<number>()
  const pending=useRef(0)
  const held=useRef('')
  // Invalidate asynchronous reads and writes on a new session or permission change.
  const epoch=useRef(0)
  const phone=useRef<string>()
  const stamp=useRef<number>()
  const checking=useRef<Promise<boolean>>()
  const writing=useRef(false)
  const readable=useRef(false)
  const timer=useRef(0)
  const uploadedTimer=useRef(0)
  const busyTransfer=useRef(false)

  function clear(){
    clearTimeout(timer.current)
    pending.current=0
    held.current=''
    setRetry(false)
  }
  function pause(end=false){
    clear()
    seen.current=latest.current=undefined
    resetPhone()
    setIncoming(null)
    setProgress(null)
    if(end){
      clearTimeout(uploadedTimer.current)
      setUploaded(null)
      setAllowed(false)
      setFileTransfer(false)
    }
  }
  function resetPhone(){
    epoch.current++
    stamp.current=undefined
    phone.current=undefined
    checking.current=undefined
    writing.current=false
    readable.current=false
  }
  function toggle(){
    clear()
    resetPhone()
    seen.current=latest.current
    const next=!enabled.current
    enabled.current=next
    setSync(next)
    try{localStorage.setItem(SYNC_KEY,next?'1':'0')}catch{/* ignore */}
    // Only ask a browser for read permission after an explicit user action.
    if(next)void syncPhone(true)
  }

  async function writeWithFeedback(value:string, seq:number){
    if(!value||!enabled.current||pending.current!==seq)return
    if(!active()){clear();return}
    const id=epoch.current
    writing.current=true
    try{
      await writePhone(value)
      if(id!==epoch.current)return
      phone.current=value
      if(pending.current===seq)clear()
    }catch{
      if(id!==epoch.current||pending.current!==seq)return
      // Browsers may require a tap to write. Never expose the copied text.
      held.current=value
      setRetry(true)
      clearTimeout(timer.current)
      timer.current=window.setTimeout(clear,15000)
    }finally{
      if(id===epoch.current)writing.current=false
    }
  }
  function request(version:number){
    const seq=send(version)
    if(!seq)return
    pending.current=seq
    seen.current=version
    timer.current=window.setTimeout(clear,4000)
  }
  async function copy(){
    await writeWithFeedback(held.current,pending.current)
  }
  async function fetchLargeText(version:number,seq:number){
    const transfer=getTransfer()
    if(!transfer){clear();return}
    const id=epoch.current
    try{
      const res=await transfer.fetchClipboardText(version)
      if(epoch.current===id&&latest.current===version&&res.text)
        await writeWithFeedback(res.text,seq)
    }catch{
      if(epoch.current===id&&pending.current===seq)clear()
    }
  }

  async function pushToPc(content:string):Promise<boolean>{
    const transfer=getTransfer()
    if(!transfer||!content)return false
    try{
      const res=await transfer.pushClipboard(content,true)
      if(transfer!==getTransfer())return false
      if(res.version)seen.current=res.version
      if(!res.pasted)explain('电脑未能粘贴，请重试')
      return res.pasted
    }catch(e:any){
      explain(e?.message||'发送到电脑失败，请重试')
      return false
    }
  }

  async function checkPhone(explicit:boolean){
    const id=epoch.current
    const transfer=getTransfer()
    if(!transfer||!enabled.current||latest.current===undefined||writing.current)return true
    if(!active())return false
    let changed=false
    try{
      if(!isCapacitorNative()&&!readable.current&&!explicit){
        const perm=await navigator.permissions.query({name:'clipboard-read' as PermissionName})
        if(perm.state!=='granted'||id!==epoch.current)return true
        readable.current=true
      }
      // Android exposes a timestamp without accessing the clipboard payload.
      // An identical string copied again still counts as a new copy.
      const versions=isCapacitorNative()&&(window as any).Capacitor?.Plugins?.ClipVersion
      const clip=versions?await versions.current():undefined
      if(id!==epoch.current||!active()||writing.current)return false
      if(clip?.version!==undefined){
        if(stamp.current===undefined||stamp.current===clip.version||clip.own||!clip.text){
          stamp.current=clip.version
          return true
        }
      }
      if(!active())return false
      const value=await readPhone()
      if(id!==epoch.current||!active()||writing.current||transfer!==getTransfer())return false
      readable.current=true
      if((clip?.version===undefined&&phone.current===undefined)||!value){
        phone.current=value
        return true
      }
      if(clip?.version===undefined&&phone.current===value)return true
      clear()
      changed=true
      const res=await transfer.pushClipboard(value,false)
      if(id!==epoch.current||transfer!==getTransfer())return false
      stamp.current=clip?.version
      phone.current=value
      if(res.version)seen.current=res.version
      return true
    }catch{
      if(id!==epoch.current)return false
      if(explicit)explain('请允许访问剪贴板以同步手机复制的文字')
      // A browser without read permission can still paste the PC clipboard.
      return !changed
    }
  }
  function syncPhone(explicit=false){
    if(checking.current)return checking.current
    const work=checkPhone(explicit).finally(()=>{
      if(checking.current===work)checking.current=undefined
    })
    checking.current=work
    return work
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
    if(version===undefined){
      if(latest.current!==undefined)pause(true)
      return
    }
    latest.current=version
    if(seen.current===undefined){
      seen.current=version
      if(data.file_transfer)void syncPhone()
      return
    }
    if(pending.current&&seen.current!==version)clear()
    const result=data.clipboard_result
    if(result&&pending.current&&result.seq===pending.current){
      clearTimeout(timer.current)
      if(result.status==='ok'&&result.text){
        void writeWithFeedback(result.text,pending.current)
      }else if(result.status==='large'&&data.file_transfer){
        void fetchLargeText(version,pending.current)
      }else clear()
    }
    if(data.clipboard_self){
      seen.current=version
      return
    }
    if(version&&version!==seen.current){
      if(data.file_transfer&&!data.clipboard_kind)return
      if(data.clipboard_kind==='files'&&data.clipboard_files?.length){
        seen.current=version
        setIncoming({kind:'files',version,files:data.clipboard_files})
        return
      }
      if(data.clipboard_kind==='image'&&data.clipboard_image){
        seen.current=version
        setIncoming({kind:'image',version,image:data.clipboard_image})
        return
      }
      if(data.clipboard_kind==='empty'){
        seen.current=version
        return
      }
      if(enabled.current&&!busy&&!pending.current&&!checking.current&&!writing.current){
        setIncoming(null)
        request(version)
      }
    }
  }

  useEffect(()=>()=>{
    clearTimeout(timer.current)
    clearTimeout(uploadedTimer.current)
    resetPhone()
  },[])

  return {
    allowed,fileTransfer,sync,toggle,sample,pause,syncPhone,
    retry,copy,clear,pushToPc,
    incoming,dismissIncoming:()=>setIncoming(null),downloadIncoming,
    progress,uploadFiles,uploaded,dismissUploaded:()=>setUploaded(null),
  }
}
