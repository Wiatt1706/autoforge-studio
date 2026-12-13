import { req } from './client'
import { clientRoute } from '../runtime'
import type { ActiveRunInfo } from '../types'

const local = { 'X-Runfold-Local': 'studio' }
export interface ShareStatus {
  pairing: boolean; paired: boolean; busy: boolean; code?: string; keyboard: boolean; shortcuts?: boolean
  direct: boolean; binding: string; turn: boolean; hotkey?: string
}
export const localShare = (action?: 'pair'|'disconnect'|'revoke',keyboard=false,direct=true) => req<ShareStatus>('/api/remote/local', {
  headers: local, cache: 'no-store', signal:AbortSignal.timeout(10000),
  ...(action ? {method:'POST', body: JSON.stringify({action,keyboard,direct,shortcuts:keyboard})} : {}),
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

function post<T>(path:string, body:object, signal:AbortSignal) {
  return req<T>('/api/remote/'+path,{method:'POST',signal,body:JSON.stringify(body),cache:'no-store',redirect:'error'})
}

interface Challenge { nonce:string; binding:string }
const challenge = (signal:AbortSignal) => post<Challenge>('challenge',{},signal)

export async function deviceState(signal:AbortSignal) {
  const data=await req<Pick<ShareStatus,'binding'|'turn'|'direct'|'pairing'>>('/api/remote/device',{
    signal,redirect:'error',cache:'no-store',
  })
  return {...data,known:!!data.binding && !!await deviceStore(data.binding)}
}
export const forgetDevice = (binding:string) => deviceStore(binding,null)

export async function pairDevice(code:string,signal:AbortSignal){
  await credentials(code,signal)
  return deviceState(signal)
}

async function credentials(code:string, signal:AbortSignal) {
  if (!globalThis.crypto?.subtle || !globalThis.RTCPeerConnection)
    throw new Error('请使用 Runfold 移动工作台或支持 WebRTC 的 HTTPS 浏览器')
  const {nonce,binding} = await challenge(signal)
  if (!binding) {
    if(!/^[A-Z2-9]{20}$/.test(code)) throw new Error('请输入电脑显示的 20 位一次性配对码')
    const client = hex(crypto.getRandomValues(new Uint8Array(32)))
    const secret = await importSecret(code)
    const key = await importSecret(await sign(secret,nonce,'device',client))
    const result = await post<{binding:string;proof:string}>('pair',{
      nonce,client,proof:await sign(secret,nonce,'pair',client),
    },signal)
    if(result.proof!==await sign(key,nonce,'paired',result.binding)) throw new Error('配对校验失败')
    await deviceStore(result.binding,key)
    const next = await challenge(signal)
    if (next.binding!==result.binding) throw new Error('电脑端已解除绑定')
    return {key,nonce:next.nonce}
  }
  const key = await deviceStore(binding)
  if(!key) throw new Error('未找到这台电脑的设备密钥，请在电脑端撤销原绑定后重新配对')
  return {key,nonce}
}

export async function requestPause(runId:string,code:string,signal:AbortSignal) {
  const {key,nonce} = await credentials(code,signal)
  await post('request/'+runId,{nonce,proof:await sign(key,nonce,'pause',runId)},signal)
}

export interface DesktopLink {
  pc: RTCPeerConnection
  control: RTCDataChannel
  motion: RTCDataChannel
  close: () => Promise<void>
}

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
  attach: (link: DesktopLink) => void, relayOnly = false) {
  const {key,nonce} = await credentials(code,signal)
  const ice = await post<{payload:string; proof:string}>('ice', {nonce,proof:await sign(key,nonce,'ice')},signal)
  if (ice.proof !== await sign(key,nonce,'servers',ice.payload)) throw new Error('无法确认电脑身份')
  signal.throwIfAborted()
  const pc = new RTCPeerConnection({iceServers:JSON.parse(ice.payload),bundlePolicy:'max-bundle',
    iceTransportPolicy:relayOnly?'relay':'all'})
  const control = pc.createDataChannel('control')
  const motion = pc.createDataChannel('motion',{ordered:false,maxRetransmits:0})
  let closing: Promise<void> | null = null
  const close = () => {
    if (!closing) {
      try {
        if (control.readyState === 'open') control.send(JSON.stringify({op:'close'}))
      } catch { /* The transport may have failed while closing. Still notify the host over HTTP. */ }
      pc.close()
      closing = sign(key,nonce,'close').then(proof => req<void>('/api/remote/close',{
        method:'POST', body:JSON.stringify({nonce,proof}), keepalive:true, redirect:'error',
        signal:AbortSignal.timeout(5000),
      })).catch(()=>{})
    }
    return closing
  }
  attach({pc,control,motion,close})
  try {
    pc.addTransceiver('video',{direction:'recvonly'})
    await pc.setLocalDescription(await pc.createOffer())
    await gather(pc,signal,relayOnly)
    signal.throwIfAborted()
    const sdp = pc.localDescription!.sdp
    if(relayOnly&&!/ typ relay\b/.test(sdp))throw new Error('未连上视频中继，请取消仅用中继，或检查电脑端 TURN 设置')
    if(!sdp.includes('a=candidate:'))throw new Error('未找到可用的视频连接，请检查网络后重试')
    const run_id = run?.run_id || '', ticket = run?.assistance?.id || ''
    const answer = await post<{sdp:string; proof:string}>('offer',{
      nonce,run_id,ticket,sdp,proof:await sign(key,nonce,'offer',run_id,ticket,sdp),
    },signal)
    if (answer.proof !== await sign(key,nonce,'answer',answer.sdp)) throw new Error('连接应答校验失败')
    signal.throwIfAborted()
    await pc.setRemoteDescription({type:'answer',sdp:answer.sdp})
  } catch (e) {
    void close()
    throw e
  }
}
