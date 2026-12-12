import React, { useMemo, useState } from 'react'
import {
  Globe,
  Database,
  ScanEye,
  Monitor,
  Code2,
  Sparkles,
  Download,
  ExternalLink,
  Search,
  Layers,
  CheckCircle2,
  ChevronRight,
  Lightbulb,
  PackagePlus,
  Loader2,
} from 'lucide-react'
import type { BlueprintCase, Workflow, WorkflowStep } from '../../types'
import { ACTION_MAP } from '../../constants/actions'

interface Props {
  blueprints: BlueprintCase[]
  workflows: Workflow[]
  onInstall: (bp: BlueprintCase) => Promise<void>
  onInstallAll: () => Promise<void>
  onOpenWorkflow: (id: string) => void
}

const ICON_MAP: Record<string, any> = {
  globe: Globe,
  database: Database,
  eye: ScanEye,
  monitor: Monitor,
  code: Code2,
  sparkles: Sparkles,
}

const ACCENT_MAP: Record<string, string> = {
  globe: 'text-sky-300 bg-sky-500/12 border-sky-400/25',
  database: 'text-emerald-300 bg-emerald-500/12 border-emerald-400/25',
  eye: 'text-amber-300 bg-amber-500/12 border-amber-400/25',
  monitor: 'text-blue-300 bg-blue-500/12 border-blue-400/25',
  code: 'text-violet-300 bg-violet-500/12 border-violet-400/25',
  sparkles: 'text-fuchsia-300 bg-fuchsia-500/12 border-fuchsia-400/25',
}

const StepTreePreview: React.FC<{ steps: WorkflowStep[]; depth?: number }> = ({ steps, depth = 0 }) => (
  <div className={depth > 0 ? 'ml-4 pl-3 border-l border-white/[0.08] space-y-1.5 mt-1.5' : 'space-y-2'}>
    {steps.map((s, idx) => {
      const def = ACTION_MAP[s.type]
      return (
        <div key={s.id || idx} className="af-subcard px-3 py-2">
          <div className="flex items-center gap-2">
            <span className="w-5 h-5 rounded-md bg-white/[0.06] text-[10.5px] font-mono text-slate-400 flex items-center justify-center shrink-0 tabular-nums">
              {idx + 1}
            </span>
            <span className="text-xs font-medium text-slate-100 truncate">{s.name}</span>
            <span className="ml-auto text-[10px] font-mono px-1.5 py-0.5 rounded bg-white/[0.05] text-slate-400 shrink-0">
              {def?.label || s.type}
            </span>
          </div>
          {s.comment && <p className="text-[11px] text-slate-400 mt-1 pl-7 leading-relaxed">{s.comment}</p>}
          {s.children?.length > 0 && (
            <div className="mt-1.5">
              <div className="text-[10px] text-sky-400/80 pl-7 mb-1">
                {s.type === 'condition_if' ? '满足条件执行 (THEN)' : s.type === 'random_choice' ? '随机执行一个入口' : s.type === 'step_group' ? '组内顺序执行' : '循环体步骤'}
              </div>
              <StepTreePreview steps={s.children} depth={depth + 1} />
            </div>
          )}
          {s.else_children?.length > 0 && (
            <div className="mt-1.5">
              <div className="text-[10px] text-amber-400/80 pl-7 mb-1">否则执行 (ELSE)</div>
              <StepTreePreview steps={s.else_children} depth={depth + 1} />
            </div>
          )}
        </div>
      )
    })}
  </div>
)

export const BlueprintsView: React.FC<Props> = ({
  blueprints,
  workflows,
  onInstall,
  onInstallAll,
  onOpenWorkflow,
}) => {
  const [category, setCategory] = useState('全部')
  const [query, setQuery] = useState('')
  const [preview, setPreview] = useState(false)
  const [selectedId, setSelectedId] = useState<string>(blueprints[0]?.id || '')
  const [detailTab, setDetailTab] = useState<'structure' | 'guide'>('structure')
  const [busyId, setBusyId] = useState<string>('')

  const categories = useMemo(
    () => ['全部', ...Array.from(new Set(blueprints.map((b) => b.category)))],
    [blueprints]
  )

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase()
    return blueprints.filter((b) => {
      if (category !== '全部' && b.category !== category) return false
      if (!q) return true
      return (
        b.name.toLowerCase().includes(q) ||
        b.summary.toLowerCase().includes(q) ||
        b.capabilities.some((c) => c.toLowerCase().includes(q))
      )
    })
  }, [blueprints, category, query])

  const activeBp = filtered.find((b) => b.id === selectedId) || filtered[0] || blueprints[0] || null

  const findInstalledWorkflow = (bp: BlueprintCase) =>
    workflows.find((w) => w.name === bp.workflow.name)

  const handleInstallOne = async (bp: BlueprintCase) => {
    setBusyId(bp.id)
    try {
      await onInstall(bp)
    } finally {
      setBusyId('')
    }
  }

  const handleInstallAll = async () => {
    setBusyId('__all__')
    try {
      await onInstallAll()
    } finally {
      setBusyId('')
    }
  }

  return (
    <div className="h-full flex flex-col overflow-hidden">
      {/* Top Filter & Action Bar */}
      <div className="px-3 sm:px-6 py-3 border-b border-white/[0.06] flex items-center justify-between gap-3 flex-wrap">
        <div className="af-segmented overflow-x-auto max-w-full">
          {categories.map((cat) => (
            <button
              key={cat}
              onClick={() => {setCategory(cat); setPreview(false)}}
              className={`af-segmented-item shrink-0 ${category === cat ? 'af-segmented-item-active' : ''}`}
            >
              {cat}
            </button>
          ))}
        </div>

        <div className="flex items-center gap-2">
          <div className="relative min-w-0 flex-1 sm:w-56">
            <Search className="w-3.5 h-3.5 text-slate-500 absolute left-3 top-2.5" />
            <input
              className="af-input pl-8 py-1.5 text-xs"
              placeholder="搜索案例或能力关键词..."
              value={query}
              onChange={(e) => {setQuery(e.target.value); setPreview(false)}}
            />
          </div>
          <button
            onClick={handleInstallAll}
            disabled={!!busyId}
            className="af-btn-secondary text-xs py-1.5 px-3 shrink-0"
          >
            {busyId === '__all__' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <PackagePlus className="w-3.5 h-3.5 text-sky-400" />}
            导入全部
          </button>
        </div>
      </div>

      {/* Master-Detail Split */}
      <div className="flex-1 min-h-0 grid grid-cols-1 lg:grid-cols-12 overflow-hidden">
        {/* Left: Blueprint Cards List */}
        <div className={`lg:block lg:col-span-5 border-r border-slate-200 overflow-y-auto p-3 sm:p-5 space-y-3 ${preview && activeBp ? 'hidden' : ''}`}>
          {filtered.length === 0 ? (
            <div className="af-card p-10 text-center text-xs text-slate-500">没有匹配的标准案例</div>
          ) : (
            filtered.map((bp) => {
              const Icon = ICON_MAP[bp.icon] || Layers
              const accent = ACCENT_MAP[bp.icon] || ACCENT_MAP.globe
              const active = activeBp?.id === bp.id
              const installedWf = findInstalledWorkflow(bp)
              return (
                <div
                  key={bp.id}
                  role="button" tabIndex={0}
                  onKeyDown={e => { if (e.key === 'Enter') e.currentTarget.click() }}
                  onClick={() => {setSelectedId(bp.id); setPreview(true)}}
                  className={`p-4 rounded-2xl border cursor-pointer transition duration-150 ${
                    active
                      ? 'bg-[#e8f0fe] border-[#1a73e8]/60 shadow-sm'
                      : 'bg-white border-slate-200/90 hover:border-slate-300 hover:shadow-sm'
                  }`}
                >
                  <div className="flex items-start gap-3">
                    <div className={`w-9 h-9 rounded-xl border flex items-center justify-center shrink-0 ${accent}`}>
                      <Icon className="w-4 h-4" />
                    </div>
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-[13.5px] font-semibold text-white truncate">{bp.name}</span>
                        <ChevronRight className={`w-4 h-4 shrink-0 transition ${active ? 'text-sky-400 translate-x-0.5' : 'text-slate-600'}`} />
                      </div>
                      <div className="flex items-center gap-1.5 mt-1 text-[11px] text-slate-400">
                        <span>{bp.category}</span>
                        <span>·</span>
                        <span>{bp.difficulty}</span>
                        <span>·</span>
                        <span className="font-mono text-slate-500">
                          {bp.mode === 'script' ? 'Python SDK' : `${bp.workflow.steps.length} 顶层步骤`}
                        </span>
                        {installedWf && (
                          <span className="ml-auto inline-flex items-center gap-1 text-emerald-400 text-[10.5px]">
                            <CheckCircle2 className="w-3 h-3" /> 已导入
                          </span>
                        )}
                      </div>
                      <p className="text-xs text-slate-400 mt-2 line-clamp-2 leading-relaxed">{bp.summary}</p>
                      <div className="flex flex-wrap gap-1.5 mt-2.5">
                        {bp.capabilities.map((cap) => (
                          <span
                            key={cap}
                            className="px-2 py-0.5 rounded-md bg-white/[0.045] border border-white/[0.06] text-[10.5px] text-slate-300"
                          >
                            {cap}
                          </span>
                        ))}
                      </div>
                    </div>
                  </div>
                </div>
              )
            })
          )}
        </div>

        {/* Right: Detailed Architecture & Step/Code Inspector */}
        <div className={`lg:block lg:col-span-7 overflow-y-auto p-3 sm:p-6 ${preview && activeBp ? '' : 'hidden'}`}>
          <button className="lg:hidden text-blue-700 text-xs mb-3" onClick={() => setPreview(false)}>← 返回模板列表</button>
          {!activeBp ? (
            <div className="h-full flex items-center justify-center text-sm text-slate-500">选择左侧案例查看完整步骤与最佳实践</div>
          ) : (
            (() => {
              const Icon = ICON_MAP[activeBp.icon] || Layers
              const accent = ACCENT_MAP[activeBp.icon] || ACCENT_MAP.globe
              const installedWf = findInstalledWorkflow(activeBp)
              return (
                <div className="max-w-3xl space-y-5">
                  {/* Blueprint Header Island */}
                  <div className="af-card p-5 space-y-4">
                    <div className="flex items-start justify-between gap-4 flex-wrap">
                      <div className="flex items-start gap-3.5 min-w-0">
                        <div className={`w-11 h-11 rounded-2xl border flex items-center justify-center shrink-0 ${accent}`}>
                          <Icon className="w-5 h-5" />
                        </div>
                        <div className="min-w-0">
                          <div className="flex items-center gap-2 flex-wrap">
                            <h2 className="text-base font-semibold text-white">{activeBp.name}</h2>
                            <span className="text-[11px] px-2 py-0.5 rounded-full bg-white/[0.06] text-slate-300 border border-white/[0.08]">
                              {activeBp.difficulty}
                            </span>
                          </div>
                          <p className="text-xs text-slate-400 mt-1.5 leading-relaxed">{activeBp.summary}</p>
                        </div>
                      </div>

                      <div className="flex items-center gap-2 shrink-0">
                        {installedWf && (
                          <button
                            onClick={() => onOpenWorkflow(installedWf.id)}
                            className="af-btn-secondary text-xs py-2 px-3"
                          >
                            <ExternalLink className="w-3.5 h-3.5 text-emerald-400" /> 打开已有流程
                          </button>
                        )}
                        <button
                          onClick={() => handleInstallOne(activeBp)}
                          disabled={!!busyId}
                          className="af-btn-primary text-xs py-2 px-4"
                        >
                          {busyId === activeBp.id ? (
                            <Loader2 className="w-3.5 h-3.5 animate-spin" />
                          ) : (
                            <Download className="w-3.5 h-3.5" />
                          )}
                          {installedWf ? '再导入一份副本' : '一键导入并编辑'}
                        </button>
                      </div>
                    </div>

                    {/* Key Highlights */}
                    <div className="af-subcard p-3.5 space-y-1.5">
                      <div className="text-[11px] font-medium text-sky-300 mb-1">设计亮点与最佳实践</div>
                      {activeBp.highlights.map((h, i) => (
                        <div key={i} className="flex items-start gap-2 text-xs text-slate-300 leading-relaxed">
                          <span className="w-1.5 h-1.5 rounded-full bg-sky-400/80 mt-1.5 shrink-0" />
                          <span>{h}</span>
                        </div>
                      ))}
                    </div>
                  </div>

                  {/* Detail Sub-tabs */}
                  <div className="flex items-center justify-between gap-2">
                    <div className="af-segmented">
                      <button
                        onClick={() => setDetailTab('structure')}
                        className={`af-segmented-item ${detailTab === 'structure' ? 'af-segmented-item-active' : ''}`}
                      >
                        {activeBp.mode === 'script' ? 'Python SDK 脚本预览' : '完整步骤结构预览'}
                      </button>
                      <button
                        onClick={() => setDetailTab('guide')}
                        className={`af-segmented-item ${detailTab === 'guide' ? 'af-segmented-item-active' : ''}`}
                      >
                        使用指引{activeBp.companion_pool ? ' & 配套数据池' : ''}
                      </button>
                    </div>
                    {activeBp.companion_pool && (
                      <span className="text-[11px] text-[#15803d] flex items-center gap-1">
                        <Database className="w-3.5 h-3.5" /> 导入自动附带数据池「{activeBp.companion_pool.name}」
                      </span>
                    )}
                  </div>

                  {detailTab === 'structure' ? (
                    <div className="af-card p-4">
                      {activeBp.mode === 'script' ? (
                        <pre className="p-3.5 rounded-xl bg-[#f8fafd] border border-slate-200 font-mono text-[12px] text-[#202124] overflow-x-auto leading-relaxed">
                          {activeBp.workflow.script_code}
                        </pre>
                      ) : (
                        <StepTreePreview steps={activeBp.workflow.steps} />
                      )}
                    </div>
                  ) : (
                    <div className="space-y-4">
                      <div className="af-card p-5 space-y-2.5">
                        <div className="flex items-center gap-1.5 text-xs font-semibold text-white">
                          <Lightbulb className="w-4 h-4 text-amber-400" /> 上手改造指引
                        </div>
                        <ol className="space-y-2 text-xs text-slate-300 list-decimal list-inside leading-relaxed">
                          {activeBp.usage_tips.map((tip, i) => (
                            <li key={i}>{tip}</li>
                          ))}
                        </ol>
                      </div>

                      {activeBp.companion_pool && (
                        <div className="af-card p-5 space-y-3">
                          <div className="flex items-center justify-between">
                            <div className="flex items-center gap-2 text-xs font-semibold text-white">
                              <Database className="w-4 h-4 text-emerald-400" />
                              配套样本数据池：{activeBp.companion_pool.name}
                            </div>
                            <span className="text-[11px] font-mono px-2 py-0.5 rounded-md bg-emerald-500/12 text-emerald-300 border border-emerald-500/25">
                              {activeBp.companion_pool.mode === 'consume_once' ? '用完即消' : activeBp.companion_pool.mode}
                            </span>
                          </div>
                          <p className="text-xs text-slate-400">{activeBp.companion_pool.description}</p>
                          {activeBp.companion_pool.items.length > 0 ? (
                            <div className="space-y-1.5">
                              {activeBp.companion_pool.items.map((it, idx) => (
                                <div key={idx} className="af-subcard px-3 py-2 font-mono text-[11.5px] text-slate-200 overflow-x-auto">
                                  {JSON.stringify(it)}
                                </div>
                              ))}
                            </div>
                          ) : (
                            <div className="af-subcard px-3 py-2.5 text-xs text-slate-500">
                              初始为空队列，由本流程在运行时自动采集回灌写入。
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  )}
                </div>
              )
            })()
          )}
        </div>
      </div>
    </div>
  )
}
