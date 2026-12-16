import { useState } from 'react'
import { ArrowUpRight, ChevronRight, Bell, CircleDot, Clock3, Layers, Plus, Play } from 'lucide-react'
import { api } from '../../api/client'
import { t } from '../../locale'
import type { DashboardStats, RunRecord, Workflow } from '../../types'
import { HomeAssistant } from './HomeAssistant'

interface Props {
  onRefresh: () => Promise<void>
  stats: DashboardStats | null
  workflows: Workflow[]
  runs: RunRecord[]
  onOpenWorkflow: (id: string) => void
  onNewWorkflow: () => void
  onQuickRecord: () => Promise<void>
  onNavigate: (tab: string) => void
  onRunStarted: (runId: string) => void
  onNotify: (msg: string, level?: 'info' | 'success' | 'warn' | 'error') => void
}

export function DashboardView({ onRefresh, stats, workflows, runs, onOpenWorkflow,
  onNewWorkflow, onQuickRecord, onNavigate, onRunStarted, onNotify }: Props) {
  const [recording, setRecording] = useState(false)
  const [all, setAll] = useState(false)
  async function start() {
    setRecording(true)
    try { await onQuickRecord() } finally { setRecording(false) }
  }
  async function run(w: Workflow) {
    try {
      const result = await api.runWorkflow(w.id, {})
      onRunStarted(result.run_id)
      onNotify(w.name + t(' 已启动，按 F12 停止',' started. Press F12 to stop.'), 'info')
      return true
    } catch (e: any) {
      onNotify(e.message, 'error')
      return false
    }
  }
  return <div className="home-surface">
    <HomeAssistant workflows={workflows} open={onOpenWorkflow} refresh={onRefresh} run={run}
      configure={() => onNavigate('ai')}>
      <div className="home-actions">
        <button onClick={start} disabled={recording}><CircleDot color="#ec5268"/>{t('开始录制','Start recording')}<ChevronRight aria-hidden="true"/></button>
        <button onClick={onNewWorkflow}><Plus/>{t('新建流程','New workflow')}<ChevronRight aria-hidden="true"/></button>
        <button onClick={() => onNavigate('scheduler')}><Clock3/>{t('定时任务','Schedules')}<ChevronRight aria-hidden="true"/></button>
        {!!stats?.pending_approvals && <button onClick={() => onNavigate('approvals')}><Bell/>{t('待审批','Approvals')} · {stats.pending_approvals}<ChevronRight aria-hidden="true"/></button>}
      </div>
      <section className="recent">
        <div><h2>{t('我的流程','My workflows')}</h2>
          <button onClick={() => onNavigate('editor')}>{t('打开编辑器','Open editor')}<ArrowUpRight/></button>
        </div>
        {(all ? workflows : workflows.slice(0, 4)).map(w => {
          const last = runs.find(r => r.workflow_id === w.id)
          return <article key={w.id}>
            <button onClick={() => onOpenWorkflow(w.id)}><Layers/><strong>{w.name}</strong></button>
            {last && <small data-result={last.status}>{last.status === 'completed' ? t('已完成','Completed') : last.status}</small>}
            <button aria-label={t('运行 ','Run ') + w.name} onClick={() => run(w)}><Play/></button>
          </article>
        })}
        {workflows.length > 4 && <button onClick={() => setAll(!all)}>{all ? t('收起','Show less') : t('全部流程','Show all') + ' (' + workflows.length + ')'}</button>}
        {!workflows.length && <p>{t('对话生成或录制的流程会保存在这里。','Your saved workflows will appear here.')}</p>}
      </section>
    </HomeAssistant>
  </div>
}
