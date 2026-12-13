import { useEffect, useRef, useState } from 'react'
import { createEventSocket, req } from '../../api/client'
import type { ApprovalItem, DataPool, DashboardStats, RunLogEntry, Workflow } from '../../types'

type View = 'approvals'|'pools'|'workers'|'monitor'
export type Launcher = Pick<Workflow,'id'|'name'|'description'> & {step_count:number}
export type PoolPreview = Omit<DataPool,'items'> & {
  page?:number; pages?:number
  items?:Pick<NonNullable<DataPool['items']>[number],'id'|'raw_text'|'status'>[]
}
type Snapshot = {
  stats:DashboardStats; approvals?:ApprovalItem[]; workflows?:Launcher[]; pools?:DataPool[]; pool?:PoolPreview|null
}
type Options = {
  enabled:boolean; suspended:boolean; view:View; poolId?:string; poolPage?:number
  apply:(data:Snapshot)=>void
  onPin:()=>void
  onAlert:(type:string,data:any)=>void
  onLogs:(batch:RunLogEntry[])=>void
}

async function legacySnapshot(view:View,poolId:string|undefined,signal:AbortSignal):Promise<Snapshot>{
  const get=<T,>(url:string)=>req<T>(url,{signal,cache:'no-store'})
  const [stats, extra]=await Promise.all([get<DashboardStats>('/api/runs/stats'),
    (async()=>{
      if(view==='approvals')return {approvals:await get<ApprovalItem[]>('/api/approvals')}
      if(view==='workers'){
        const rows=await get<Workflow[]>('/api/workflows')
        return {workflows:rows.map(({id,name,description,steps})=>({id,name,description,step_count:steps.length}))}
      }
      if(view==='pools')return poolId?{pool:await get<DataPool>('/api/pools/'+encodeURIComponent(poolId))}:
        {pools:await get<DataPool[]>('/api/pools')}
      return {}
    })()
  ])
  return {stats,...extra}
}

const backoff=(failures:number)=>Math.round(Math.min(30000,1000*2**Math.min(failures,5))*(.8+.4*Math.random()))

// Retain one event socket across tab and pool changes. A snapshot always belongs
// to the exact view that requested it, even when a mobile network stalls.
export function useMobileSync(options:Options){
  const opts=useRef(options)
  opts.current=options
  const [online,setOnline]=useState(navigator.onLine)
  const [httpOk,setHttpOk]=useState(false)
  const [failed,setFailed]=useState(false)
  const [events,setEvents]=useState(false)
  const [syncing,setSyncing]=useState(false)
  const [lastSync,setLastSync]=useState(0)
  const driver=useRef<{sync:(manual?:boolean)=>Promise<boolean>; cancel:()=>void}>()
  const refreshAll=()=>driver.current?.sync(true) ?? Promise.resolve(false)

  useEffect(()=>{
    if(!options.enabled)return
    let stopped=false, locked=false, legacy=false, needsSync=false, hasSocket=false, heartbeat=false
    let failures=0, socketFailures=0, lastMessage=0, onceConnected=false
    let request:AbortController|undefined, socket:WebSocket|undefined
    let poll:number, reconnect:number, watchdog:number, debounce:number, batch:number
    let pendingLogs:RunLogEntry[]=[]
    const foreground=()=>!stopped && !document.hidden && navigator.onLine
    const cancel=()=>{
      clearTimeout(poll)
      clearTimeout(debounce)
      debounce=0
      needsSync=false
      request?.abort()
      request=undefined
      if(!stopped)setSyncing(false)
    }
    function queueSync() {
      if(!foreground() || locked || opts.current.suspended)return
      if(request){needsSync=true;return}
      if(debounce)return
      clearTimeout(poll)
      debounce=window.setTimeout(()=>{debounce=0;void sync()},140)
    }
    async function sync(manual=false):Promise<boolean>{
      const {view,poolId,poolPage,suspended}=opts.current
      if(!foreground() || suspended || (locked&&!manual))return false
      if(manual){locked=false;cancel()}
      if(request){needsSync=true;return false}
      clearTimeout(poll)
      clearTimeout(debounce)
      debounce=0
      const ctrl=new AbortController()
      request=ctrl
      const timeout=window.setTimeout(()=>ctrl.abort(),9000)
      const params=new URLSearchParams({view})
      if(view==='pools' && poolId)params.set('pool_id',poolId)
      if(poolId && poolPage)params.set('pool_page',String(poolPage))
      let active=false
      if(manual)setSyncing(true)
      try{
        let data:Snapshot
        try{
          data=legacy ? await legacySnapshot(view,poolId,ctrl.signal) :
            await req<Snapshot>('/api/runs/mobile?'+params,{signal:ctrl.signal,cache:'no-store'})
        }catch(e:any){
          if(legacy || e.status!==404)throw e
          legacy=true
          data=await legacySnapshot(view,poolId,ctrl.signal)
        }
        if(request!==ctrl || stopped || ctrl.signal.aborted || view!==opts.current.view ||
           poolId!==opts.current.poolId || poolPage!==opts.current.poolPage)return false
        if(!data?.stats || !Array.isArray(data.stats.active_runs))throw new Error('设备响应无效')
        failures=0
        active=!!data.stats.active_runs.length
        opts.current.apply(data)
        setLastSync(Date.now())
        setHttpOk(true)
        setFailed(false)
        if(!socket && !reconnect) connect()
        return true
      }catch(e:any){
        if(request!==ctrl || stopped)return false
        failures++
        setFailed(true)
        setHttpOk(false)
        if(e?.status===401 || e?.pinRequired){
          locked=true
          closeSocket()
          opts.current.onPin()
        }
        return false
      }finally{
        clearTimeout(timeout)
        if(request===ctrl){
          request=undefined
          setSyncing(false)
          const again=needsSync
          needsSync=false
          if(!locked && foreground() && !opts.current.suspended){
            const delay=failures?backoff(failures):again?150:active?4000:hasSocket&&heartbeat?20000:6000
            poll=window.setTimeout(()=>void sync(),delay)
          }
        }
      }
    }

    function closeSocket(){
      clearTimeout(reconnect)
      reconnect=0
      clearInterval(watchdog)
      const old=socket
      socket=undefined
      hasSocket=heartbeat=false
      if(old){
        old.onopen=old.onclose=old.onmessage=old.onerror=null
        old.close()
      }
      if(!stopped)setEvents(false)
    }
    function retrySocket(){
      closeSocket()
      if(!foreground() || locked)return
      reconnect=window.setTimeout(connect,backoff(socketFailures++))
      queueSync()
    }
    function connect(){
      reconnect=0
      if(socket || !foreground() || locked)return
      lastMessage=performance.now()
      try{
        const ws=createEventSocket(evt=>{
          if(stopped||ws!==socket)return
          lastMessage=performance.now()
          socketFailures=0
          if(evt.type==='hello'){heartbeat=!!evt.heartbeat;return}
          if(evt.type==='pong')return
          if(evt.type==='run_log'){
            if(opts.current.suspended || document.hidden)return
            pendingLogs.push(evt.data)
            if(pendingLogs.length>120)pendingLogs.shift()
            if(!batch)batch=window.setTimeout(()=>{
              batch=0
              opts.current.onLogs(pendingLogs)
              pendingLogs=[]
            },250)
            return
          }
          if(evt.type==='assist_created'||evt.type==='approval_created'){
            opts.current.onAlert(evt.type,evt.data)
            queueSync()
          }else if(['approval_resolved','pool_updated','run_finished','run_started','queue_updated',
                   'sync_required','remote_changed','assist_changed'].includes(evt.type))queueSync()
        },true)
        socket=ws
        ws.onopen=()=>{
          if(ws!==socket)return
          hasSocket=true
          lastMessage=performance.now()
          setEvents(true)
          if(onceConnected)queueSync()
          onceConnected=true
        }
        ws.onclose=ws.onerror=()=>{if(socket===ws)retrySocket()}
        watchdog=window.setInterval(()=>{
          if(!foreground()||ws!==socket)return
          const silence=performance.now()-lastMessage
          if((!hasSocket&&silence>10000)||(heartbeat&&silence>24000)){retrySocket();return}
          if(hasSocket&&heartbeat&&silence>7000){
            try {ws.send('ping')}catch{retrySocket()}
          }
        },4000)
      }catch{retrySocket()}
    }
    function lost(){
      cancel()
      closeSocket()
      setOnline(false)
      setHttpOk(false)
    }
    function resume(){
      if(!foreground())return
      setOnline(true)
      failures=socketFailures=0
      if(socket&&(!hasSocket || performance.now()-lastMessage>12000))closeSocket()
      if(!socket){clearTimeout(reconnect);connect()}
      if(!request)void sync()
    }
    function visibility(){
      if(document.hidden)cancel()
      else resume()
    }
    function restored(e:PageTransitionEvent){if(e.persisted)resume()}
    // Keep an already-open socket for background alerts, but stop polling
    // and reconnect attempts until the phone returns to the foreground.
    driver.current={sync,cancel}
    connect()
    window.addEventListener('offline',lost)
    window.addEventListener('online',resume)
    window.addEventListener('pageshow',restored)
    document.addEventListener('visibilitychange',visibility)
    return ()=>{
      stopped=true
      driver.current=undefined
      cancel()
      clearTimeout(batch)
      closeSocket()
      window.removeEventListener('offline',lost)
      window.removeEventListener('online',resume)
      window.removeEventListener('pageshow',restored)
      document.removeEventListener('visibilitychange',visibility)
    }
  },[options.enabled])

  useEffect(()=>{
    const current=driver.current
    if(!current)return
    if(!options.suspended)void current.sync()
    return current.cancel
  },[options.view,options.poolId,options.poolPage,options.suspended,options.enabled])

  return {online,httpOk,events,lastSync,syncing,failed,refreshAll}
}
