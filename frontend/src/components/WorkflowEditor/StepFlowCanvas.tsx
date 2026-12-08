import React, { useEffect, useMemo, useRef, useState } from 'react'
import {
  BookOpenCheck,
  ChevronsDownUp,
  ChevronsUpDown,
  CircleDot,
  Clock,
  Code2,
  GitBranch,
  Layers,
  MousePointerClick,
  Play,
  Plus,
  Redo2,
  Repeat,
  Rows3,
  Search,
  Type,
  Undo2,
  X,
  Zap,
} from 'lucide-react'
import { getStepPresentation } from '../../constants/actions'
import type { DiagnosticIssue, StepExecState, Workflow, WorkflowStep } from '../../types'
import { Button } from '../ui/button'
import { Tooltip, TooltipContent, TooltipTrigger } from '../ui/tooltip'
import { ActionPickerPopover } from './ActionPickerPopover'
import { StepNodeCard, type DropTargetState, type StepFlowCallbacks } from './StepNodeCard'
import {
  collectContainerIds,
  collectFlowMetrics,
  flattenVisibleStepIds,
  stepMatchesQuery,
  subtreeHasMatch,
} from './stepTree'
import { cn } from '../../lib/utils'

interface StepFlowCanvasProps {
  workflow: Workflow
  allWorkflows: Workflow[]
  selectedStepId: string | null
  hoveredCodeStepId?: string | null
  activeRunningStepId?: string | null
  scrollToStepTick?: number
  stepStates: Record<string, StepExecState>
  diagnostics?: DiagnosticIssue[]
  packMode: boolean
  packIds: Set<string>
  canUndo: boolean
  canRedo: boolean
  isSplitView?: boolean
  onUndo: () => void
  onRedo: () => void
  onStartRecording: () => void
  onOpenBlueprints?: () => void
  onSwitchToCode?: () => void
  callbacks: Omit<StepFlowCallbacks, 'onToggleCollapse'>
}

const QUICK_ADD_ACTIONS = [
  { type: 'mouse_click', label: '点击', icon: MousePointerClick },
  { type: 'text_input', label: '输入', icon: Type },
  { type: 'condition_if', label: '条件 IF', icon: GitBranch },
  { type: 'loop_list', label: '遍历卡片', icon: Repeat },
  { type: 'wait', label: '等待', icon: Clock },
]

export const StepFlowCanvas: React.FC<StepFlowCanvasProps> = ({
  workflow,
  allWorkflows,
  selectedStepId,
  hoveredCodeStepId,
  activeRunningStepId,
  scrollToStepTick = 0,
  stepStates,
  diagnostics = [],
  packMode,
  packIds,
  canUndo,
  canRedo,
  isSplitView = false,
  onUndo,
  onRedo,
  onStartRecording,
  onOpenBlueprints,
  onSwitchToCode,
  callbacks,
}) => {
  const scrollContainerRef = useRef<HTMLDivElement | null>(null)
  const [searchQuery, setSearchQuery] = useState('')
  const [hideWaits, setHideWaits] = useState(false)
  const [compact, setCompact] = useState(false)
  const [collapsedIds, setCollapsedIds] = useState<Set<string>>(() => new Set())
  const [hoveredSelfId, setHoveredSelfId] = useState<string | null>(null)
  const [draggedStepId, setDraggedStepId] = useState<string | null>(null)
  const [dropTarget, setDropTarget] = useState<DropTargetState | null>(null)

  const metrics = useMemo(() => collectFlowMetrics(workflow.steps), [workflow.steps])
  const allContainerIds = useMemo(() => collectContainerIds(workflow.steps), [workflow.steps])
  const allCollapsed = allContainerIds.length > 0 && allContainerIds.every((id) => collapsedIds.has(id))

  const diagnosticsByStep = useMemo(() => {
    const map: Record<string, DiagnosticIssue[]> = {}
    for (const iss of diagnostics) {
      if (!iss.step_id) continue
      if (!map[iss.step_id]) map[iss.step_id] = []
      map[iss.step_id].push(iss)
    }
    return map
  }, [diagnostics])

  // Auto-expand containers whose subtree matches search query
  const effectiveCollapsedIds = useMemo(() => {
    if (!searchQuery.trim()) return collapsedIds
    const next = new Set(collapsedIds)
    const walk = (list: WorkflowStep[]) => {
      for (const s of list) {
        if (next.has(s.id) && subtreeHasMatch(s, searchQuery)) {
          next.delete(s.id)
        }
        if (s.children?.length) walk(s.children)
        if (s.else_children?.length) walk(s.else_children)
      }
    }
    walk(workflow.steps)
    return next
  }, [collapsedIds, searchQuery, workflow.steps])

  const matchCount = useMemo(() => {
    const q = searchQuery.trim()
    if (!q) return 0
    let c = 0
    const walk = (list: WorkflowStep[]) => {
      for (const s of list) {
        if (stepMatchesQuery(s, q)) c++
        if (s.children?.length) walk(s.children)
        if (s.else_children?.length) walk(s.else_children)
      }
    }
    walk(workflow.steps)
    return c
  }, [workflow.steps, searchQuery])

  // Scroll selected step into view smoothly when triggered from Code mode or diagnostics
  useEffect(() => {
    if (!selectedStepId || scrollToStepTick === 0) return
    const container = scrollContainerRef.current
    if (!container) return
    // Auto-expand any collapsed ancestor container if needed
    const el = container.querySelector<HTMLElement>(`[data-step-id="${CSS.escape(selectedStepId)}"]`)
    if (el) {
      el.scrollIntoView({ behavior: 'smooth', block: 'center' })
    }
  }, [selectedStepId, scrollToStepTick])

  // Auto-scroll active running step into view
  useEffect(() => {
    if (!activeRunningStepId) return
    const container = scrollContainerRef.current
    if (!container) return
    const el = container.querySelector<HTMLElement>(`[data-step-id="${CSS.escape(activeRunningStepId)}"]`)
    if (el) {
      el.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
    }
  }, [activeRunningStepId])

  // Keyboard shortcuts scoped to canvas navigation
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null
      const isEditable =
        target &&
        (target.tagName === 'INPUT' ||
          target.tagName === 'TEXTAREA' ||
          target.tagName === 'SELECT' ||
          target.isContentEditable ||
          target.closest('.monaco-editor'))
      if (isEditable) return

      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'z') {
        e.preventDefault()
        if (e.shiftKey) onRedo()
        else onUndo()
        return
      }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'y') {
        e.preventDefault()
        onRedo()
        return
      }

      if (!selectedStepId) return

      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        const visible = flattenVisibleStepIds(workflow.steps, effectiveCollapsedIds, hideWaits)
        const idx = visible.indexOf(selectedStepId)
        if (idx < 0) return
        const nextIdx = e.key === 'ArrowDown' ? idx + 1 : idx - 1
        if (nextIdx >= 0 && nextIdx < visible.length) {
          e.preventDefault()
          callbacks.onSelectStep(visible[nextIdx])
          const el = scrollContainerRef.current?.querySelector<HTMLElement>(
            `[data-step-id="${CSS.escape(visible[nextIdx])}"]`
          )
          el?.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
        }
        return
      }

      if (e.key === 'F9') {
        e.preventDefault()
        callbacks.onToggleBreakpoint(selectedStepId)
        return
      }

      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'd') {
        e.preventDefault()
        callbacks.onDuplicateStep(selectedStepId)
        return
      }

      if (e.key === 'Delete') {
        e.preventDefault()
        callbacks.onDeleteStep(selectedStepId)
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [workflow.steps, selectedStepId, effectiveCollapsedIds, hideWaits, callbacks, onUndo, onRedo])

  const handleToggleCollapse = (stepId: string) => {
    setCollapsedIds((prev) => {
      const next = new Set(prev)
      if (next.has(stepId)) next.delete(stepId)
      else next.add(stepId)
      return next
    })
  }

  const handleToggleCollapseAll = () => {
    if (allCollapsed) {
      setCollapsedIds(new Set())
    } else {
      setCollapsedIds(new Set(allContainerIds))
    }
  }

  const jumpToNextBreakpoint = () => {
    const bpIds: string[] = []
    const walk = (list: WorkflowStep[]) => {
      for (const s of list) {
        if (s.breakpoint) bpIds.push(s.id)
        if (s.children?.length) walk(s.children)
        if (s.else_children?.length) walk(s.else_children)
      }
    }
    walk(workflow.steps)
    if (!bpIds.length) return
    const curIdx = selectedStepId ? bpIds.indexOf(selectedStepId) : -1
    const nextId = bpIds[(curIdx + 1) % bpIds.length]
    callbacks.onSelectStep(nextId)
    const el = scrollContainerRef.current?.querySelector<HTMLElement>(`[data-step-id="${CSS.escape(nextId)}"]`)
    el?.scrollIntoView({ behavior: 'smooth', block: 'center' })
  }

  const fullCallbacks: StepFlowCallbacks = useMemo(
    () => ({
      ...callbacks,
      onToggleCollapse: handleToggleCollapse,
    }),
    [callbacks]
  )

  return (
    <div className="flex-1 flex flex-col min-w-0 min-h-0 af-flow-canvas-bg">
      {/* Sticky Single-Row Minimal Canvas Utility Strip */}
      {workflow.steps.length > 0 && (
        <div className="shrink-0 px-3.5 py-1.5 bg-white/85 backdrop-blur-md border-b border-[#e5e7ef] flex items-center justify-between gap-2 z-10">
          <div className="flex items-center gap-1.5 min-w-0 flex-1">
            {/* Step Filter / Search */}
            <div className={cn('relative min-w-[120px]', isSplitView ? 'flex-1 max-w-[190px]' : 'w-48 sm:w-52')}>
              <Search className="w-3.5 h-3.5 text-[#94a3b8] absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
              <input
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="筛选步骤 / 变量..."
                className="w-full h-7 pl-8 pr-6 rounded-lg bg-[#f4f5f8] border border-transparent focus:border-[#2563eb]/45 focus:bg-white text-[11.5px] text-[#18181b] placeholder:text-[#94a3b8] focus:outline-none focus:ring-2 focus:ring-[#2563eb]/12 transition"
              />
              {searchQuery && (
                <button
                  type="button"
                  onClick={() => setSearchQuery('')}
                  className="absolute right-1.5 top-1/2 -translate-y-1/2 p-0.5 rounded text-[#94a3b8] hover:text-[#18181b]"
                >
                  <X className="w-3 h-3" />
                </button>
              )}
            </div>

            {searchQuery && (
              <span className="text-[10.5px] font-mono text-[#b45309] bg-[#fffbeb] border border-[#fde68a] px-1.5 py-0.5 rounded-md whitespace-nowrap shrink-0">
                {matchCount} 命中
              </span>
            )}

            {/* Undo / Redo */}
            <div className="inline-flex items-center rounded-lg bg-[#f4f5f8] border border-[#e6e8ef] p-0.5 shrink-0">
              <Tooltip>
                <TooltipTrigger asChild>
                  <button
                    type="button"
                    disabled={!canUndo}
                    onClick={onUndo}
                    className="p-1 rounded-md text-[#52525b] hover:bg-white hover:text-[#18181b] disabled:opacity-30 transition"
                  >
                    <Undo2 className="w-3.5 h-3.5" />
                  </button>
                </TooltipTrigger>
                <TooltipContent>撤销步骤修改 (Ctrl+Z)</TooltipContent>
              </Tooltip>
              <Tooltip>
                <TooltipTrigger asChild>
                  <button
                    type="button"
                    disabled={!canRedo}
                    onClick={onRedo}
                    className="p-1 rounded-md text-[#52525b] hover:bg-white hover:text-[#18181b] disabled:opacity-30 transition"
                  >
                    <Redo2 className="w-3.5 h-3.5" />
                  </button>
                </TooltipTrigger>
                <TooltipContent>重做步骤修改 (Ctrl+Y)</TooltipContent>
              </Tooltip>
            </div>

            {/* Compact Waits Toggle */}
            {metrics.waits > 0 && (
              <Tooltip>
                <TooltipTrigger asChild>
                  <button
                    type="button"
                    onClick={() => setHideWaits((v) => !v)}
                    className={cn(
                      'inline-flex items-center gap-1 h-7 px-2 rounded-lg border text-[11px] font-medium whitespace-nowrap shrink-0 transition',
                      hideWaits
                        ? 'bg-[#eff6ff] border-[#bfdbfe] text-[#1d4ed8]'
                        : 'bg-white border-[#e4e6ed] text-[#52525b] hover:bg-[#f8f9fc]'
                    )}
                  >
                    <Zap className="w-3 h-3 text-[#d97706] shrink-0" />
                    <span className={cn(isSplitView && 'hidden 2xl:inline')}>
                      {hideWaits ? `已折 ${metrics.waits} 等待` : `精简等待`}
                    </span>
                    <span className="font-mono text-[10px] opacity-75">({metrics.waits})</span>
                  </button>
                </TooltipTrigger>
                <TooltipContent>
                  {hideWaits ? '点击恢复完整等待胶囊显示' : '将中间等待节点折叠为精简刻度，聚焦核心动作'}
                </TooltipContent>
              </Tooltip>
            )}

            {/* Density Toggle */}
            <Tooltip>
              <TooltipTrigger asChild>
                <button
                  type="button"
                  onClick={() => setCompact((v) => !v)}
                  className={cn(
                    'inline-flex items-center gap-1 h-7 px-2 rounded-lg border text-[11px] font-medium whitespace-nowrap shrink-0 transition',
                    compact
                      ? 'bg-[#eff6ff] border-[#bfdbfe] text-[#1d4ed8]'
                      : 'bg-white border-[#e4e6ed] text-[#52525b] hover:bg-[#f8f9fc]'
                  )}
                >
                  <Rows3 className="w-3 h-3 shrink-0" />
                  {!isSplitView && <span className="hidden sm:inline">{compact ? '紧凑' : '舒适'}</span>}
                </button>
              </TooltipTrigger>
              <TooltipContent>{compact ? '切换回舒适卡片密度' : '切换为紧凑卡片密度，一屏看更多步骤'}</TooltipContent>
            </Tooltip>

            {/* Expand / Collapse All Containers */}
            {allContainerIds.length > 0 && (
              <Tooltip>
                <TooltipTrigger asChild>
                  <button
                    type="button"
                    onClick={handleToggleCollapseAll}
                    className="inline-flex items-center gap-1 h-7 px-2 rounded-lg bg-white border border-[#e4e6ed] text-[11px] font-medium text-[#52525b] hover:bg-[#f8f9fc] whitespace-nowrap shrink-0 transition"
                  >
                    {allCollapsed ? <ChevronsUpDown className="w-3 h-3 shrink-0" /> : <ChevronsDownUp className="w-3 h-3 shrink-0" />}
                    {!isSplitView && <span className="hidden sm:inline">{allCollapsed ? '展开分支' : '折叠分支'}</span>}
                  </button>
                </TooltipTrigger>
                <TooltipContent>{allCollapsed ? '展开所有循环与条件容器' : '折叠所有循环与条件容器'}</TooltipContent>
              </Tooltip>
            )}
          </div>

          {/* Right Quiet Telemetry Summary */}
          <div className="flex items-center gap-1.5 text-[11px] text-[#64748b] select-none shrink-0">
            {!isSplitView && (
              <span className="hidden xl:inline-flex items-center gap-1 font-mono tabular-nums whitespace-nowrap">
                <span className="text-[#18181b] font-semibold">{metrics.actions}</span> 动作
                {metrics.containers > 0 && (
                  <>
                    <span className="text-[#cbd5e1] mx-0.5">·</span>
                    <span className="text-[#6d28d9] font-semibold">{metrics.containers}</span> 逻辑块
                  </>
                )}
              </span>
            )}

            {metrics.breakpoints > 0 && (
              <Tooltip>
                <TooltipTrigger asChild>
                  <button
                    type="button"
                    onClick={jumpToNextBreakpoint}
                    className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-[#fef2f2] border border-[#fecaca] text-[#dc2626] font-mono text-[10.5px] font-semibold hover:bg-[#fee2e2] whitespace-nowrap transition"
                  >
                    <span className="w-1.5 h-1.5 rounded-full bg-[#dc2626]" />
                    {metrics.breakpoints} 断点
                  </button>
                </TooltipTrigger>
                <TooltipContent>点击定位到下一个断点步骤</TooltipContent>
              </Tooltip>
            )}
          </div>
        </div>
      )}

      {/* Main Scrollable Flow Spine */}
      <div
        ref={scrollContainerRef}
        className="flex-1 overflow-y-auto px-4 sm:px-6 py-5"
        onDragOver={(e) => {
          if (draggedStepId) e.preventDefault()
        }}
      >
        <div className={cn('mx-auto transition-all', isSplitView ? 'max-w-full' : 'max-w-[820px]')}>
          {workflow.steps.length === 0 ? (
            /* Sculpted Empty State Hero */
            <div className="mt-4 rounded-3xl border border-[#e4e6ed] bg-white/95 backdrop-blur-sm p-10 text-center shadow-[0_12px_36px_-16px_rgba(15,23,42,0.08)] space-y-5">
              <div className="w-14 h-14 rounded-2xl bg-gradient-to-b from-[#eff6ff] to-[#dbeafe] border border-[#bfdbfe] text-[#2563eb] mx-auto flex items-center justify-center shadow-[0_6px_16px_-6px_rgba(37,99,235,0.35)]">
                <Layers className="w-7 h-7" />
              </div>
              <div className="space-y-1.5">
                <h3 className="text-[16px] font-semibold text-[#18181b] tracking-tight">
                  开始编排你的数字员工流程
                </h3>
                <p className="text-xs text-[#64748b] max-w-md mx-auto leading-relaxed">
                  支持高保真键鼠录制、可视化积木编排与 Python 代码双向实时同体编辑；录制途中可随时框选提取数据供后续复用。
                </p>
              </div>
              <div className="flex items-center justify-center gap-2.5 flex-wrap pt-1">
                <Button variant="brand" onClick={onStartRecording}>
                  <CircleDot className="w-4 h-4" /> 开始高保真录制
                </Button>
                <ActionPickerPopover
                  title="选择第一步动作"
                  onSelect={(t) => callbacks.onInsertAt(null, null, t)}
                  trigger={
                    <Button variant="outline">
                      <Plus className="w-4 h-4 text-[#2563eb]" /> 手动添加步骤
                    </Button>
                  }
                />
                {onOpenBlueprints && (
                  <Button variant="outline" onClick={onOpenBlueprints}>
                    <BookOpenCheck className="w-4 h-4 text-[#059669]" /> 导入标准案例
                  </Button>
                )}
                {onSwitchToCode && (
                  <Button variant="ghost" onClick={onSwitchToCode}>
                    <Code2 className="w-4 h-4 text-[#6d28d9]" /> 直接写 Python 代码
                  </Button>
                )}
              </div>
            </div>
          ) : (
            <div>
              {/* Start Cap anchored cleanly on the left spine */}
              <div className="relative flex items-center pb-2.5 select-none">
                <div className="relative w-[50px] shrink-0 flex items-center">
                  <span className="pointer-events-none absolute left-[13px] top-3 -bottom-2.5 w-[1.5px] bg-[#e2e6ef]" />
                  <div className="w-[26px] flex justify-center relative z-10">
                    <span className="w-5 h-5 rounded-full bg-gradient-to-b from-[#2563eb] to-[#1d4ed8] text-white flex items-center justify-center shadow-[0_2px_8px_rgba(37,99,235,0.35)]">
                      <Play className="w-2.5 h-2.5 fill-current ml-0.5" />
                    </span>
                  </div>
                </div>
                <div className="flex items-center gap-2 text-[11px] text-[#64748b] min-w-0">
                  <span className="font-semibold text-[#18181b] shrink-0">流程起点</span>
                  <span className="px-2 py-0.5 rounded-full bg-white/90 border border-[#e4e6ed] text-[10.5px] text-[#64748b] truncate">
                    {isSplitView ? '拖拽排序 · 双击重命名 · 左侧设断点' : '双击卡片名重命名 · 拖拽可跨分支排序 · 点左侧圆点设断点'}
                  </span>
                </div>
              </div>

              {/* Step Tree List */}
              {(() => {
                let seqNo = 0
                return workflow.steps.map((s, i) => (
                  <StepNodeCard
                    key={s.id}
                    step={s}
                    index={i}
                    siblingCount={workflow.steps.length}
                    depth={0}
                    displayNo={getStepPresentation(s.type) === 'connector' ? undefined : ++seqNo}
                    parentId={null}
                    branch={null}
                    selectedStepId={selectedStepId}
                    hoveredSelfId={hoveredSelfId}
                    hoveredCodeStepId={hoveredCodeStepId}
                    activeRunningStepId={activeRunningStepId}
                    stepStates={stepStates}
                    diagnosticsByStep={diagnosticsByStep}
                    allWorkflows={allWorkflows}
                    collapsedIds={effectiveCollapsedIds}
                    hideWaits={hideWaits}
                    compact={compact}
                    searchQuery={searchQuery}
                    packMode={packMode}
                    packIds={packIds}
                    draggedStepId={draggedStepId}
                    dropTarget={dropTarget}
                    setHoveredSelfId={setHoveredSelfId}
                    setDraggedStepId={setDraggedStepId}
                    setDropTarget={setDropTarget}
                    callbacks={fullCallbacks}
                  />
                ))
              })()}

              {/* End Cap + Quick Append Bar */}
              <div className="relative flex items-center pt-3 pb-10">
                <div className="relative w-[50px] shrink-0 flex items-center">
                  <span className="pointer-events-none absolute left-[13px] -top-2 bottom-1/2 w-[1.5px] bg-[#e2e6ef]" />
                  <div className="w-[26px] flex justify-center relative z-10">
                    <span className="w-2.5 h-2.5 rounded-full bg-white border-2 border-[#cbd5e1]" />
                  </div>
                </div>

                <div className="flex-1 flex items-center gap-2 flex-wrap">
                  <ActionPickerPopover
                    title="在流程末尾追加新步骤"
                    onSelect={(t) => callbacks.onInsertAt(null, null, t)}
                    align="start"
                    trigger={
                      <button
                        type="button"
                        className="inline-flex items-center gap-1.5 h-9 px-4 rounded-xl border border-dashed border-[#cbd5e1] hover:border-[#2563eb] bg-white/95 hover:bg-[#eff6ff]/60 text-xs font-medium text-[#475569] hover:text-[#1d4ed8] shadow-[0_1px_2px_rgba(15,23,42,0.03)] transition"
                      >
                        <Plus className="w-3.5 h-3.5" /> 追加新步骤
                      </button>
                    }
                  />

                  <div className="hidden sm:flex items-center gap-1 pl-1">
                    <span className="text-[10.5px] text-[#94a3b8] mr-0.5 select-none">快捷：</span>
                    {QUICK_ADD_ACTIONS.map((qa) => {
                      const QIcon = qa.icon
                      return (
                        <button
                          key={qa.type}
                          type="button"
                          onClick={() => callbacks.onInsertAt(null, null, qa.type)}
                          className="inline-flex items-center gap-1 h-7 px-2.5 rounded-lg bg-white/80 hover:bg-white border border-[#e4e6ed] hover:border-[#cbd5e1] text-[11px] font-medium text-[#52525b] hover:text-[#18181b] transition"
                        >
                          <QIcon className="w-3 h-3 text-[#64748b]" />
                          {qa.label}
                        </button>
                      )
                    })}
                  </div>
                </div>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
