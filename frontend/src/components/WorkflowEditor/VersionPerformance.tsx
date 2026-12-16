import { useEffect, useState, type ReactNode } from 'react'
import { api } from '../../api/client'
import { t } from '../../locale'
import type { VersionPerformance, VersionPerformanceReport, VersionSummary } from '../../types/workflowVersions'
import { versionRequest } from './versionRequest'

const number = new Intl.NumberFormat(t('zh-CN', 'en-US'), { maximumFractionDigits: 2 })

function perRun(total: number, count: number) {
  if (!count) return '—'
  return <>
    {number.format(total / count)}
    <small className="block">{number.format(total)} / {count} {t('次', count === 1 ? 'run' : 'runs')}</small>
  </>
}

function Metrics({ selected, baseline, limit }: VersionPerformanceReport) {
  const columns = baseline ? [selected, baseline] : [selected]
  if (!columns.some(v => v.sampled)) {
    return <p role="status" className="note info">{t(
      '尚无已结束的运行。运行此版本后，刷新查看效果。',
      'No finished runs yet. Run this version and refresh to see results.',
    )}</p>
  }

  function row(label: string, value: (v: VersionPerformance) => ReactNode) {
    return <tr className="border-b border-slate-100">
      <th scope="row" className="py-1.5 text-left font-normal text-slate-600">{label}</th>
      {columns.map(v => <td key={v.version_id} className="py-1.5 pl-2 font-medium">{value(v)}</td>)}
    </tr>
  }

  return <>
    <p className="text-xs">{t(
      `每版按入队时间取最近 ${limit} 条已结束记录。完成率仅统计已派发的运行，业务结果需另行核对。`,
      `Latest ${limit} finished runs per version by queue time. Completion covers dispatched runs only. Verify business outcomes separately.`,
    )}</p>
    <table aria-label={t('版本运行效果', 'Version performance')} className="w-full table-fixed text-right text-xs">
      <thead className="sticky top-0 bg-slate-50">
        <tr>
          <th scope="col" className="w-2/5 py-2 text-left">{t('指标', 'Metric')}</th>
          {columns.map(v => <th scope="col" key={v.version_id}
            className={'py-2 pl-2' + (v === selected ? ' text-blue-700' : '')}>v{v.version_number}</th>)}
        </tr>
      </thead>
      <tbody>
        {row(t('已派发 / 样本', 'Dispatched / sampled'), v => v.executed + ' / ' + v.sampled)}
        {columns.some(v => v.not_dispatched || v.unknown) &&
          row(t('未派发 / 未知', 'Not dispatched / unknown'), v => v.not_dispatched + ' / ' + v.unknown)}
        {row(t('运行完成率', 'Completion rate'), v => v.completion_rate === null ? '—' : v.completion_rate + '%')}
        {row(t('完成 / 失败 / 停止', 'Completed / failed / stopped'),
          v => v.executed ? [v.completed, v.failed, v.stopped].join(' / ') : '—')}
        {row(t('耗时 P50 / P95 (ms)', 'Duration P50 / P95 (ms)'), v =>
          v.timed_runs && v.p50_ms !== null && v.p95_ms !== null
            ? number.format(v.p50_ms) + ' / ' + number.format(v.p95_ms) : '—')}
        {columns.some(v => v.timed_runs !== v.executed) &&
          row(t('有耗时记录', 'Timed runs'), v => v.timed_runs)}
        {row(t('每次运行 Token 数', 'Tokens per run'), v => perRun(v.ai_tokens, v.token_runs))}
        {row(t('每次运行接管次数', 'Takeovers per run'), v => perRun(v.takeover_count, v.takeover_runs))}
        <tr>
          <th colSpan={columns.length + 1} className="bg-slate-50 py-2 text-left">
            {t('可靠消费 · 处理次数', 'Reliable consumption · row counts')}
          </th>
        </tr>
        {row(t('自动确认', 'Auto-confirmed'), v => v.rows.auto_confirmed)}
        {row(t('人工确认', 'Manually confirmed'), v => v.rows.manual_confirmed)}
        {row(t('待核对', 'Pending review'), v => v.rows.pending)}
        {row(t('重新开放', 'Reopened'), v => v.rows.reopened)}
      </tbody>
    </table>
    <small className="block">{t(
      '均值按有记录的运行计算。表行只累计已记录的处理次数，同一行可能多次计入。',
      'Averages use runs with recorded data. Row counts include recorded outcomes and may count a row more than once.',
    )}</small>
  </>
}

function Report({ workflowId, versionId, baselineId }: { workflowId: string; versionId: string; baselineId: string }) {
  const [report, setReport] = useState<VersionPerformanceReport>()
  const [error, setError] = useState('')
  useEffect(() => versionRequest(
    signal => api.versionPerformance(workflowId, versionId, baselineId, signal), setReport, e => setError(String(e)),
  ), [workflowId, versionId, baselineId])

  if (error) return <p role="alert" className="note bad">{error}</p>
  return report ? <Metrics {...report}/> : <p role="status">{t('正在统计…', 'Loading results…')}</p>
}

export function VersionPerformancePanel({ workflowId, selected, versions }: {
  workflowId: string
  selected: VersionSummary
  versions: VersionSummary[]
}) {
  const others = versions.filter(v => v.id !== selected.id)
  const [baselineId, choose] = useState(() =>
    (others.find(v => v.version_number < selected.version_number) ?? others[0])?.id ?? '')
  return <div className="ops-body scroll space-y-2">
    <div className="bar">
      <strong>v{selected.version_number} · {t('运行效果', 'Performance')}</strong>
      {others.length > 0 && <label className="tools">
        {t('对比版本', 'Compare with')}
        <select value={baselineId} onChange={e => choose(e.target.value)}>
          {others.map(v => <option key={v.id} value={v.id}>v{v.version_number}</option>)}
        </select>
      </label>}
    </div>
    <Report key={baselineId} workflowId={workflowId} versionId={selected.id} baselineId={baselineId}/>
  </div>
}
