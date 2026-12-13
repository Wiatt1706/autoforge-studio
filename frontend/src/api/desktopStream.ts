import { getStoredPin, resolveApiBase } from './connection'

export type DesktopSample = {
  tick:number; keyboard:boolean; batch_text?:boolean; shortcuts:boolean; middle:boolean; x?:number; y?:number; local_pointer?:boolean; pointer_seq?:number
  image?:number; inline_ack?:boolean; profile?:'clear'|'balanced'|'economy'
  partial?:boolean; base?:number; patch?:[number,number]
}
type Ack={frame:number;tick:number;profile:string;idle:boolean;partial:boolean;local_pointer:boolean}
type Message={op:string;frame?:number;profile?:string;reuse?:boolean;idle?:boolean;tick?:number;partial?:boolean;auto?:boolean;local_pointer?:boolean}
type Receive=(bitmap:ImageBitmap|null,data:DesktopSample,network:string,bytes:number)=>void
type Sign=(...parts:string[])=>Promise<string>
const encoder=new TextEncoder()
const decoder=new TextDecoder()
const derive=async(sign:Sign,label:string,usage:KeyUsage)=>{
  const bytes=Uint8Array.from((await sign(label)).match(/../g)!,s=>parseInt(s,16))
  return crypto.subtle.importKey('raw',bytes,'AES-GCM',false,[usage])
}

// Authenticated binary frames use a distinct key for each direction. Counters
// never reset when a proxy drops the WebSocket and the session resumes on HTTP.
export async function desktopStream(nonce:string,sign:Sign,signal:AbortSignal) {
  const [video,input]=await Promise.all([derive(sign,'frames','decrypt'),derive(sign,'inputs','encrypt')])
  signal.throwIfAborted()
  const base=new URL(resolveApiBase()+'/api/remote/',location.href)
  const pin=getStoredPin()
  let ws:WebSocket|undefined
  let closed=false, polling=false, sending=false
  let index=0, sent=0, received=0, count=0, fps=0, measured=performance.now(), stable=0
  let profile='clear', lastImage=0, idle=false, inlineAck=false, partial=false, bytes=0
  let width=0, height=0, slow=0
  let heartbeat:Ack|undefined
  let retry=0, timeout=0
  let render:Receive, fail:(msg:string)=>void
  let queue:Message[]=[]
  const stop=()=>{
    closed=true
    clearTimeout(timeout)
    clearTimeout(retry)
    queue=[]
    ws?.close()
  }
  const discard=()=>{queue=[];heartbeat=undefined}
  window.addEventListener('offline',discard)
  signal.addEventListener('abort',()=>{
    window.removeEventListener('offline',discard)
    stop()
  },{once:true})

  async function post(path:string,body:BodyInit,type:string){
    const controller=new AbortController()
    const cancel=()=>controller.abort()
    const limit=setTimeout(cancel,2500)
    signal.addEventListener('abort',cancel,{once:true})
    try{
      const response=await fetch(new URL(path,base),{
        method:'POST',body,signal:controller.signal,cache:'no-store',redirect:'error',
        headers:{'Content-Type':type,'X-AutoForge-Pin':pin},
      })
      if([401,403,409].includes(response.status))throw new Error('ended')
      if(!response.ok)throw new Error('network')
      return await response.arrayBuffer()
    }finally{
      clearTimeout(limit)
      signal.removeEventListener('abort',cancel)
    }
  }

  async function display(raw:ArrayBuffer){
    if(closed)return
    bytes+=raw.byteLength
    const iv=new Uint8Array(raw,0,12)
    const frame=new DataView(raw).getUint32(8)
    if(frame<=received)return
    const data=await crypto.subtle.decrypt({name:'AES-GCM',iv},video,new Uint8Array(raw,12))
    const split=new Uint8Array(data).indexOf(10)
    const meta:DesktopSample=JSON.parse(decoder.decode(new Uint8Array(data,0,split)))
    const jpg=data.slice(split+1)
    // An authenticated no-change packet only validates the exact image
    // already drawn. Missing or out-of-order canvases must stay stale.
    if(!jpg.byteLength&&(!lastImage||lastImage!==meta.image||meta.patch))return
    if(meta.patch && (!lastImage||meta.base!==lastImage))return
    const image=jpg.byteLength?await createImageBitmap(new Blob([jpg],{type:'image/jpeg'})):null
    try{
      if(closed||frame<=received)return
      // Decrypt and decode are asynchronous. Re-check the exact base at
      // presentation time, including after a WebSocket-to-HTTP switch.
      if(meta.patch){
        const [x,y]=meta.patch
        if(!image||!meta.image||meta.base!==lastImage||!Number.isInteger(x)||!Number.isInteger(y)
          ||x<0||y<0||x+image.width>width||y+image.height>height)return
      }else if(image){
        width=image.width
        height=image.height
      }else if(lastImage!==meta.image)return
      inlineAck=!!meta.inline_ack
      partial=!!meta.partial
      if(image)lastImage=meta.image||0
      received=frame
      count++
      const elapsed=performance.now()-measured
      if(elapsed>=1500){
        fps=Math.round(1000*count/elapsed)
        measured=performance.now()
        count=0
        if(!idle){
          // Wait for sustained pressure. A slow connection must not
          // automatically force the user into the explicit data saver.
          if(fps<5){
            stable=0
            if(++slow>=2)profile='balanced'
          }else{
            slow=0
            if(fps>=8 && ++stable>=4)profile='clear'
            if(fps<8)stable=0
          }
        }
      }
      render(image,meta,(polling?'HTTP':'WebSocket')+' · '+width+'×'+height+(fps?' · '+fps+' fps':''),bytes)
    }finally{image?.close()}
  }

  async function pull(){
    if(closed)return
    if(!navigator.onLine){retry=window.setTimeout(pull,350);return}
    const current=++index
    try{
      // Send only authenticated frame/quality metadata on the next pull.
      // Gestures, keys and pointer coordinates stay on the encrypted path.
      const ack=heartbeat
      heartbeat=undefined
      const fields=ack?[String(ack.frame),String(ack.tick),ack.profile,ack.idle?'1':'0']:[]
      if(ack?.partial)fields.push('partial')
      if(ack?.local_pointer)fields.push('local_pointer')
      const proof=await sign('poll',String(current),...fields)
      if(closed)return
      const raw=await post('frame',JSON.stringify({nonce,index:current,proof,...ack}),'application/json')
      await display(raw)
      if(!closed)void pull()
    }catch(e:any){
      if(closed)return
      if(e.message==='ended')fail('电脑已结束连接，请检查设备授权')
      else if(e.name==='OperationError')fail('画面校验失败，已停止控制')
      else retry=window.setTimeout(pull,350)
    }
  }

  function useHttp(){
    if(closed||polling)return
    polling=true
    clearTimeout(timeout)
    ws?.close()
    void pull()
  }

  async function flush(){
    if(sending||closed||!queue.length)return
    sending=true
    const batch=queue
    queue=[]
    const iv=new Uint8Array(12)
    new DataView(iv.buffer).setUint32(8,++sent)
    try{
      const body=await crypto.subtle.encrypt({name:'AES-GCM',iv},input,encoder.encode(JSON.stringify(batch)))
      if(closed)return
      const packet=new Blob([iv,body])
      if(!polling && ws?.readyState===WebSocket.OPEN)ws.send(packet)
      else await post('input',new Blob([nonce,packet]),'application/octet-stream')
    }catch(e:any){
      // A write may already have reached the desktop. Discard the whole
      // batch, including any pending motion. Never replay a key or click.
      queue=[]
      if(!closed && e.message==='ended')fail('电脑已结束连接，请检查设备授权')
      else if(!closed)useHttp()
    }finally{
      sending=false
      if(queue.length)void flush()
    }
  }
  function send(message:Message){
    if(closed||!navigator.onLine||queue.length>=112)return false
    const op=message.op
    if(op==='alive'){
      message.frame=received
      message.reuse=true
      message.partial=partial
      message.profile=message.auto?profile:message.profile||'balanced'
      if(idle!==!!message.idle){
        idle=!!message.idle
        count=stable=slow=0
        measured=performance.now()
      }
      if(polling&&inlineAck&&message.tick){
        heartbeat={frame:received,tick:message.tick,profile:message.profile,idle,partial,local_pointer:!!message.local_pointer}
        return true
      }
    }
    if(['hover','move','alive','hold'].includes(op) && queue[queue.length-1]?.op===op)queue.pop()
    if(!polling && (ws?.bufferedAmount||0)>4096 && (op==='hover'||op==='move'))return false
    queue.push(message)
    queueMicrotask(flush)
    return true
  }
  async function start(onFrame:Receive,onError:(msg:string)=>void){
    render=onFrame
    fail=onError
    if(closed)return
    // The deployed cloud relay forwards HTTP, not arbitrary WebSockets.
    if(base.pathname.startsWith('/d/'))return useHttp()
    try{
      const proof=await sign('socket')
      if(closed)return
      const url=new URL('stream',base)
      url.protocol=base.protocol==='https:'?'wss:':'ws:'
      ws=new WebSocket(url)
      ws.binaryType='arraybuffer'
      ws.onopen=()=>ws?.send(JSON.stringify({nonce,proof}))
      ws.onmessage=event=>{
        clearTimeout(timeout)
        if(!closed&&!polling){
          timeout=window.setTimeout(useHttp,2200)
          void display(event.data).catch(()=>{if(!closed)fail('桌面画面解码或校验失败')})
        }
      }
      ws.onclose=useHttp
      timeout=window.setTimeout(useHttp,2200)
    }catch{useHttp()}
  }
  return {kind:'stream' as const,send,start}
}
