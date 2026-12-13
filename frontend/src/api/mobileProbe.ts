// Only these idempotent reads can be retried during pairing. A connection
// failure must never re-submit a grant, click, run or workflow decision.
async function readStatus(url:string, signal:AbortSignal, pin?:string) {
  for(let attempt=0;;attempt++){
    signal.throwIfAborted()
    const ctrl=new AbortController()
    const cancel=()=>ctrl.abort()
    signal.addEventListener('abort',cancel,{once:true})
    const timer=setTimeout(cancel,attempt?6500:4200)
    try {
      const res=await fetch(url,{signal:ctrl.signal,redirect:'error',cache:'no-store',
        headers:pin?{'X-AutoForge-Pin':pin}:{}})
      const transient=[408,502,503,504,520,522,523,524,530].includes(res.status)
      if(!transient||attempt){
        if(!res.ok)return {status:res.status,body:null}
        const body=await res.json().catch(()=>null)
        if(!ctrl.signal.aborted)return {status:res.status,body}
      }
    }catch(e){
      if(signal.aborted)throw e
      if(!navigator.onLine)throw new Error('手机网络已断开，恢复网络后请重新连接')
      if(attempt){
        if(ctrl.signal.aborted)throw new Error('连接电脑超时，请检查电脑是否在线或重新扫码')
        throw new Error('暂时无法访问电脑，请检查网络和电脑上的连接地址')
      }
    }finally{
      clearTimeout(timer)
      signal.removeEventListener('abort',cancel)
    }
    if(attempt)throw new Error('连接电脑超时，请确认电脑在线后重试')
    await new Promise(resolve=>setTimeout(resolve,350))
  }
}

export async function probeMobileHost(base:string,pin:string,signal:AbortSignal) {
  const health=await readStatus(base+'/api/health',signal)
  if(health.status!==200)throw new Error('电脑连接失败（HTTP '+health.status+'），请确认公网地址是否仍然有效')
  const h=health.body
  if(h?.status!=='ok'||!/^(Runfold|AutoForge)/i.test(h.engine||'')){
    throw new Error('这个地址没有返回 Runfold 状态，请重新扫描电脑上的最新二维码')
  }
  let status=await readStatus(base+'/api/runs/mobile?view=monitor',signal,pin)
  if(status.status===404)status=await readStatus(base+'/api/runs/stats',signal,pin)
  if(status.status===429)throw new Error('连接请求过于频繁，请稍后再试')
  if([401,403].includes(status.status))throw new Error('已连上电脑，请核对手机访问口令')
  if(!Array.isArray((status.body?.stats??status.body)?.active_runs))
    throw new Error('电脑已连接，任务服务尚未就绪，请稍后重试')
  return h
}
