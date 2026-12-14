import { useState } from 'react'
import { BellRing, CheckCheck, Crosshair, Send, XCircle } from 'lucide-react'
import { api, resolveMediaUrl } from '../../api/client'
import { checkRun } from '../../api/remote'
import { t } from '../../locale'
import type { ActiveRunInfo, ApprovalItem } from '../../types'
import type { DeviceActions } from './useDeviceActions'
import type { DeviceState } from './useMobileSync'

interface Props {
  device: DeviceState
  actions: DeviceActions
  focus?: string
  takeOver: (run: ActiveRunInfo) => void
}

function Approval({item, actions}: {item: ApprovalItem; actions: DeviceActions}) {
  const [text, setText] = useState('')
  const [point, setPoint] = useState<{x:number; y:number}>()
  const key = 'approval:' + item.id
  const pick = item.approval_type === 'click_point'
  const enter = item.approval_type === 'text_input'
  const valid = (!pick || point) && (!enter || text.trim())
  const resolve = (approved: boolean, choice = '') => {
    if (approved && !valid) return
    void actions.submit(key, async signal => {
      await api.resolveApproval(item.id, {
        approved, text: approved ? text : '', choice,
        click_norm_x: approved ? point?.x : undefined, click_norm_y: approved ? point?.y : undefined,
      },signal)
      actions.toast(approved ? t('已提交，电脑将继续处理','Sent to the computer') : t('已拒绝并通知电脑','Rejected'))
    })
  }

  return <fieldset disabled={!actions.enabled || actions.sending.has(key)} className="mc-card mc-approval">
    <div className="mc-source">
      <b>{enter ? t('文字反馈','Text request') : pick ? t('点击截图选取位置','Pick a point') : t('人工审批','Approval')}</b>
      <time>{item.created_at.slice(11,16)}</time>
    </div>
    <h3>{item.title}</h3>
    <small>{[item.workflow_name,item.step_name].filter(Boolean).join(' · ')}</small>
    {item.prompt && <p>{item.prompt}</p>}
    {item.screenshot_filename && <div className="relative w-fit mx-auto">
      <img src={resolveMediaUrl('/media/approvals/' + item.screenshot_filename)}
        alt={t('电脑端截图','Computer screenshot')} className="max-h-72 rounded-lg"
        onClick={event => {
          if (!pick || !actions.enabled) return
          const rect = event.currentTarget.getBoundingClientRect()
          setPoint({x:(event.clientX-rect.left)/rect.width, y:(event.clientY-rect.top)/rect.height})
        }}/>
      {point && <div className="absolute w-7 h-7 -ml-3.5 -mt-3.5 rounded-full border-2 border-cyan-300 bg-cyan-400/35 pointer-events-none flex items-center justify-center"
        style={{left:point.x*100+'%',top:point.y*100+'%'}}><Crosshair className="w-4 h-4 text-white"/></div>}
    </div>}
    {enter && <input className="af-input" placeholder={t('输入反馈内容或验证码','Enter a response or code')}
      value={text} onChange={e => setText(e.target.value)}
      onKeyDown={e => { if (e.key === 'Enter' && !e.nativeEvent.isComposing) resolve(true) }}/>}
    {item.approval_type === 'choice' && item.options?.length ? <div className="grid grid-cols-2 gap-2">
      {item.options.map(opt => <button key={opt} className="af-btn-primary" onClick={() => resolve(true, opt)}>{opt}</button>)}
    </div> : <div className="flex gap-2">
      <button className="af-btn-danger" onClick={() => resolve(false)}><XCircle size={16}/>{t('拒绝','Reject')}</button>
      <button className="af-btn-primary flex-1" disabled={!valid} onClick={() => resolve(true)}>
        <Send size={16}/>{pick ? t('提交点击位置','Send location') : t('提交并继续','Approve and resume')}
      </button>
    </div>}
  </fieldset>
}

export function MobileInbox({device, actions, focus, takeOver}: Props) {
  const {enabled, sending, submit} = actions
  const assists = (device.stats?.active_runs ?? []).filter(run => run.assistance)
  const history = device.approvals?.filter(a => a.status !== 'pending').slice(0,15) ?? []
  const requests = [
    ...assists.map(run => ({
      key:'assist:' + run.run_id,
      content:<div className="rf-request">
        <div className="rf-request-tag"><BellRing size={15}/>{run.assistance?.manual ? t('主动接管','Takeover') : t('流程协助','Workflow assistance')}</div>
        <h3>{run.workflow_name}</h3>
        <p>{[run.current_step_name, run.assistance?.message].filter(Boolean).join(' · ')}</p>
        <div className="flex flex-wrap gap-2">
          <button className="af-btn-primary text-xs" disabled={!enabled} onClick={() => takeOver(run)}>{t('远程接管','Take over')}</button>
          <button className="af-btn-secondary text-xs" disabled={!enabled || sending.has('check:'+run.run_id)}
            onClick={() => submit('check:'+run.run_id,async signal => { await checkRun(run,signal) })}>
            {run.assistance?.retry ? t('确认重试','Retry') : t('处理后复查','Recheck')}</button>
          <button className="af-btn-ghost text-xs text-red-700" disabled={!enabled || sending.has('stop:'+run.run_id)}
            onClick={() => submit('stop:'+run.run_id,async signal => { await api.stopRun(run.run_id,signal) })}>{t('停止任务','Stop task')}</button>
        </div>
      </div>,
    })),
    ...(device.approvals ?? []).filter(a => a.status === 'pending').map(item => ({
      key:'approval:' + item.id, content:<Approval item={item} actions={actions}/>,
    })),
  ]
  // A notification opens its own request first, including when IDs repeat on other PCs.
  requests.sort((a,b) => Number(b.key === focus) - Number(a.key === focus))
  return <section>
    <div className="mc-heading"><h2>{t('待我协助','Inbox')}</h2></div>
    <div className="space-y-3">
      {requests.map(item => <div key={item.key}>{item.content}</div>)}
      {!requests.length && <div className="mc-card mc-empty"><CheckCheck/>
        {device.approvals ? t('暂无待办','All caught up') : t('等待同步','Waiting for sync')}
      </div>}
    </div>
    {!!history.length && <>
      <div className="mc-heading"><h2>{t('最近已处理','Recent decisions')}</h2></div>
      <div className="mc-card mc-list">
        {history.map(item => <div className="mc-row" key={item.id}>
          <div className="mc-copy"><strong>{item.title}</strong><small>{item.response_text || item.status}</small></div>
          <time>{item.resolved_at?.slice(11,16)}</time>
        </div>)}
      </div>
    </>}
  </section>
}
