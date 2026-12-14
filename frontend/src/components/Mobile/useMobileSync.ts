import { useCallback, useEffect, useRef, useState } from 'react'
import { createEventSocket, req, type SavedPCHost } from '../../api/client'
import type { ApprovalItem, DataPool, DashboardStats, RunLogEntry, RunRecord, Schedule, Workflow } from '../../types'

export type DeviceTab = 'approvals' | 'pools' | 'workers' | 'monitor' | 'schedules'
export type DevicePage = {
  id: string
  tab: DeviceTab
  focus?: string
  workflowId?: string
  poolId?: string
  poolPage?: number
}
type View = DeviceTab | 'summary'
type Query = { view: View; poolId?: string; poolPage?: number; suspended?: boolean }
export type DeviceAlert = (host: SavedPCHost, type: string, data: { title?: string; prompt?: string; message?: string }) => void
export type Task = Pick<Schedule, 'id' | 'name' | 'workflow_id' | 'workflow_name' | 'trigger_type'
  | 'cron_expr' | 'interval_seconds' | 'run_at' | 'enabled' | 'next_run_at' | 'last_run_at'>
export type Launcher = Pick<Workflow,'id'|'name'|'description'> & {step_count:number}
export type PoolPreview = Omit<DataPool,'items'> & {
  page?:number; pages?:number
  items?:Pick<NonNullable<DataPool['items']>[number],'id'|'raw_text'|'status'>[]
}

export type Notice = Pick<ApprovalItem, 'id' | 'title' | 'status' | 'workflow_name' | 'created_at'>
type Snapshot = {
  stats: DashboardStats
  approvals?: ApprovalItem[]
  workflows?: Launcher[]
  schedules?: Task[]
  recent_runs?: Pick<RunRecord, 'id' | 'workflow_name' | 'status' | 'started_at' | 'duration_ms'>[]
  pools?: DataPool[]
  pool?: PoolPreview | null
}
export type DeviceState = Partial<Snapshot> & {
  status: 'connecting' | 'online' | 'offline' | 'locked'
  events: boolean
  syncing: boolean
  lastSync: number
  notices: Notice[]
  logs: RunLogEntry[]
}

export const initialDevice: DeviceState = {
  status: 'connecting', events: false, syncing: false, lastSync: 0, notices: [], logs: [],
}

type Read = <T>(path: string) => Promise<T>
async function readSchedules(get: Read): Promise<Snapshot> {
  const [monitor, schedules] = await Promise.all([
    get<Snapshot>('/api/runs/mobile?view=monitor'), get<Task[]>('/api/schedules'),
  ])
  return {...monitor, schedules}
}

async function legacySnapshot(view:View,poolId:string|undefined,get:Read):Promise<Snapshot>{
  const [stats, extra]=await Promise.all([get<DashboardStats>('/api/runs/stats'),
    (async()=>{
      if(view==='schedules')return {schedules:await get<Task[]>('/api/schedules')}
      if(view==='summary')return {approvals:await get<ApprovalItem[]>('/api/approvals?status=pending')}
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


// A device owns one event stream and at most one snapshot request. Changing
// tabs replaces just that request, leaving the other computers undisturbed.
function watchDevice(host: SavedPCHost, publish: (state: DeviceState) => void, alert: DeviceAlert) {
  let state = initialDevice
  function update(patch: Partial<DeviceState>) {
    state = { ...state, ...patch }
    publish(state)
  }
  let query: Query = { view: 'summary' }
  let started = false
  let legacySchedules = false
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
    if(!stopped && state.syncing)update({syncing:false})
  }
  function queueSync() {
    if(!foreground() || locked || query.suspended)return
    if(request){needsSync=true;return}
    if(debounce)return
    clearTimeout(poll)
    debounce=window.setTimeout(()=>{debounce=0;void sync()},140)
  }
  async function sync(manual=false):Promise<boolean>{
    const {view,poolId,poolPage,suspended}=query
    if(!foreground() || suspended || (locked&&!manual))return false
    if(manual){locked=false;cancel()}
    if(request){needsSync=true;return false}
    clearTimeout(poll)
    clearTimeout(debounce)
    debounce=0
    const ctrl=new AbortController()
    request=ctrl
    const timeout=window.setTimeout(()=>ctrl.abort(),9000)
    const params=new URLSearchParams({view:view==='summary'?'approvals':view})
    if(view==='summary')params.set('summary','true')
    if(view==='pools' && poolId)params.set('pool_id',poolId)
    if(poolId && poolPage)params.set('pool_page',String(poolPage))
    let active=false
    if(manual)update({syncing:true})
    try{
      const get:Read = path => req(path, {signal:ctrl.signal, cache:'no-store', redirect:'error'}, host)
      let data:Snapshot
      try {
        if (legacy) data = await legacySnapshot(view,poolId,get)
        else if (view === 'schedules' && legacySchedules) data = await readSchedules(get)
        else data = await get<Snapshot>('/api/runs/mobile?'+params)
      } catch(e:any) {
        if(legacy || (view==='schedules' && legacySchedules))throw e
        if(e.status===404)legacy=true
        else if(view==='schedules' && e.status===422)legacySchedules=true
        else throw e
        data=legacy ? await legacySnapshot(view,poolId,get) : await readSchedules(get)
      }
      if(request!==ctrl || stopped || ctrl.signal.aborted)return false
      if(!Array.isArray(data?.stats?.active_runs))throw new Error('设备响应无效')
      failures=0
      active=!!data.stats.active_runs.length
      const {approvals,...snapshot}=data
      const notices = approvals?.filter(a => a.status === 'pending')
        .map(({id, title, status, workflow_name, created_at}) => ({id, title, status, workflow_name, created_at}))
        ?? (data.stats.pending_approvals ? state.notices : [])
      update({
        ...snapshot, notices,
        approvals:view==='approvals' ? approvals : undefined,
        status:'online', lastSync:Date.now(), syncing:false,
      })
      if(!socket && !reconnect)connect()
      return true
    }catch(e:any){
      if(request!==ctrl || stopped)return false
      failures++
      if(e?.status===401 || e?.status===403 || e?.pinRequired){
        locked=true
        closeSocket()
        state=initialDevice
        update({status:'locked'})
      }else update({status:'offline',syncing:false})
      return false
    }finally{
      clearTimeout(timeout)
      if(request===ctrl){
        request=undefined
        const again=needsSync
        needsSync=false
        if(!locked && foreground() && !query.suspended){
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
    if(!stopped && state.events)update({events:false})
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
          if(query.view==='summary' || query.suspended || document.hidden)return
          pendingLogs.push(evt.data)
          if(pendingLogs.length>120)pendingLogs.shift()
          if(!batch)batch=window.setTimeout(()=>{
            batch=0
            if(query.view!=='summary')update({logs:[...state.logs,...pendingLogs].slice(-120)})
            pendingLogs=[]
          },250)
          return
        }
        if(evt.type==='assist_created'||evt.type==='approval_created'){
          alert(host,evt.type,evt.data??{})
          queueSync()
        }else if(['approval_resolved','pool_updated','run_finished','run_started','queue_updated',
                 'sync_required','remote_changed','assist_changed'].includes(evt.type))queueSync()
      },true,host)
      socket=ws
      ws.onopen=()=>{
        if(ws!==socket)return
        hasSocket=true
        lastMessage=performance.now()
        update({events:true})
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
    if(!locked)update({status:'offline'})
  }
  function resume(){
    if(!foreground() || locked)return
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
  window.addEventListener('offline',lost)
  window.addEventListener('online',resume)
  window.addEventListener('pageshow',restored)
  document.addEventListener('visibilitychange',visibility)
  if(navigator.onLine)connect()
  else lost()

  return {
    host,
    refresh: () => sync(true),
    select(next: Query) {
      if (started && query.view===next.view && query.poolId===next.poolId &&
          query.poolPage===next.poolPage && query.suspended===next.suspended) return
      started=true
      cancel()
      query=next
      if (next.view==='summary') {
        pendingLogs=[]
        update({approvals:undefined, pools:undefined, pool:undefined, workflows:undefined, schedules:undefined, recent_runs:undefined, logs:[]})
      } else if (state.pool && next.poolId!==state.pool.id) {
        update({pool:undefined})
      }
      if (!next.suspended) void sync()
    },
    stop() {
      stopped=true
      cancel()
      clearTimeout(batch)
      closeSocket()
      window.removeEventListener('offline',lost)
      window.removeEventListener('online',resume)
      window.removeEventListener('pageshow',restored)
      document.removeEventListener('visibilitychange',visibility)
    },
  }
}

export function useMobileSync(hosts: SavedPCHost[], page: DevicePage | null, suspended: boolean, onAlert: DeviceAlert) {
  const drivers = useRef(new Map<string, ReturnType<typeof watchDevice>>())
  const [devices, setDevices] = useState<Record<string, DeviceState>>({})
  useEffect(() => () => {
    for (const driver of drivers.current.values()) driver.stop()
    drivers.current.clear()
  }, [])

  useEffect(() => {
    const current = drivers.current
    for (const [id, driver] of current) {
      const host = hosts.find(h => h.id === id)
      if (!host || host.baseUrl !== driver.host.baseUrl || host.pin !== driver.host.pin || host.name !== driver.host.name) {
        driver.stop()
        current.delete(id)
        setDevices(prev => {
          const next = { ...prev }
          delete next[id]
          return next
        })
      }
    }
    for (const host of hosts) {
      const id = host.id
      let driver = current.get(id)
      if (!driver) {
        driver = watchDevice(host, state => setDevices(prev => ({ ...prev, [id]: state })), onAlert)
        current.set(id, driver)
      }
      driver.select(page?.id === id ? {
        view: page.tab, poolId: page.poolId, poolPage: page.poolPage, suspended,
      } : { view: 'summary' })
    }
  }, [hosts, page, suspended, onAlert])

  const refresh = useCallback(async (id?: string) => {
    const current = drivers.current
    if (id !== undefined) await current.get(id)?.refresh()
    else await Promise.all(Array.from(current.values(), driver => driver.refresh()))
  }, [])
  return { devices, refresh }
}
