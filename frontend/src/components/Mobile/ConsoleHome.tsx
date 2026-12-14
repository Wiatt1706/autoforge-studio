import { useState } from 'react'
import {
  BellRing, CheckCheck, ChevronDown, ChevronRight, ClipboardCheck, Headset,
  LockKeyhole, Monitor, Plus, Radio, Volume2,
} from 'lucide-react'
import type { SavedPCHost } from '../../api/client'
import { t } from '../../locale'
import { DeviceArt } from './DeviceArt'
import { initialDevice, type DevicePage, type DeviceState } from './useMobileSync'

export function pendingCount(device: DeviceState) {
  const { stats } = device
  return (stats?.pending_approvals ?? device.notices.length) +
    (stats?.active_runs.filter(run => run.assistance).length ?? 0)
}

export function deviceStatus(device: DeviceState, detail = false) {
  switch (device.status) {
    case 'connecting': return t('连接中', 'Connecting')
    case 'locked': return t('待验证', 'PIN required')
    case 'offline': return t('离线', 'Offline')
    case 'online': return detail
      ? (device.events ? t('电脑在线', 'Connected') : t('轮询同步', 'Polling'))
      : t('在线', 'Online')
  }
}

function deviceDescription(host: SavedPCHost, state: DeviceState) {
  if (state.status === 'locked') return t('点击验证访问口令', 'Enter the PIN to reconnect')
  if (state.status === 'offline' && state.lastSync) {
    return t('上次同步 ', 'Last synced ') + new Date(state.lastSync).toLocaleTimeString()
  }
  const runs = state.status === 'online' && state.stats?.active_runs
  if (runs && runs.length) {
    const run = runs.find(r => r.assistance) ?? runs[0]
    const label = run.assistance ? t('待协助', 'Needs help') : run.paused ? t('已暂停','Paused') : t('运行中','Running')
    return label + ' · ' + run.workflow_name + (runs.length > 1 ? ' +' + (runs.length - 1) : '')
  }
  return host.baseUrl.replace(/^https?:\/\//, '')
}

type Message = {
  kind: 'assist' | 'approval'
  host: SavedPCHost
  key: string
  title: string
  detail: string
  time?: string
}

function messages(host: SavedPCHost, state: DeviceState): Message[] {
  if (state.status !== 'online') return []
  const items: Message[] = []
  for (const run of state.stats?.active_runs ?? []) {
    if (run.assistance) items.push({
      kind: 'assist', key: 'assist:' + run.run_id, host, title: run.workflow_name,
      detail: run.assistance.message || run.current_step_name || t('等待远程接管', 'Waiting for help'),
    })
  }
  for (const approval of state.notices) items.push({
    kind: 'approval', key: 'approval:' + approval.id, host, title: approval.title,
    detail: approval.workflow_name, time: approval.created_at,
  })
  return items
}

const filters = [
  ['all', t('全部','All')], ['assist', t('协助','Help')], ['approval', t('审批','Approvals')],
] as const

interface Props {
  hosts: SavedPCHost[]
  devices: Record<string, DeviceState>
  open: (page: DevicePage) => void
  manage: () => void
  alerts: boolean
  enableAlerts: () => void
}

export function ConsoleHome({hosts, devices, open, manage, alerts, enableAlerts}: Props) {
  const [expanded, setExpanded] = useState(false)
  const [filter, setFilter] = useState<'all' | Message['kind']>('all')
  const rows = hosts.map(host => ({host, state: devices[host.id] ?? initialDevice}))
  const connected = rows.filter(row => row.state.status === 'online')
  const busy = connected.reduce((sum, {state}) =>
    sum + (state.stats?.active_runs.filter(run => !run.paused && !run.assistance).length ?? 0), 0)
  const inbox = rows.flatMap(({host, state}) => messages(host, state))
    .sort((a,b) => Number(b.kind === 'assist') - Number(a.kind === 'assist') ||
      (b.time ?? '').localeCompare(a.time ?? ''))
  const visible = inbox.filter(item => filter === 'all' || item.kind === filter)
  const pending = connected.reduce((count, {state}) => count + pendingCount(state), 0)
  const loading = rows.some(({state}) => state.status === 'connecting')
  const unknown = loading && !connected.length

  return <>
    <section className="mc-overview mc-card">
      <DeviceArt />
      <div className="mc-eyebrow"><Radio size={16}/>{t('在线电脑', 'Online computers')}</div>
      <div className="mc-count">{unknown ? '–' : connected.length}<span>/ {hosts.length}</span></div>
      <div className="mc-totals">
        <span>{t('运行中', 'Active')} <b>{unknown ? '–' : busy}</b></span>
        <span>{t('待处理', 'Pending')} <b>{unknown ? '–' : pending}</b></span>
      </div>
    </section>

    <section>
      <div className="mc-heading">
        <h2>{t('我的电脑', 'My computers')}</h2>
        <button className="mc-link" onClick={manage}><Plus size={16}/>{t('添加电脑', 'Add PC')}</button>
      </div>
      <div className="mc-card mc-list">
        {(expanded ? rows : rows.slice(0, 3)).map(({host, state}) => {
          const count = state.status === 'online' ? pendingCount(state) : 0
          return <button className="mc-row" data-state={state.status} key={host.id}
            onClick={() => open({id:host.id, tab:'monitor'})}>
            <span className="mc-tile mc-pc">{state.status === 'locked' ? <LockKeyhole/> : <Monitor/>}</span>
            <span className="mc-copy">
              <strong>{host.name}</strong>
              <small>{deviceDescription(host, state)}</small>
            </span>
            {count > 0 && <span className="mc-badge">{count}</span>}
            <span className="mc-status">{deviceStatus(state)}</span>
            <ChevronRight className="mc-next"/>
          </button>
        })}
        {rows.length > 3 && <button className="mc-more" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
          {expanded ? t('收起','Show less') : t('查看全部 ', 'Show all ') + rows.length + t(' 台电脑',' computers')}
          <ChevronDown size={15} className={expanded ? 'rotate-180' : ''}/>
        </button>}
      </div>
    </section>

    <section>
      <div className="mc-heading">
        <h2>{t('通知中心', 'Inbox')}{pending > 0 && <span className="mc-badge">{pending}</span>}</h2>
        {inbox.length > 0 && <div className="mc-filters">
          {filters.map(([key, label]) => <button key={key} aria-pressed={filter === key}
            onClick={() => setFilter(key)}>{label}</button>)}
        </div>}
      </div>
      <div className="mc-card mc-list">
        {visible.map(item => <button className="mc-row mc-notice" key={item.host.id + ':' + item.key}
          onClick={() => open({id:item.host.id, tab:'approvals', focus:item.key})}>
          <span className={'mc-tile mc-' + item.kind}>{item.kind === 'assist' ? <Headset/> : <ClipboardCheck/>}</span>
          <span className="mc-copy">
            <span className="mc-source">
              <b>{item.kind === 'assist' ? t('协助请求','Help') : t('待审批','Approval')}</b>
              <span className="truncate">{item.host.name}</span>
              {item.time && <time>{item.time.slice(11,16)}</time>}
            </span>
            <strong>{item.title}</strong>
            {item.detail && <small>{item.detail}</small>}
          </span>
          <ChevronRight className="mc-next"/>
        </button>)}
        {!visible.length && <div className="mc-empty mc-inbox-empty">
          {connected.length ? <CheckCheck/> : <BellRing/>}
          <strong>{loading ? t('正在同步通知…','Syncing…') :
            !connected.length ? t('等待电脑连接','Waiting for a computer') :
            inbox.length ? t('暂无此类通知','No matching requests') : t('暂无待办','All caught up')}</strong>
          {!inbox.length && !loading && <span>{t('在线电脑的协助请求和审批会显示在这里。','Help requests and approvals from online PCs appear here.')}</span>}
        </div>}
      </div>
      <button className="mc-more" onClick={enableAlerts}><Volume2 size={16}/>
        {alerts ? t('测试提醒','Test alerts') : t('开启提醒','Enable alerts')}
      </button>
    </section>
  </>
}
