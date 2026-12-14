import { req, resolveApiBase } from './client'
import { desktopStream } from './desktopStream'
import { clientRoute } from '../runtime'
import type { ActiveRunInfo } from '../types'

const local = { 'X-Runfold-Local': 'studio' }
export interface ShareStatus {
  pairing: boolean; paired: boolean; busy: boolean; code?: string; keyboard: boolean; shortcuts?: boolean
  direct: boolean; binding: string; turn: boolean; hotkey?: string; clipboard?:boolean
}
export const localShare = (action?: 'invite'|'permissions'|'disconnect'|'revoke',keyboard=true,direct=true,binding='',shortcuts=keyboard,clipboard=false) => req<ShareStatus>('/api/remote/local', {
  headers: local, cache: 'no-store', signal:AbortSignal.timeout(10000),
  ...(action ? {method:'POST', body: JSON.stringify({action,binding,keyboard,direct,shortcuts,clipboard})} : {}),
})

export function checkRun(run: ActiveRunInfo, signal?:AbortSignal) {
  const ticket = run.assistance
  if (!ticket || (ticket.retry && !window.confirm('该操作可能已生效。已确认可以再次执行此步骤？'))) {
    return Promise.resolve({ok: true})
  }
  return req<{ok:boolean}>('/api/remote/recheck/' + run.run_id, {
    method:'POST', headers: clientRoute.mobile ? {} : local, signal:signal??AbortSignal.timeout(15000),
    body: JSON.stringify({ticket:ticket.id, retry:ticket.retry}),
  })
}

const hex = (data: Uint8Array) => Array.from(data, n => n.toString(16).padStart(2,'0')).join('')
const importSecret = (secret:string) => crypto.subtle.importKey('raw',new TextEncoder().encode(secret),
  {name:'HMAC',hash:'SHA-256'},false,['sign'])

async function sign(key: CryptoKey, ...parts: string[]) {
  const bytes = await crypto.subtle.sign('HMAC', key, new TextEncoder().encode(parts.join('\n')))
  return hex(new Uint8Array(bytes))
}

// The native app keeps its origin when a PC switches between LAN and a public URL.
// IndexedDB can store a non-extractable CryptoKey without serializing it to JS.
function deviceStore(id:string, key?: CryptoKey | null): Promise<CryptoKey | undefined> {
  return new Promise((resolve,reject)=>{
    const open = indexedDB.open('runfold-remote',1)
    const fail = () => reject(new Error('当前浏览器无法保存设备密钥，请使用移动工作台或开启本地存储'))
    open.onerror = open.onblocked = fail
    open.onupgradeneeded = () => open.result.createObjectStore('devices')
    open.onsuccess = () => {
      const db = open.result
      try {
        const tx = db.transaction('devices',key===undefined?'readonly':'readwrite')
        const devices = tx.objectStore('devices')
        const read = key===undefined ? devices.get(id) : undefined
        if (key) devices.put(key,id)
        if (key===null) devices.delete(id)
        tx.oncomplete = () => resolve(read?.result)
        tx.onabort = tx.onerror = fail
      } catch { fail() }
      finally { db.close() }
    }
  })
}

type Target = {baseUrl:string;pin:string}
function post<T>(path:string, body:object, signal:AbortSignal, target?:Target) {
  const headers = target ? {'X-AutoForge-Pin':target.pin} : undefined
  return req<T>((target?.baseUrl||'')+'/api/remote/'+path,{
    method:'POST',signal,headers,body:JSON.stringify(body),cache:'no-store',redirect:'error',
  })
}

export function transientRemoteError(error:any){
  return error instanceof TypeError || error?.name==='TimeoutError' ||
    [408,423,502,503,504,520,522,523,524,530].includes(error?.status)
}

// Only device metadata, unused challenges and signed ICE configuration
// can be fetched again. Never replay a session claim, pair or input.
async function readRemote<T>(signal:AbortSignal, read:(attempt:AbortSignal)=>Promise<T>) {
  for(let i=0;;i++){
    signal.throwIfAborted()
    const ctrl=new AbortController()
    const cancel=()=>ctrl.abort()
    signal.addEventListener('abort',cancel,{once:true})
    const timer=setTimeout(cancel,i?6000:4000)
    try{
      return await read(ctrl.signal)
    }catch(e:any){
      if(signal.aborted||!navigator.onLine||i||(e.status&&!transientRemoteError(e))){
        if(!signal.aborted&&!e.status)throw new DOMException('电脑暂时没有响应，请检查网络或更新连接地址','TimeoutError')
        throw e
      }
    }finally{
      clearTimeout(timer)
      signal.removeEventListener('abort',cancel)
    }
    await new Promise(resolve=>setTimeout(resolve,350))
  }
}

interface Challenge { nonce:string; binding:string; derive_binding?:boolean;stream?:boolean;ice?:boolean;resume?:boolean }
const challenge = (signal:AbortSignal, target?:Target) => readRemote(signal,s=>post<Challenge>('challenge',{},s,target))

export async function deviceState(signal:AbortSignal) {
  const data=await readRemote(signal,s=>req<Pick<ShareStatus,'binding'|'turn'|'direct'|'pairing'>>('/api/remote/device',{
    signal:s,redirect:'error',cache:'no-store',
  }))
  return {...data,known:!!data.binding && !!await deviceStore(data.binding)}
}
export const forgetDevice = (binding:string) => deviceStore(binding,null)

export async function pairDevice(code:string, signal:AbortSignal, target?:Target) {
  if (!globalThis.crypto?.subtle || !globalThis.indexedDB)
    throw new Error('请用 Runfold 手机应用或 HTTPS 浏览器扫码连接')
  const {nonce,binding,derive_binding}=await challenge(signal,target)
  if(binding) {
    if(!await deviceStore(binding))throw new Error('电脑已绑定其他设备，请在电脑上核对授权')
    return
  }
  if(!/^[A-HJ-NP-Z2-9]{20}$/.test(code))throw new Error('请扫描电脑上的连接二维码')
  const client = hex(crypto.getRandomValues(new Uint8Array(32)))
  const secret = await importSecret(code)
  const key = await importSecret(await sign(secret,nonce,'device',client))
  const id = (await sign(secret,nonce,'binding',client)).slice(0,32)
  if(derive_binding)await deviceStore(id,key)
  let result
  try{
    result=await post<{binding:string;proof:string}>('pair',{
      nonce,client,proof:await sign(secret,nonce,'pair',client),
    },signal,target)
  }catch(e:any){
    // Do not replay the grant. Check whether the first reply was lost.
    if(derive_binding && !signal.aborted && (!e.status||e.status>=500)){
      const state=await challenge(signal,target).catch(()=>null)
      if(state?.binding===id)return
    }
    if(derive_binding && e.status>=400 && e.status<500)await forgetDevice(id)
    throw e
  }
  if((derive_binding && id!==result.binding) || result.proof!==await sign(key,nonce,'paired',result.binding))
    throw new Error('电脑身份校验失败，请重新扫码')
  if(!derive_binding)await deviceStore(result.binding,key)
}

async function credentials(code:string, signal:AbortSignal) {
  if(code)await pairDevice(code,signal)
  const {nonce,binding,stream,ice,resume}=await challenge(signal)
  if(!binding)throw new Error('请扫描电脑「连接手机」中的二维码')
  const key = await deviceStore(binding)
  if(!key) throw new Error('未找到这台电脑的设备密钥，请在电脑端核对绑定的手机')
  return {key,nonce,stream,ice,resume}
}

export async function requestPause(runId:string,code:string,signal:AbortSignal) {
  const {key,nonce} = await credentials(code,signal)
  await post('request/'+runId,{nonce,proof:await sign(key,nonce,'pause',runId)},signal)
}

interface PeerLink {
  kind:'rtc'
  resumeId:string
  local:boolean
  fallback?:()=>Promise<void>
  pc: RTCPeerConnection
  control: RTCDataChannel
  motion: RTCDataChannel
  close: () => Promise<void>
}

export type DesktopLink=PeerLink | (Awaited<ReturnType<typeof desktopStream>> & {resumeId:string;close:()=>Promise<void>})

function gather(pc: RTCPeerConnection, signal: AbortSignal, relayOnly:boolean): Promise<void> {
  if (pc.iceGatheringState === 'complete' || signal.aborted) return Promise.resolve()
  return new Promise(resolve => {
    // A non-trickle offer cannot acquire additional candidates after signing.
    // Give slow TURN connections extra time only if still missing a usable route.
    let timer:ReturnType<typeof setTimeout>
    const finish = () => {
      clearTimeout(timer)
      pc.removeEventListener('icegatheringstatechange', change)
      signal.removeEventListener('abort', finish)
      resolve()
    }
    const change = () => { if (pc.iceGatheringState === 'complete') finish() }
    timer=setTimeout(()=>{
      const sdp=pc.localDescription?.sdp||''
      if(relayOnly ? / typ relay\b/.test(sdp) : / typ (srflx|relay)\b/.test(sdp))finish()
      else timer=setTimeout(finish,3000)
    },4500)
    signal.addEventListener('abort', finish)
    pc.addEventListener('icegatheringstatechange', change)
  })
}

export async function connectDesktop(code: string, run: ActiveRunInfo | undefined, signal: AbortSignal,
  attach: (link: DesktopLink) => void, relayOnly = false, resume='', preferStream=false) {
  const {key,nonce,stream,ice:configured,resume:supported} = await credentials(code,signal)
  if(resume&&!supported)throw new Error('电脑端不支持恢复原连接，请手动重新连接')
  const resumeId=supported?(resume||nonce):''
  const continuity=resume?['resume',resume]:[]
  const run_id = run?.run_id || '', ticket = run?.assistance?.id || ''
  const proof=(...parts:string[])=>sign(key,nonce,...parts)
  let servers:RTCIceServer[]=[]
  const canStream=!!stream && !relayOnly
  let directStream=canStream&&(preferStream||!globalThis.RTCPeerConnection)
  if(!directStream&&configured!==false){
    const body={nonce,proof:await proof('ice')}
    const ice=await readRemote(signal,s=>post<{payload:string;proof:string}>('ice',body,s)).catch(e=>{
      if(signal.aborted||!canStream||!transientRemoteError(e))throw e
      return null
    })
    if(ice){
      if(ice.proof!==await proof('servers',ice.payload))throw new Error('无法确认电脑身份')
      servers=JSON.parse(ice.payload)
    }else directStream=true
  }
  signal.throwIfAborted()
  const endpoint=new URL(resolveApiBase()||'/',location.href)
  const local=/^(localhost|127\.|10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.|\[::1\])/.test(endpoint.hostname)
  let pc:RTCPeerConnection|undefined
  let control:RTCDataChannel|undefined
  let motion:RTCDataChannel|undefined
  let closing: Promise<void> | null = null
  let switched=false
  const close = () => {
    if (!closing) {
      try {
        if (!switched && control?.readyState === 'open') control.send(JSON.stringify({op:'close'}))
      } catch { /* The signed close also works if the media route is gone. */ }
      pc?.close()
      closing = proof('close').then(proof => req<void>('/api/remote/close',{
        method:'POST', body:JSON.stringify({nonce,proof}), keepalive:true, redirect:'error',
        signal:AbortSignal.timeout(5000),
      })).catch(()=>{})
    }
    return closing
  }
  async function startStream(upgrade=false){
    if(switched||signal.aborted)return
    switched=true
    if(pc){
      pc.onconnectionstatechange=pc.ontrack=null
      if(control)control.onclose=control.onmessage=null
      if(motion)motion.onclose=null
    }
    const connection=await desktopStream(nonce,proof,signal)
    signal.throwIfAborted()
    attach({...connection,close,resumeId,async start(render,fail){
      try{
        const response=await post<{proof:string}>('stream',{
          nonce,run_id,ticket,upgrade,resume,proof:upgrade?await proof('fallback'):await proof('stream',run_id,ticket,...continuity),
        },signal)
        if(response.proof!==await proof('stream-ready'))throw new Error('无法确认电脑身份')
        pc?.close()
        if(!signal.aborted)await connection.start(render,fail)
      }catch(e:any){
        if(!signal.aborted)fail(e.message||'无法连接兼容通道',transientRemoteError(e)||upgrade&&e.status===409)
      }
    }})
  }
  try {
    if(directStream||(canStream&&!local&&!servers.length)){
      await startStream()
      return
    }
    try{
      pc = new RTCPeerConnection({iceServers:servers,bundlePolicy:'max-bundle',
        iceTransportPolicy:relayOnly?'relay':'all'})
      control = pc.createDataChannel('control')
      motion = pc.createDataChannel('motion',{ordered:false,maxRetransmits:0})
      pc.addTransceiver('video',{direction:'recvonly'})
      await pc.setLocalDescription(await pc.createOffer())
    }catch(e){
      if(canStream&&!signal.aborted)return await startStream()
      throw e
    }
    signal.throwIfAborted()
    const current:PeerLink={kind:'rtc',pc,control,motion,close,local,resumeId}
    attach(current)
    await gather(pc,signal,relayOnly)
    signal.throwIfAborted()
    const sdp = pc.localDescription!.sdp
    if(relayOnly&&!/ typ relay\b/.test(sdp))throw new Error('未连上视频中继，请取消仅用中继，或检查电脑端 TURN 设置')
    if(!sdp.includes('a=candidate:')){
      if(canStream)return await startStream()
      throw new Error('未找到可用的视频连接，请检查网络后重试')
    }
    const answer = await post<{sdp:string; proof:string}>('offer',{
      nonce,run_id,ticket,sdp,resume,proof:await proof('offer',run_id,ticket,sdp,...continuity),
    },signal)
    if (answer.proof !== await proof('answer',answer.sdp)) throw new Error('连接应答校验失败')
    signal.throwIfAborted()
    if(canStream)current.fallback=()=>startStream(true)
    try{
      await pc.setRemoteDescription({type:'answer',sdp:answer.sdp})
    }catch(error){
      if(!canStream)throw error
      await startStream(true)
    }
  } catch (e) {
    void close()
    throw e
  }
}
