import React, { useEffect, useState } from 'react'
import {
  Smartphone,
  Database,
  Send,
  CheckCircle2,
  XCircle,
  Plus,
  Trash2,
  RotateCcw,
  Eraser,
  Play,
  RefreshCw,
  BellRing,
  Crosshair,
  Search,
  Braces,
} from 'lucide-react'
import { api } from '../../api/client'
import type { ApprovalItem, DataPool } from '../../types'
import { SimpleSelect } from '../ui/select'

interface Props {
  approvals: ApprovalItem[]
  pools: DataPool[]
  onRefresh: () => Promise<void>
  onOpenMobileModal: () => void
  onNotify: (msg: string, level?: 'info' | 'success' | 'warn' | 'error') => void
}

const MODE_LABELS: Record<string, { label: string; cls: string }> = {
  consume_once: { label: '用完即消', cls: 'bg-rose-500/15 text-rose-300 border-rose-500/30' },
  cycle: { label: '循环复用', cls: 'bg-cyan-500/15 text-cyan-300 border-cyan-500/30' },
  random: { label: '随机抽取', cls: 'bg-amber-500/15 text-amber-300 border-amber-500/30' },
}

export const ApprovalsPoolsView: React.FC<Props> = ({
  approvals,
  pools,
  onRefresh,
  onOpenMobileModal,
  onNotify,
}) => {
  const [subTab, setSubTab] = useState<'approvals' | 'pools'>('approvals')
  const [aprFilter, setAprFilter] = useState<'all' | 'pending' | 'resolved'>('all')
  const [poolItemQuery, setPoolItemQuery] = useState('')
  const [inputs, setInputs] = useState<Record<string, string>>({})
  const [points, setPoints] = useState<Record<string, { x: number; y: number }>>({})

  // Pools state
  const [selectedPoolId, setSelectedPoolId] = useState<string | null>(null)
  const [poolDetail, setPoolDetail] = useState<DataPool | null>(null)
  const [newPoolName, setNewPoolName] = useState('')
  const [newPoolDesc, setNewPoolDesc] = useState('')
  const [newPoolMode, setNewPoolMode] = useState<'consume_once' | 'cycle' | 'random'>('consume_once')
  const [bulkText, setBulkText] = useState('')

  const activePoolId = selectedPoolId || pools[0]?.id || null

  const loadPoolDetail = async (id: string) => {
    try {
      setPoolDetail(await api.getPool(id))
    } catch {
      setPoolDetail(null)
    }
  }

  useEffect(() => {
    if (activePoolId) loadPoolDetail(activePoolId)
    else setPoolDetail(null)
  }, [activePoolId, pools])

  const handleResolve = async (item: ApprovalItem, approved: boolean, choice = '') => {
    try {
      const pt = points[item.id]
      await api.resolveApproval(item.id, {
        approved,
        text: inputs[item.id] || '',
        choice,
        click_norm_x: pt?.x,
        click_norm_y: pt?.y,
      })
      onNotify(approved ? `已回传处理「${item.title}」，流程已自动继续！` : `已拒绝「${item.title}」`, approved ? 'success' : 'warn')
      await onRefresh()
    } catch (e: any) {
      onNotify(e.message, 'error')
    }
  }

  const handleCreateDemo = async () => {
    try {
      await api.createDemoApproval()
      await onRefresh()
      onNotify('已生成模拟图形验证码并推送至所有已连接的手机客户端！', 'success')
    } catch (e: any) {
      onNotify(e.message, 'error')
    }
  }

  const handleCreatePool = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!newPoolName.trim()) return
    try {
      const created = await api.createPool({ name: newPoolName.trim(), description: newPoolDesc, mode: newPoolMode })
      setNewPoolName('')
      setNewPoolDesc('')
      await onRefresh()
      setSelectedPoolId(created.id)
      onNotify(`已创建配置数据池「${created.name}」`, 'success')
    } catch (err: any) {
      onNotify(err.message, 'error')
    }
  }

  const handleImportFile = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file || !poolDetail) return
    try {
      const text = await file.text()
      let items: any[] = []
      if (file.name.toLowerCase().endsWith('.csv')) {
        const lines = text.split(/\r?\n/).filter((l) => l.trim())
        if (lines.length >= 2) {
          const headers = lines[0].split(',').map((h) => h.trim().replace(/^"|"$/g, ''))
          for (let i = 1; i < lines.length; i++) {
            const cols = lines[i].split(',').map((c) => c.trim().replace(/^"|"$/g, ''))
            const obj: Record<string, string> = {}
            headers.forEach((h, idx) => (obj[h] = cols[idx] ?? ''))
            items.push(obj)
          }
        }
      }
      const res = items.length
        ? await api.pushPoolItems(poolDetail.id, { items })
        : await api.pushPoolItems(poolDetail.id, { bulk_text: text, parse_json_lines: true })
      await onRefresh()
      await loadPoolDetail(poolDetail.id)
      onNotify(`已从「${file.name}」导入 ${res.added} 条配置！`, 'success')
    } catch (err: any) {
      onNotify(`导入失败: ${err.message}`, 'error')
    } finally {
      e.target.value = ''
    }
  }

  const handlePushBulk = async () => {
    if (!poolDetail || !bulkText.trim()) return
    try {
      const res = await api.pushPoolItems(poolDetail.id, { bulk_text: bulkText, parse_json_lines: true })
      setBulkText('')
      await onRefresh()
      await loadPoolDetail(poolDetail.id)
      onNotify(`成功向「${poolDetail.name}」批量写入 ${res.added} 条配置！`, 'success')
    } catch (e: any) {
      onNotify(e.message, 'error')
    }
  }

  const pendingCount = approvals.filter((a) => a.status === 'pending').length
  const filteredApprovals = approvals.filter((a) =>
    aprFilter === 'all' ? true : aprFilter === 'pending' ? a.status === 'pending' : a.status !== 'pending'
  )
  const filteredPoolItems = (poolDetail?.items || []).filter(
    (it) => !poolItemQuery.trim() || it.raw_text.toLowerCase().includes(poolItemQuery.trim().toLowerCase())
  )

  return (
    <div className="h-full flex flex-col overflow-hidden">
      {/* Sub-navigation bar */}
      <div className="px-6 py-3.5 border-b border-white/[0.06] flex items-center justify-between gap-3 flex-wrap">
        <div className="af-segmented">
          <button
            onClick={() => setSubTab('approvals')}
            className={`af-segmented-item ${subTab === 'approvals' ? 'af-segmented-item-active' : ''}`}
          >
            <Smartphone className="w-3.5 h-3.5 text-violet-400" />
            远程协助 / 截图反馈
            {pendingCount > 0 && (
              <span className="px-1.5 py-0.5 text-[10px] font-mono rounded-full bg-rose-500 text-white af-on-color font-semibold tabular-nums">
                {pendingCount}
              </span>
            )}
          </button>
          <button
            onClick={() => setSubTab('pools')}
            className={`af-segmented-item ${subTab === 'pools' ? 'af-segmented-item-active' : ''}`}
          >
            <Database className="w-3.5 h-3.5 text-sky-400" />
            动态配置数据池 ({pools.length})
          </button>
        </div>

        <div className="flex items-center gap-2">
          {subTab === 'approvals' && (
            <>
              <div className="af-segmented">
                {[
                  { id: 'all', label: `全部 (${approvals.length})` },
                  { id: 'pending', label: `待反馈 (${pendingCount})` },
                  { id: 'resolved', label: '已处理' },
                ].map((f) => (
                  <button
                    key={f.id}
                    onClick={() => setAprFilter(f.id as any)}
                    className={`af-segmented-item py-1 px-2.5 text-[11px] ${aprFilter === f.id ? 'af-segmented-item-active' : ''}`}
                  >
                    {f.label}
                  </button>
                ))}
              </div>
              <button onClick={handleCreateDemo} className="af-btn-secondary text-xs">
                <BellRing className="w-3.5 h-3.5 text-violet-400" /> 发送模拟协助
              </button>
            </>
          )}
          <button onClick={onOpenMobileModal} className="af-btn-primary text-xs">
            <Smartphone className="w-3.5 h-3.5" /> 手机扫码连接
          </button>
        </div>
      </div>

      {/* Body */}
      <div className="flex-1 overflow-y-auto p-6">
        {subTab === 'approvals' ? (
          <div className="max-w-5xl mx-auto space-y-4">
            {filteredApprovals.length === 0 ? (
              <div className="af-card p-12 text-center space-y-3">
                <Smartphone className="w-10 h-10 mx-auto text-violet-400/40" />
                <div className="text-sm font-medium text-slate-200">
                  {aprFilter === 'pending' ? '当前没有待反馈的远程协助' : '暂无远程人工协助记录'}
                </div>
                <p className="text-xs text-slate-500 max-w-md mx-auto leading-relaxed">
                  在录制浮窗或流程编辑器中添加「远程人工协助 / 截图反馈」节点后，运行到该步会自动截取目标区域发给手机客户端，人工回复后精准反写进目标输入框并无缝续跑。
                </p>
                <button onClick={handleCreateDemo} className="af-btn-secondary text-xs mx-auto">
                  <BellRing className="w-3.5 h-3.5 text-violet-400" /> 发送一条模拟截图反馈体验闭环
                </button>
              </div>
            ) : (
              filteredApprovals.map((apr) => {
                const isPending = apr.status === 'pending'
                const pt = points[apr.id]
                return (
                  <div
                    key={apr.id}
                    className={`af-card p-5 space-y-3 border ${
                      isPending ? 'border-fuchsia-500/60 shadow-fuchsia-500/10' : 'border-slate-800 opacity-75'
                    }`}
                  >
                    <div className="flex items-start justify-between gap-3">
                      <div>
                        <div className="flex items-center gap-2">
                          <span
                            className={`px-2 py-0.5 rounded-full text-[10px] font-semibold ${
                              isPending
                                ? 'bg-rose-500/20 text-rose-300 animate-pulse'
                                : apr.status === 'approved'
                                ? 'bg-emerald-500/15 text-emerald-300'
                                : 'bg-[#f4f4f5] text-[#52525b] border border-[#e4e4e7]'
                            }`}
                          >
                            {isPending ? '等待人工处理' : apr.status}
                          </span>
                          <span className="text-base font-bold text-white">{apr.title}</span>
                        </div>
                        <div className="text-xs text-slate-400 mt-1">
                          所属流程：{apr.workflow_name} · 创建于 {apr.created_at}
                        </div>
                        {apr.prompt && <div className="text-xs text-slate-300 mt-1">{apr.prompt}</div>}
                      </div>
                      <button
                        onClick={async () => {
                          await api.deleteApproval(apr.id)
                          await onRefresh()
                        }}
                        className="p-1.5 text-slate-500 hover:text-rose-400"
                      >
                        <Trash2 className="w-4 h-4" />
                      </button>
                    </div>

                    {apr.screenshot_filename && (
                      <div className="relative inline-block rounded-xl overflow-hidden border border-slate-700 bg-obsidian-950">
                        <img
                          src={`/media/approvals/${apr.screenshot_filename}`}
                          alt="approval"
                          onClick={(e) => {
                            if (!isPending || apr.approval_type !== 'click_point') return
                            const rect = e.currentTarget.getBoundingClientRect()
                            const nx = (e.clientX - rect.left) / rect.width
                            const ny = (e.clientY - rect.top) / rect.height
                            setPoints((prev) => ({ ...prev, [apr.id]: { x: nx, y: ny } }))
                          }}
                          className={`max-h-80 object-contain ${isPending && apr.approval_type === 'click_point' ? 'cursor-crosshair' : ''}`}
                        />
                        {pt && (
                          <div
                            className="absolute w-6 h-6 -ml-3 -mt-3 rounded-full border-2 border-cyan-300 bg-cyan-400/30 pointer-events-none flex items-center justify-center"
                            style={{ left: `${pt.x * 100}%`, top: `${pt.y * 100}%` }}
                          >
                            <Crosshair className="w-3.5 h-3.5 text-white" />
                          </div>
                        )}
                      </div>
                    )}

                    {isPending ? (
                      <div className="flex items-center gap-2 flex-wrap pt-1">
                        {apr.approval_type === 'text_input' && (
                          <input
                            className="af-input max-w-sm font-mono"
                            placeholder="输入反馈内容 / 验证码 / 核对结果..."
                            value={inputs[apr.id] || ''}
                            onChange={(e) => setInputs((prev) => ({ ...prev, [apr.id]: e.target.value }))}
                            onKeyDown={(e) => e.key === 'Enter' && handleResolve(apr, true)}
                          />
                        )}
                        {apr.approval_type === 'choice' && apr.options?.length > 0 ? (
                          apr.options.map((opt) => (
                            <button key={opt} onClick={() => handleResolve(apr, true, opt)} className="af-btn-primary text-xs">
                              {opt}
                            </button>
                          ))
                        ) : (
                          <button onClick={() => handleResolve(apr, true)} className="af-btn-primary text-xs px-4 py-2">
                            <Send className="w-3.5 h-3.5" />
                            {apr.approval_type === 'click_point'
                              ? pt
                                ? '确认回传标定坐标并继续'
                                : '请先点击上方图片标定位置'
                              : '确认回传并继续流程'}
                          </button>
                        )}
                        <button onClick={() => handleResolve(apr, false)} className="af-btn-danger text-xs py-2">
                          <XCircle className="w-3.5 h-3.5" /> 拒绝 / 终止
                        </button>
                      </div>
                    ) : (
                      <div className="text-xs font-mono text-emerald-300 flex items-center gap-1.5">
                        <CheckCircle2 className="w-4 h-4" /> 回传结果：{apr.response_text || JSON.stringify(apr.response_data)}
                      </div>
                    )}
                  </div>
                )
              })
            )}
          </div>
        ) : (
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
            {/* Left: Pool List & Creator */}
            <div className="lg:col-span-4 space-y-4">
              <form onSubmit={handleCreatePool} className="af-card p-4 space-y-3">
                <div className="text-sm font-semibold text-white">新建动态配置数据池</div>
                <input className="af-input text-xs" placeholder="数据池名称（如：待录入客户手机号）" value={newPoolName} onChange={(e) => setNewPoolName(e.target.value)} required />
                <input className="af-input text-xs" placeholder="用途说明（可选）" value={newPoolDesc} onChange={(e) => setNewPoolDesc(e.target.value)} />
                <div className="grid grid-cols-3 gap-1.5">
                  {(['consume_once', 'cycle', 'random'] as const).map((m) => (
                    <button
                      key={m}
                      type="button"
                      onClick={() => setNewPoolMode(m)}
                      className={`py-1.5 rounded-lg text-[11px] font-medium border ${
                        newPoolMode === m ? 'bg-cyan-500/20 border-cyan-500 text-cyan-200' : 'bg-obsidian-950 border-slate-800 text-slate-400'
                      }`}
                    >
                      {MODE_LABELS[m].label}
                    </button>
                  ))}
                </div>
                <button type="submit" className="af-btn-primary w-full text-xs py-1.5">
                  <Plus className="w-3.5 h-3.5" /> 创建数据池
                </button>
              </form>

              <div className="space-y-2">
                {pools.map((pl) => {
                  const m = MODE_LABELS[pl.mode] || MODE_LABELS.consume_once
                  const active = activePoolId === pl.id
                  return (
                    <div
                      key={pl.id}
                      onClick={() => setSelectedPoolId(pl.id)}
                      className={`af-card p-3.5 cursor-pointer transition border ${
                        active ? 'border-cyan-500/60 bg-cyan-500/10' : 'border-slate-800 hover:border-slate-700'
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-sm font-semibold text-white truncate">{pl.name}</span>
                        <span className={`text-[10px] px-2 py-0.5 rounded border shrink-0 ${m.cls}`}>{m.label}</span>
                      </div>
                      <div className="flex items-center justify-between mt-2 text-xs font-mono">
                        <span className="text-emerald-400">可用 {pl.available_count}</span>
                        <span className="text-slate-500">已消费 {pl.consumed_count} / 共 {pl.total_count}</span>
                      </div>
                      <div className="w-full h-1.5 bg-obsidian-950 rounded-full overflow-hidden mt-1.5">
                        <div
                          className="h-full bg-gradient-to-r from-cyan-400 to-emerald-400 transition-all"
                          style={{ width: `${pl.total_count ? (pl.available_count / pl.total_count) * 100 : 0}%` }}
                        />
                      </div>
                    </div>
                  )
                })}
              </div>
            </div>

            {/* Right: Pool Inspector & Batch Importer */}
            <div className="lg:col-span-8">
              {!poolDetail ? (
                <div className="af-card p-10 text-center text-slate-500 text-sm">选择左侧数据池管理条目（支持手机客户端同步增补）</div>
              ) : (
                <div className="af-card p-5 space-y-4">
                  <div className="flex items-start justify-between gap-3 flex-wrap">
                    <div>
                      <h3 className="text-base font-bold text-white">{poolDetail.name}</h3>
                      <p className="text-xs text-slate-400 mt-0.5">{poolDetail.description || '在步骤中添加「数据池取下一条配置」即可消费'}</p>
                    </div>
                    <div className="flex items-center gap-1.5 flex-wrap">
                      <SimpleSelect
                        className="w-32 h-8 text-xs"
                        value={poolDetail.mode}
                        onValueChange={async (val) => {
                          await api.updatePool(poolDetail.id, { mode: val })
                          await onRefresh()
                          await loadPoolDetail(poolDetail.id)
                        }}
                        options={[
                          { value: 'consume_once', label: '用完即消' },
                          { value: 'cycle', label: '循环复用' },
                          { value: 'random', label: '随机抽取' },
                        ]}
                      />
                      <button
                        onClick={async () => {
                          const res = await api.popPoolItem(poolDetail.id)
                          await onRefresh()
                          await loadPoolDetail(poolDetail.id)
                          onNotify(res.empty ? '数据池已空' : `试取成功：${res.item.raw_text}`, res.empty ? 'warn' : 'success')
                        }}
                        className="af-btn-secondary text-xs py-1"
                      >
                        <Play className="w-3 h-3 text-emerald-400" /> 试取一条
                      </button>
                      <button
                        onClick={async () => {
                          await api.resetPool(poolDetail.id)
                          await onRefresh()
                          await loadPoolDetail(poolDetail.id)
                          onNotify('已全部重置为可用状态', 'info')
                        }}
                        className="af-btn-secondary text-xs py-1"
                      >
                        <RotateCcw className="w-3 h-3" /> 全部复原
                      </button>
                      <button
                        onClick={async () => {
                          await api.clearPoolConsumed(poolDetail.id)
                          await onRefresh()
                          await loadPoolDetail(poolDetail.id)
                          onNotify('已清理已消费条目', 'info')
                        }}
                        className="af-btn-secondary text-xs py-1"
                      >
                        <Eraser className="w-3 h-3" /> 清已用
                      </button>
                      <button
                        onClick={async () => {
                          if (!confirm(`确定删除数据池「${poolDetail.name}」？`)) return
                          await api.deletePool(poolDetail.id)
                          setSelectedPoolId(null)
                          await onRefresh()
                        }}
                        className="p-1.5 text-slate-400 hover:text-rose-400"
                      >
                        <Trash2 className="w-4 h-4" />
                      </button>
                    </div>
                  </div>

                  {/* Batch Paste Box */}
                  <div className="af-subcard p-3.5 space-y-2.5">
                    <div className="flex items-center justify-between gap-2 flex-wrap">
                      <div className="text-xs font-medium text-sky-300">
                        批量补充数据（每行一条文本，或每行一个 JSON 对象，手机端亦可随时追加）
                      </div>
                      <button
                        type="button"
                        onClick={() =>
                          setBulkText((prev) =>
                            (prev ? prev + '\n' : '') + '{"account": "demo_user", "code": "A001", "note": "示例"}'
                          )
                        }
                        className="af-btn-ghost py-0.5 px-2 text-[11px] text-sky-300"
                      >
                        <Braces className="w-3 h-3" /> 插入 JSON 模板
                      </button>
                    </div>
                    <textarea
                      rows={3}
                      className="af-input font-mono text-xs"
                      placeholder={"订单号001\n订单号002\n或者 {\"account\": \"test\", \"code\": \"9988\"}"}
                      value={bulkText}
                      onChange={(e) => setBulkText(e.target.value)}
                    />
                    <div className="flex items-center justify-between gap-2">
                      <label className="af-btn-secondary text-xs py-1.5 cursor-pointer">
                        导入 TXT / CSV / JSON 文件
                        <input type="file" accept=".txt,.csv,.json" className="hidden" onChange={handleImportFile} />
                      </label>
                      <button onClick={handlePushBulk} disabled={!bulkText.trim()} className="af-btn-primary text-xs py-1.5">
                        <Plus className="w-3.5 h-3.5" /> 批量入池
                      </button>
                    </div>
                  </div>

                  {/* Items List */}
                  <div className="space-y-2">
                    <div className="flex items-center justify-between gap-2 flex-wrap text-xs text-slate-400">
                      <span className="font-mono tabular-nums">
                        池内条目明细（可用 {poolDetail.available_count} / 已用 {poolDetail.consumed_count}）
                      </span>
                      <div className="flex items-center gap-2">
                        <div className="relative w-44">
                          <Search className="w-3 h-3 text-slate-500 absolute left-2.5 top-2" />
                          <input
                            className="af-input pl-7 py-1 text-[11px]"
                            placeholder="筛选条目..."
                            value={poolItemQuery}
                            onChange={(e) => setPoolItemQuery(e.target.value)}
                          />
                        </div>
                        <button onClick={() => loadPoolDetail(poolDetail.id)} className="af-btn-ghost py-1 px-2 text-xs text-sky-400">
                          <RefreshCw className="w-3 h-3" /> 刷新
                        </button>
                      </div>
                    </div>
                    <div className="space-y-1.5 max-h-[380px] overflow-y-auto">
                    {filteredPoolItems.map((it) => (
                      <div
                        key={it.id}
                        className={`p-2.5 rounded-xl border flex items-center justify-between gap-2 text-xs font-mono ${
                          it.status === 'available'
                            ? 'bg-white border-slate-200 text-[#202124]'
                            : 'bg-[#f8fafd] border-slate-100 text-[#80868b] line-through'
                        }`}
                      >
                        <div className="min-w-0 flex items-center gap-2">
                          <span className={`w-1.5 h-1.5 rounded-full shrink-0 ${it.status === 'available' ? 'bg-emerald-400' : 'bg-slate-600'}`} />
                          <span className="truncate">{it.raw_text}</span>
                        </div>
                        <div className="flex items-center gap-2 shrink-0">
                          {it.consumed_at && <span className="text-[10px] text-slate-500 no-underline">已用 {it.consumed_at.slice(11)}</span>}
                          <button
                            onClick={async () => {
                              await api.deletePoolItem(it.id)
                              await onRefresh()
                              await loadPoolDetail(poolDetail.id)
                            }}
                            className="text-slate-500 hover:text-rose-400"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        </div>
                      </div>
                    ))}
                    </div>
                  </div>
                </div>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
