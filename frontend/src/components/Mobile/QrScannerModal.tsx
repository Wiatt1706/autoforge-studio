import { useEffect, useRef, useState } from 'react'
import { Camera, CameraOff, ClipboardPaste, Image as ImageIcon, ScanLine, X } from 'lucide-react'
import { createPortal } from 'react-dom'
import './scanner.css'

interface Props {
  control?: boolean
  onDecoded: (text:string)=>void
  onClose: ()=>void
  onPaste?: ()=>void
}
type Detector = {detect:(image:HTMLCanvasElement)=>Promise<{rawValue:string}[]>}

// The camera is never mirrored or stretched. The square preview and decoder
// see the same center crop, even when the phone rotates.
function decoder(){
  const Native=(window as typeof window & {BarcodeDetector?:new(options:{formats:string[]})=>Detector}).BarcodeDetector
  let native:Detector|undefined, worker:Worker|undefined
  let disposed=false
  try{if(Native)native=new Native({formats:['qr_code']})}catch{/* Unsupported format */}
  const canvas=document.createElement('canvas')
  const ctx=canvas.getContext('2d',{willReadFrequently:true})!
  async function scan(source:HTMLVideoElement|HTMLImageElement){
    const photo=source instanceof HTMLImageElement
    const width=photo?source.naturalWidth:source.videoWidth
    const height=photo?source.naturalHeight:source.videoHeight
    const w=photo?width:Math.min(width,height)
    const h=photo?height:w
    const scale=Math.min(1,(photo?1400:448)/Math.max(w,h))
    const dw=Math.round(w*scale),dh=Math.round(h*scale)
    if(!dw||!dh)return ''
    if(canvas.width!==dw)canvas.width=dw
    if(canvas.height!==dh)canvas.height=dh
    ctx.drawImage(source,(width-w)/2,(height-h)/2,w,h,0,0,dw,dh)
    if(native){
      try{
        const hit=(await native.detect(canvas))[0]?.rawValue
        if(hit||!photo)return hit||''
      }catch{native=undefined}
    }
    if(disposed)return ''
    const pixels=ctx.getImageData(0,0,dw,dh)
    worker??=new Worker(new URL('./qr.worker.ts',import.meta.url),{type:'module'})
    return new Promise<string>((resolve,reject)=>{
      worker!.onmessage=e=>resolve(e.data)
      worker!.onerror=reject
      worker!.postMessage({pixels,photo},[pixels.data.buffer])
    })
  }
  return {scan,stop(){disposed=true;worker?.terminate()}}
}

export function QrScannerModal({onDecoded,onClose,onPaste,control=false}:Props){
  const video=useRef<HTMLVideoElement>(null)
  const file=useRef<HTMLInputElement>(null)
  const decoded=useRef(onDecoded)
  decoded.current=onDecoded
  const [retry,setRetry]=useState(0)
  const [photo,setPhoto]=useState<File>()
  const [ready,setReady]=useState(false)
  const [error,setError]=useState('')
  const [hint,setHint]=useState('')

  useEffect(()=>{
    const el=video.current!
    let active=true, timer=0, stream:MediaStream|undefined, last=-1
    const reader=decoder()
    function stop(){
      active=false
      clearTimeout(timer)
      reader.stop()
      stream?.getTracks().forEach(track=>track.stop())
      el.srcObject=null
    }
    function complete(code:string){
      if(!active)return
      stop()
      decoded.current(code)
    }
    async function scan(){
      if(!active)return
      const start=performance.now()
      if(el.readyState>=2 && el.currentTime!==last){
        last=el.currentTime
        try{
          const code=await reader.scan(el)
          if(code)return complete(code)
        }catch{
          if(active){setError('识别组件未能启动，请重试或粘贴连接链接');stop()}
          return
        }
      }
      // Single flight. Never queue frames behind a slow decoder.
      if(active)timer=window.setTimeout(scan,Math.max(60,175-(performance.now()-start)))
    }
    async function start(){
      setReady(false)
      setError('')
      if(photo)setHint('')
      if(photo){
        const url=URL.createObjectURL(photo)
        try{
          const image=new Image()
          image.src=url
          await image.decode()
          if(!active)return
          const code=await reader.scan(image)
          if(code)return complete(code)
          setHint('未找到二维码，请选择清晰完整的图片')
        }catch{if(active)setHint('图片读取失败，请换一张图片')}
        finally{URL.revokeObjectURL(url)}
        if(active)setPhoto(undefined)
        return
      }
      if(!navigator.mediaDevices?.getUserMedia){
        setError('此页面无法使用相机，请从相册选择二维码')
        return
      }
      try{
        stream=await navigator.mediaDevices.getUserMedia({audio:false,video:{
          facingMode:{ideal:'environment'},width:{ideal:960},height:{ideal:720},frameRate:{ideal:24,max:30},
        }})
        if(!active){stream.getTracks().forEach(track=>track.stop());return}
        el.srcObject=stream
        await el.play()
        if(!active)return
        setReady(true)
        void scan()
      }catch(e:any){
        if(active){
          setError(e.name==='NotAllowedError'?'请允许相机权限，或从相册选择二维码':'相机暂时不可用，请重试或从相册选择')
          stop()
        }
      }
    }
    const visibility=()=>{if(document.hidden)stop();else setRetry(n=>n+1)}
    document.addEventListener('visibilitychange',visibility)
    // Avoid requesting the camera twice during StrictMode's setup probe.
    if(!document.hidden)timer=window.setTimeout(start,0)
    return ()=>{document.removeEventListener('visibilitychange',visibility);stop()}
  },[photo,retry])

  return createPortal(<div role="dialog" aria-modal="true" aria-label="扫码连接" className="rf-scanner">
    <header><ScanLine size={21}/>扫一扫<button type="button" aria-label="关闭扫码" onClick={onClose}><X size={21}/></button></header>
    <main>
      <div className="rf-scan-window" data-active={ready}>
        <video ref={video} playsInline muted autoPlay/>
        {ready?<><i/><i/><i/><i/><span/></>:<div>{error?<CameraOff size={30}/>:<Camera size={30}/>}
          {error?<button onClick={()=>setRetry(n=>n+1)}>重试相机</button>:photo?'正在识别图片…':'正在打开相机…'}</div>}
      </div>
      <section>
        <h2>扫码连接电脑</h2>
        <p role="status">{hint||error||'将电脑「连接手机」中的二维码放入框内'}</p>
        <input ref={file} type="file" accept="image/*" hidden onChange={e=>{
          const picked=e.target.files?.[0]
          if(picked)setPhoto(picked)
          e.target.value=''
        }}/>
        <div><button type="button" onClick={()=>file.current?.click()}><ImageIcon size={18}/>从相册选择</button>
          <button type="button" onClick={onPaste||onClose}><ClipboardPaste size={18}/>{control?'手动输入':'粘贴链接'}</button></div>
      </section>
    </main>
  </div>,document.fullscreenElement||document.body)
}
