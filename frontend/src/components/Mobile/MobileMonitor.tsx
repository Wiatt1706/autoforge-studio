import { useState, type ReactNode } from 'react'
import { ArrowUpRight, History, ListChecks, OctagonX, Terminal, Workflow } from 'lucide-react'
import { api } from '../../api/client'
import { t } from '../../locale'
import type { ActiveRunInfo } from '../../types'
import { formatDurationCompact } from '../WorkflowEditor/stepRegistry'
import type { DeviceActions } from './useDeviceActions'
import type { DeviceState } from './useMobileSync'
import { DeviceArt } from './DeviceArt'

export function DesktopEntry({run, open, enabled}: {run?: ActiveRunInfo; open: () => void; enabled: boolean}) {
  return <button className="mc-card mc-desktop" onClick={open} disabled={!enabled}>
    <DeviceArt/>
    <strong>{t('远程桌面','Remote desktop')}</strong>
    <span>{run?.assistance ? t('继续接管','Resume') : run ? t('申请接管','Take over') : t('主动控制','Connect')}<ArrowUpRight size={16}/></span>
  </button>
}

interface Props {
  desktop: ReactNode
  device: DeviceState
  actions: DeviceActions
  open: (id: string, versionId?: string) => void
  inbox: (run: ActiveRunInfo) => void
}

function runLabel(run: ActiveRunInfo) {
  if (run.assistance) return t('待协助','Help needed')
  if (run.paused) return t('已暂停','Paused')
  if (run.waiting) return t('等待中','Waiting')
  return t('运行中','Running')
}

export function MobileMonitor({device, desktop, actions, open, inbox}: Props) {
  const {stats, logs, recent_runs} = device
  const runs = stats?.active_runs ?? []
  const [showLogs, setShowLogs] = useState(false)
  return <>
    <div className="mc-card mc-dashboard">
      {desktop}
      <div className="mc-stats">
        <span><strong>{stats?.today_runs ?? '—'}</strong>{t('今日执行','Runs today')}</span>
        <span><strong>{stats?.active_runs.length ?? '—'}</strong>{t('当前任务','Active jobs')}</span>
        <span><strong>{stats?.total_runs ? stats.success_rate + '%' : '—'}</strong>{t('累计成功率','Success rate')}</span>
      </div>
    </div>
    <section>
      <div className="mc-heading">
        <h2>{t('运行监控','Run monitor')}</h2>
        {!!runs.length && <button className="mc-link mc-stop" disabled={!actions.enabled || actions.sending.has('stop-all')}
          onClick={() => actions.submit('stop-all', async signal => {
            await api.stopAllRuns(signal)
            actions.toast(t('已向此电脑发送急停指令','Stop sent to this PC'))
          })}><OctagonX size={16}/>{t('急停','Stop all')}</button>}
      </div>
      <div className="mc-card mc-list mc-running">
        {runs.map(run => <button key={run.run_id} className="mc-row"
          onClick={() => run.assistance ? inbox(run) : open(run.workflow_id, run.version_id)}>
          <span className="mc-tile"><Workflow/></span>
          <span className="mc-copy">
            <span className="flex gap-2 items-center">
              <strong className="min-w-0 flex-1">{run.workflow_name}</strong>
              {!!run.version_number && <span className="mc-label">v{run.version_number}</span>}
              <span className={'mc-label' + (run.paused || run.assistance ? ' is-amber' : ' is-green')}>{runLabel(run)}</span>
            </span>
            <small>{!!run.step_total && (run.step_index ?? 0) + '/' + run.step_total + ' · '}
              {run.current_step_name || run.assistance?.message || t('准备执行','Starting')}
              {run.elapsed_sec != null && ' · ' + Math.floor(run.elapsed_sec) + ' s'}</small>
            {!!run.step_total && <progress value={run.step_index ?? 0} max={run.step_total}/>}
          </span>
        </button>)}
        {!runs.length && <div className="mc-empty"><ListChecks/>
          {stats ? t('当前没有运行中的任务','No active jobs') : t('等待同步','Waiting for sync')}
        </div>}
      </div>
    </section>
    <section>
      <div className="mc-heading mc-history" role="group" aria-label={t('运行记录','Activity')}>
        <button aria-pressed={!showLogs} onClick={() => setShowLogs(false)}>{t('最近运行','Recent runs')}</button>
        <button aria-pressed={showLogs} onClick={() => setShowLogs(true)}>{t('实时日志','Live log')}</button>
      </div>
      {showLogs ? <div className="mc-card mc-logs">
        {!logs.length && <div className="mc-empty"><Terminal/>
          {device.events ? t('等待电脑输出日志','Waiting for activity') : t('等待实时连接','Waiting for live connection')}
        </div>}
        {logs.slice().reverse().map((log, index) => <div key={index} data-level={log.level}>
          <time>{log.timestamp.slice(0,8)}</time>{log.message}
        </div>)}
      </div> : <div className="mc-card mc-list">
        {!recent_runs?.length && <div className="mc-empty"><History/>
          {stats ? t('暂无运行记录','No recent runs') : t('等待同步','Waiting for sync')}
        </div>}
        {recent_runs?.map(run => <div key={run.id} className="mc-row mc-recent">
          <span className="mc-copy">
            <strong>{run.workflow_name}</strong>
            <small>{!!run.version_number && 'v' + run.version_number + ' · '}
              {run.started_at.replace('T',' ').slice(5,16)} · {formatDurationCompact(run.duration_ms)}</small>
          </span>
          <span className="mc-label" data-result={run.status}>
            {run.status === 'completed' ? t('成功','Success') : run.status === 'failed' ? t('失败','Failed') : t('已停止','Stopped')}
          </span>
        </div>)}
      </div>}
    </section>
  </>
}
