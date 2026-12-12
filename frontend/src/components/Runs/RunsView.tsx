import React, { useEffect, useState } from 'react'
import { Terminal, Trash2, RefreshCw, Square, Pause, Play, Image as ImageIcon, CheckCircle2, XCircle, AlertTriangle, X, Search, Copy, ArrowUpToLine, Layers } from 'lucide-react'
import { api } from '../../api/client'
import type { ExecutionQueueInfo, RunLogEntry, RunRecord } from '../../types'

interface Props {
  runs: RunRecord[]
  queue?: ExecutionQueueInfo
  selectedRunId: string | null
  liveLogs: RunLogEntry[]
  onSelectRun: (id: string) => void
  onRefresh: () => Promise<void>
  onNotify: (msg: string, level?: 'info' | 'success' | 'warn' | 'error') => void
}

export const RunsView: React.FC<Props> = ({ runs, queue, selectedRunId, liveLogs, onSelectRun, onRefresh, onNotify }) => {
  const [showDetail, setShowDetail] = useState(false)
  const [detail, setDetail] = useState<RunRecord | null>(null)
  const [lightboxUrl, setLightboxUrl] = useState<string | null>(null)
  const [statusFilter, setStatusFilter] = useState<'all' | 'completed' | 'failed' | 'running'>('all')
  const [runQuery, setRunQuery] = useState('')
  const [logLevelFilter, setLogLevelFilter] = useState<'all' | 'error' | 'warn'>('all')

  const filteredRuns = runs.filter((r) => {
    if (statusFilter !== 'all' && r.status !== statusFilter) return false
    if (runQuery.trim() && !r.workflow_name.toLowerCase().includes(runQuery.trim().toLowerCase())) return false
    return true
  })

  const targetId = filteredRuns.find(r => r.id === selectedRunId)?.id || filteredRuns[0]?.id || null

  useEffect(() => {
    let current = true
    setDetail(prev => prev?.id === targetId ? prev : null)
    if (targetId) {
      api.getRun(targetId).then(run => { if (current) setDetail(run) })
        .catch(() => { if (current) setDetail(null) })
    }
    return () => { current = false }
  }, [targetId, runs.length])

  // Merge live WebSocket logs for active run
  const displayLogs: RunLogEntry[] = detail
    ? [
        ...(detail.logs || []),
        ...liveLogs.filter(
          (l) => l.run_id === detail.id && !(detail.logs || []).some((el) => el.id && el.id === l.id)
        ),
      ]
    : []

  const filteredLogs = displayLogs.filter((l) =>
    logLevelFilter === 'all' ? true : logLevelFilter === 'error' ? l.level === 'error' : l.level === 'error' || l.level === 'warn'
  )

  return (
    <div className="h-full flex min-h-0">
      {/* Left Run History List */}
      <div className={`w-full md:w-64 lg:w-80 shrink-0 border-r border-slate-200/80 bg-white flex-col md:flex ${showDetail ? 'hidden' : 'flex'}`}>
        <div className="p-3 border-b border-slate-100 space-y-2.5">
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">运行记录 ({filteredRuns.length})</span>
            <button className="md:hidden text-xs text-blue-700" onClick={() => setShowDetail(true)}>运行队列</button>
            <button onClick={onRefresh} className="af-btn-ghost p-1" title="刷新">
              <RefreshCw className="w-3.5 h-3.5" />
            </button>
          </div>
          <div className="relative">
            <Search className="w-3.5 h-3.5 text-slate-500 absolute left-2.5 top-2" />
            <input
              className="af-input pl-8 py-1 text-xs"
              placeholder="按流程名搜索..."
              value={runQuery}
              onChange={(e) => setRunQuery(e.target.value)}
            />
          </div>
          <div className="af-segmented w-full grid grid-cols-4">
            {[
              { id: 'all', label: '全部' },
              { id: 'completed', label: '成功' },
              { id: 'failed', label: '失败' },
              { id: 'running', label: '运行' },
            ].map((s) => (
              <button
                key={s.id}
                onClick={() => setStatusFilter(s.id as any)}
                className={`af-segmented-item justify-center py-1 px-1 text-[11px] ${statusFilter === s.id ? 'af-segmented-item-active' : ''}`}
              >
                {s.label}
              </button>
            ))}
          </div>
        </div>
        <div className="flex-1 overflow-y-auto p-2 space-y-1.5">
          {!filteredRuns.length && <p className="p-6 text-center text-xs text-slate-500">暂无匹配记录</p>}
          {filteredRuns.map((r) => {
            const active = targetId === r.id
            return (
              <div
                key={r.id}
                role="button" tabIndex={0}
                onKeyDown={e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); e.currentTarget.click() } }}
                onClick={() => {onSelectRun(r.id); setShowDetail(true)}}
                className={`p-3 rounded-xl border cursor-pointer transition duration-150 ${
                  active
                    ? 'bg-[#e8f0fe] border-[#1a73e8]/50 shadow-sm'
                    : 'bg-white border-slate-200/80 hover:border-slate-300'
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-semibold text-slate-100 truncate">{r.workflow_name}</span>
                  <span
                    className={`px-1.5 py-0.5 rounded text-[10px] font-medium shrink-0 ${
                      r.status === 'completed'
                        ? 'bg-emerald-500/15 text-emerald-300'
                        : r.status === 'failed'
                        ? 'bg-rose-500/15 text-rose-300'
                        : r.status === 'running'
                        ? 'bg-cyan-500/20 text-cyan-300 animate-pulse'
                        : 'bg-amber-500/15 text-amber-300'
                    }`}
                  >
                    {({ completed:'成功', failed:'失败', running:'运行中', stopped:'已停止' } as Record<string,string>)[r.status] ?? r.status}
                  </span>
                </div>
                <div className="flex items-center justify-between mt-1.5 text-[10px] font-mono text-slate-500">
                  <span>{r.started_at}</span>
                  <span>{r.duration_ms}ms</span>
                </div>
                <div className="text-[10px] text-slate-500 mt-0.5 truncate">触发方式：{r.trigger_type}</div>
              </div>
            )
          })}
        </div>
      </div>

      {/* Right Run Inspector */}
      <div className={`flex-1 md:flex flex-col min-w-0 p-3 lg:p-5 gap-4 overflow-y-auto ${showDetail ? 'flex' : 'hidden'}`}>
        <button className="md:hidden self-start text-xs font-medium text-blue-700" onClick={() => setShowDetail(false)}>← 返回运行记录</button>
        {/* Live Concurrency Slots & Anti-Collision Queue Bar */}
        {queue && (
          <div className="af-card p-3.5 space-y-2.5 shrink-0">
            <div className="flex items-center justify-between gap-3 flex-wrap text-xs">
              <div className="flex items-center gap-3 flex-wrap">
                <span className="font-semibold text-white flex items-center gap-1.5">
                  <Layers className="w-3.5 h-3.5 text-sky-400" /> 运行队列
                </span>
                <span className={`px-2 py-0.5 rounded-full text-[11px] border ${queue.desktop_busy ? 'bg-sky-500/15 border-sky-400/35 text-sky-200' : 'bg-emerald-500/10 border-emerald-500/25 text-emerald-300'}`}>
                  桌面独占槽位：{queue.desktop_busy ? `占用中（${queue.desktop_workflow_name}）` : '空闲就绪'}
                </span>
                <span className="px-2 py-0.5 rounded-full text-[11px] bg-white/[0.05] border border-white/[0.08] text-slate-300 font-mono tabular-nums">
                  后台并发：{queue.background_running}/{queue.max_background_workers}
                </span>
              </div>
              <span className="text-[11px] font-mono text-slate-400 tabular-nums">
                当前排队：{queue.queued_count} 项
              </span>
            </div>

            {queue.queued.length > 0 && (
              <div className="space-y-1.5 max-h-32 overflow-y-auto pt-1 border-t border-white/[0.06]">
                {queue.queued.map((q, idx) => (
                  <div key={q.run_id} className="af-subcard px-3 py-1.5 flex items-center justify-between gap-2 text-xs">
                    <div className="flex items-center gap-2 min-w-0">
                      <span className="font-mono text-[10.5px] px-1.5 py-0.5 rounded bg-amber-500/15 text-amber-300 shrink-0">
                        #{idx + 1} · P{q.priority}
                      </span>
                      <span className="font-medium text-slate-100 truncate">{q.workflow_name}</span>
                      <span className="text-[10.5px] text-slate-500 shrink-0">
                        {q.lane === 'exclusive_desktop' ? '等桌面释放' : '等后台槽位'} · 已等 {q.wait_sec}s
                      </span>
                    </div>
                    <div className="flex items-center gap-1 shrink-0">
                      {idx > 0 && (
                        <button
                          onClick={async () => {
                            await api.boostQueuedRun(q.run_id)
                            await onRefresh()
                            onNotify(`已将「${q.workflow_name}」提升至队首优先执行`, 'success')
                          }}
                          className="af-btn-ghost py-0.5 px-2 text-[11px] text-sky-300"
                          title="优先插队到下一个执行"
                        >
                          <ArrowUpToLine className="w-3 h-3" /> 插队
                        </button>
                      )}
                      <button
                        onClick={async () => {
                          await api.cancelQueuedRun(q.run_id)
                          await onRefresh()
                          onNotify(`已取消排队任务「${q.workflow_name}」`, 'info')
                        }}
                        className="af-btn-ghost py-0.5 px-2 text-[11px] text-rose-300"
                      >
                        取消
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {!detail ? (
          <div className="h-full flex flex-col items-center justify-center text-slate-500">
            <Terminal className="w-10 h-10 mb-3 opacity-30" />
            <p className="text-sm">选择运行记录，查看日志与变量</p>
          </div>
        ) : (
          <div className="flex flex-col gap-4 shrink-0 lg:flex-1 lg:min-h-[360px]">
            {/* Run Header */}
            <div className="af-card p-4 flex items-center justify-between gap-4 flex-wrap">
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  {detail.status === 'completed' && <CheckCircle2 className="w-5 h-5 text-emerald-400" />}
                  {detail.status === 'failed' && <XCircle className="w-5 h-5 text-rose-400" />}
                  {detail.status === 'stopped' && <AlertTriangle className="w-5 h-5 text-amber-400" />}
                  <h2 className="text-base font-bold break-all text-white">{detail.workflow_name}</h2>
                  <span className="text-xs font-mono text-slate-500">#{detail.id}</span>
                </div>
                <div className="flex flex-wrap items-center gap-2 mt-1 text-xs font-mono text-slate-400">
                  <span>开始：{detail.started_at}</span>
                  <span>耗时：{detail.duration_ms} ms</span>
                  <span>进度：{detail.completed_steps}/{detail.total_steps}</span>
                  <span>来源：{detail.trigger_type}</span>
                </div>
              </div>
              <div className="flex items-center gap-2">
                {detail.status === 'running' && (
                  <>
                    <button onClick={() => api.pauseRun(detail.id)} className="af-btn-secondary text-xs"><Pause className="w-3.5 h-3.5" /> 暂停</button>
                    <button onClick={() => api.resumeRun(detail.id)} className="af-btn-secondary text-xs"><Play className="w-3.5 h-3.5" /> 继续</button>
                    <button onClick={() => api.stopRun(detail.id)} className="af-btn-danger text-xs"><Square className="w-3.5 h-3.5 fill-current" /> 急停</button>
                  </>
                )}
                {detail.screenshot_path && (
                  <button
                    onClick={() => setLightboxUrl(`/media/screenshots/${detail.screenshot_path}`)}
                    className="af-btn-secondary text-xs border-amber-500/40 text-amber-300"
                  >
                    <ImageIcon className="w-3.5 h-3.5" /> 查看失败截图
                  </button>
                )}
                <button
                  onClick={async () => {
                    await api.deleteRun(detail.id)
                    setShowDetail(false)
                    await onRefresh()
                    setDetail(null)
                    onNotify('运行记录已删除', 'info')
                  }}
                  className="p-2 rounded-lg text-slate-400 hover:text-rose-400 hover:bg-rose-950/40"
                >
                  <Trash2 className="w-4 h-4" />
                </button>
              </div>
            </div>

            {detail.error_message && (
              <div className="p-3 rounded-xl bg-rose-950/40 border border-rose-500/40 text-xs text-rose-200 font-mono">
                错误摘要：{detail.error_message}
              </div>
            )}

            {/* Logs & Variables Split */}
            <div className="flex-1 grid grid-cols-1 lg:grid-cols-12 gap-4 min-h-0">
              <div className="min-h-64 lg:min-h-0 lg:col-span-8 af-card flex flex-col overflow-hidden">
                <div className="px-4 py-2 border-b border-white/[0.06] text-xs font-semibold text-slate-300 flex flex-wrap items-center justify-between gap-2">
                  <span className="flex items-center gap-1.5">
                    <Terminal className="w-3.5 h-3.5 text-sky-400" /> 执行日志 ({filteredLogs.length})
                  </span>
                  <div className="flex items-center gap-1.5">
                    <div className="af-segmented">
                      {[
                        { id: 'all', label: '全部' },
                        { id: 'warn', label: '警告+' },
                        { id: 'error', label: '仅错误' },
                      ].map((lv) => (
                        <button
                          key={lv.id}
                          onClick={() => setLogLevelFilter(lv.id as any)}
                          className={`af-segmented-item py-0.5 px-2 text-[10.5px] ${logLevelFilter === lv.id ? 'af-segmented-item-active' : ''}`}
                        >
                          {lv.label}
                        </button>
                      ))}
                    </div>
                    <button
                      onClick={() => {
                        navigator.clipboard.writeText(filteredLogs.map((l) => `[${l.timestamp}] [${l.level}] ${l.message}`).join('\n'))
                        onNotify('已复制日志到剪贴板', 'success')
                      }}
                      className="af-btn-ghost py-1 px-2 text-[11px]"
                      title="复制当前日志"
                    >
                      <Copy className="w-3 h-3" /> 复制
                    </button>
                  </div>
                </div>
                <div className="flex-1 overflow-y-auto p-3 font-mono text-xs space-y-1 bg-[#f8fafd]">
                  {filteredLogs.map((l, idx) => (
                    <div key={l.id || idx} className="flex items-start gap-2 leading-relaxed">
                      <span className="text-slate-600 shrink-0">{l.timestamp}</span>
                      <span
                        className={`shrink-0 uppercase text-[10px] px-1 rounded ${
                          l.level === 'error'
                            ? 'bg-rose-500/20 text-rose-300'
                            : l.level === 'warn'
                            ? 'bg-amber-500/20 text-amber-300'
                            : l.level === 'success'
                            ? 'bg-emerald-500/20 text-emerald-300'
                            : 'bg-cyan-500/15 text-cyan-300'
                        }`}
                      >
                        {l.level}
                      </span>
                      <span className="text-slate-200 whitespace-pre-wrap break-all">{l.message}</span>
                    </div>
                  ))}
                </div>
              </div>

              <div className="min-h-40 lg:min-h-0 lg:col-span-4 af-card flex flex-col overflow-hidden">
                <div className="px-4 py-2.5 border-b border-slate-800 text-xs font-semibold text-slate-300">运行时变量快照</div>
                <pre className="flex-1 overflow-auto p-3 font-mono text-[11px] text-[#1d4ed8] bg-[#fafafa] whitespace-pre-wrap break-all">
                  {JSON.stringify(detail.variables || {}, null, 2)}
                </pre>
              </div>
            </div>
          </div>
        )}
      </div>

      {/* Failure Screenshot Modal */}
      {lightboxUrl && (
        <div className="fixed inset-0 z-50 bg-black/80 backdrop-blur-sm flex items-center justify-center p-6" onClick={() => setLightboxUrl(null)}>
          <div className="relative max-w-6xl max-h-[90vh]" onClick={(e) => e.stopPropagation()}>
            <button onClick={() => setLightboxUrl(null)} className="absolute -top-10 right-0 text-white hover:text-cyan-300 flex items-center gap-1 text-xs">
              <X className="w-5 h-5" /> 关闭预览
            </button>
            <img src={lightboxUrl} alt="failure screenshot" className="max-h-[85vh] rounded-xl border border-slate-700 shadow-2xl" />
          </div>
        </div>
      )}
    </div>
  )
}
