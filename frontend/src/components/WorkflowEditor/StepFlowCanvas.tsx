import React, { useEffect, useMemo, useRef, useState } from 'react'
import {
  ArrowUpRight,
  Blocks,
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
  RotateCw,
  Rows3,
  Search,
  Type,
  Undo2,
  X,
  Zap,
} from 'lucide-react'
import type { DiagnosticIssue, StepExecState, Workflow, WorkflowStep } from '../../types'
import { Button } from '../ui/button'
import { Tooltip, TooltipContent, TooltipTrigger } from '../ui/tooltip'
import { ActionPickerPopover } from './ActionPickerPopover'
import { BranchCurveRail, FLOW_GUTTER_W, getRailIndent, getRailX } from './GitRailColumn'
import { StepNodeCard, type DropTargetState, type StepFlowCallbacks } from './StepNodeCard'
import {
  buildFlattenedFlowRows,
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
  callbacks: Omit<StepFlowCallbacks, 'onToggleCollapse' | 'onToggleExpandSubWorkflow'>
}

const QUICK_ADD_ACTIONS = [
  { type: 'mouse_click', label: '点击', icon: MousePointerClick },
  { type: 'text_input', label: '输入', icon: Type },
  { type: 'condition_if', label: '条件 IF', icon: GitBranch },
  { type: 'loop_list', label: '遍历卡片', icon: Repeat },
  { type: 'call_workflow', label: '子流程', icon: Blocks },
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
  const [expandedSubWfStepIds, setExpandedSubWfStepIds] = useState<Set<string>>(() => new Set())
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

  // Compile flat Git-branch flow graph rows (ZERO width shrinkage across arbitrary depth!)
  const { rows: flowRows } = useMemo(
    () =>
      buildFlattenedFlowRows({
        steps: workflow.steps,
        collapsedIds: effectiveCollapsedIds,
        expandedSubWfStepIds,
        allWorkflows,
        currentWorkflowId: workflow.id,
        dragging: !!draggedStepId,
      }),
    [workflow.steps, effectiveCollapsedIds, expandedSubWfStepIds, allWorkflows, workflow.id, draggedStepId]
  )

  // Top-level rows keep a fixed left edge; nested rows indent by depth
  const rootRailIndent = getRailIndent(0)

  // Scroll selected step into view smoothly when triggered from Code mode or diagnostics
  useEffect(() => {
    if (!selectedStepId || scrollToStepTick === 0) return
    const container = scrollContainerRef.current
    if (!container) return
    const el = container.querySelector<HTMLElement>(`[data-step-id="${CSS.escape(selectedStepId)}"]`)
    if (el) el.scrollIntoView({ behavior: 'smooth', block: 'center' })
  }, [selectedStepId, scrollToStepTick])

  // Auto-scroll active running step into view
  useEffect(() => {
    if (!activeRunningStepId) return
    const container = scrollContainerRef.current
    if (!container) return
    const el = container.querySelector<HTMLElement>(`[data-step-id="${CSS.escape(activeRunningStepId)}"]`)
    if (el) el.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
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

  const handleToggleExpandSubWorkflow = (stepId: string) => {
    setExpandedSubWfStepIds((prev) => {
      const next = new Set(prev)
      if (next.has(stepId)) next.delete(stepId)
      else next.add(stepId)
      return next
    })
  }

  const handleToggleCollapseAll = () => {
    if (allCollapsed) setCollapsedIds(new Set())
    else setCollapsedIds(new Set(allContainerIds))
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
      onToggleExpandSubWorkflow: handleToggleExpandSubWorkflow,
    }),
    [callbacks]
  )

  return (
    <div className="flex-1 flex flex-col min-w-0 min-h-0 af-flow-canvas-bg">
      {/* Sticky Single-Row Minimal Canvas Utility Strip */}
      {workflow.steps.length > 0 && (
        <div className="shrink-0 px-3.5 py-1.5 bg-white/90 backdrop-blur-md border-b border-[#e5e7ef] flex items-center justify-between gap-2 z-10">
          <div className="flex items-center gap-1.5 min-w-0 flex-1">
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
              <span className="text-[10.5px] font-mono text-[#b45309] bg-[#fffbeb] border border-[#fde68a] px-1.5 py-0.5 rounded whitespace-nowrap shrink-0">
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
                <TooltipContent>撤销 (Ctrl+Z)</TooltipContent>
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
                <TooltipContent>重做 (Ctrl+Y)</TooltipContent>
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
                      {hideWaits ? `已折等待` : `精简等待`}
                    </span>
                    <span className="font-mono text-[10px] opacity-75">({metrics.waits})</span>
                  </button>
                </TooltipTrigger>
                <TooltipContent>
                  {hideWaits ? '恢复显示全部等待胶囊' : '将等待节点收紧为刻度，聚焦核心动作'}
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
              <TooltipContent>{compact ? '切换回舒适密度' : '切换为紧凑密度'}</TooltipContent>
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
                <TooltipContent>{allCollapsed ? '展开全部循环与条件分支' : '折叠全部循环与条件分支'}</TooltipContent>
              </Tooltip>
            )}
          </div>

          <div className="flex items-center gap-1.5 text-[11px] text-[#64748b] select-none shrink-0">
            {!isSplitView && (
              <span className="hidden xl:inline-flex items-center gap-1 font-mono tabular-nums whitespace-nowrap">
                <span className="text-[#18181b] font-semibold">{metrics.actions}</span> 动作
                {metrics.containers > 0 && (
                  <>
                    <span className="text-[#cbd5e1] mx-0.5">·</span>
                    <span className="text-[#6d28d9] font-semibold">{metrics.containers}</span> 逻辑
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
                <TooltipContent>定位到下一个断点</TooltipContent>
              </Tooltip>
            )}
          </div>
        </div>
      )}

      {/* Main Scrollable Flat Git-Branch Flow Canvas */}
      <div className="relative flex-1 min-h-0 flex">
        <div
          ref={scrollContainerRef}
          className="flex-1 overflow-y-auto px-4 sm:px-6 py-5"
          onDragOver={(e) => {
            if (draggedStepId) e.preventDefault()
          }}
        >
          <div className={cn('mx-auto transition-all', isSplitView ? 'max-w-full' : 'max-w-[980px]')}>
          {workflow.steps.length === 0 ? (
            <div className="mt-4 rounded-2xl border border-[#e4e6ed] bg-white p-10 text-center shadow-[0_6px_24px_-12px_rgba(15,23,42,0.06)] space-y-5">
              <div className="w-12 h-12 rounded-xl bg-[#eff6ff] border border-[#dbeafe] text-[#2563eb] mx-auto flex items-center justify-center">
                <Layers className="w-6 h-6" />
              </div>
              <div className="space-y-1.5">
                <h3 className="text-[15px] font-semibold text-[#18181b]">开始编排你的流程或组件积木</h3>
                <p className="text-xs text-[#64748b] max-w-md mx-auto leading-relaxed">
                  支持高保真键鼠录制、像搭积木一样嵌套子流程组件，并与 Python 代码实时双向联动。
                </p>
              </div>
              <div className="flex items-center justify-center gap-2 flex-wrap pt-1">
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
                    <Code2 className="w-4 h-4 text-[#6d28d9]" /> 直接写 Python
                  </Button>
                )}
              </div>
            </div>
          ) : (
            <div>
              {/* Start Cap anchored cleanly on Track 0 */}
              <div className="flex items-center h-7 select-none">
                <div className="shrink-0" style={{ width: FLOW_GUTTER_W }} />
                <div className="relative shrink-0 h-full" style={{ width: rootRailIndent }}>
                  <svg className="w-full h-full overflow-visible" aria-hidden="true">
                    <line x1={getRailX(0)} y1="50%" x2={getRailX(0)} y2="100%" stroke="#cbd5e1" strokeWidth={1.75} />
                    <circle cx={getRailX(0)} cy={14} r={5.5} fill="#2563eb" />
                    <polygon points={`${getRailX(0) - 1.5},11 ${getRailX(0) - 1.5},17 ${getRailX(0) + 3},14`} fill="#ffffff" />
                  </svg>
                </div>
                <div className="flex items-center gap-2 text-[11px] text-[#64748b] min-w-0">
                  <span className="font-semibold text-[#18181b] shrink-0">流程起点</span>
                  <span className="text-[10.5px] text-[#94a3b8] truncate">
                    {isSplitView ? '点左侧节点设断点 · 拖拽可跨分支' : '点击轨道节点设断点 · 双击改名 · 拖拽可跨分支排序'}
                  </span>
                </div>
              </div>

              {/* Flat Git-Branch Rows */}
              {flowRows.map((row) => {
                if (row.kind === 'step') {
                  return (
                    <StepNodeCard
                      key={row.key}
                      rowKey={row.key}
                      step={row.step}
                      index={row.index}
                      siblingCount={row.siblingCount}
                      depth={row.depth}
                      track={row.track}
                      railColor={row.railColor}
                      activeRails={row.activeRails}
                      hierarchicalNo={row.hierarchicalNo}
                      parentId={row.parentId}
                      branch={row.branch}
                      isFirstRoot={false}
                      isLastRoot={false}
                      hasChildrenOpen={row.hasChildrenOpen}
                      isReadOnlySubWf={row.isReadOnlySubWf}
                      subWorkflowId={row.subWorkflowId}
                      subWorkflowName={row.subWorkflowName}
                      isDashed={row.isDashed}
                      isCollapsed={effectiveCollapsedIds.has(row.step.id)}
                      isSubWfExpanded={expandedSubWfStepIds.has(row.step.id)}
                      selectedStepId={selectedStepId}
                      hoveredSelfId={hoveredSelfId}
                      hoveredCodeStepId={hoveredCodeStepId}
                      activeRunningStepId={activeRunningStepId}
                      stepStates={stepStates}
                      diagnosticsByStep={diagnosticsByStep}
                      allWorkflows={allWorkflows}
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
                  )
                }

                if (row.kind === 'branch_header') {
                  const laneKey = `${row.parentStep.id}:${row.branch}`
                  const isLaneDrop = !row.isDashed && dropTarget?.laneKey === laneKey
                  return (
                    <div
                      key={row.key}
                      className="flex items-center h-7 select-none"
                      onDragOver={(e) => {
                        if (row.isDashed || !draggedStepId) return
                        e.preventDefault()
                        e.stopPropagation()
                        setDropTarget({ parentId: row.parentStep.id, branch: row.branch, index: 0, laneKey })
                      }}
                      onDrop={(e) => {
                        if (row.isDashed || !draggedStepId) return
                        e.preventDefault()
                        e.stopPropagation()
                        const srcId = draggedStepId
                        setDraggedStepId(null)
                        setDropTarget(null)
                        callbacks.onDropStep(srcId, row.parentStep.id, row.branch, 0)
                      }}
                    >
                      <div className="shrink-0" style={{ width: FLOW_GUTTER_W }} />
                      <BranchCurveRail
                        railWidth={getRailIndent(row.depth)}
                        fromTrack={row.fromTrack}
                        toTrack={row.toTrack}
                        railColor={row.railColor}
                        activeRails={row.activeRails}
                        isDashed={row.isDashed}
                        kind="fork"
                      />
                      <div
                        className={cn(
                          'flex-1 min-w-0 flex items-center justify-between gap-2 pl-1 pr-1 rounded-lg transition',
                          isLaneDrop && 'bg-[#eff6ff] ring-1 ring-[#3b82f6]/50'
                        )}
                      >
                        <div className="flex items-center gap-1.5 min-w-0">
                          <span
                            className="w-1.5 h-1.5 rounded-full shrink-0"
                            style={{ backgroundColor: row.railColor }}
                          />
                          <span className="text-[11px] font-medium text-[#475569] truncate">{row.label}</span>
                          <span className="font-mono text-[10px] text-[#94a3b8]">({row.count})</span>
                        </div>

                        {row.isDashed && row.subWorkflowId ? (
                          <button
                            type="button"
                            onClick={() => callbacks.onOpenSubWorkflow?.(row.subWorkflowId!)}
                            className="inline-flex items-center gap-0.5 text-[10.5px] font-medium text-[#4f46e5] hover:underline shrink-0"
                          >
                            <span>进入编辑「{row.subWorkflowName}」</span>
                            <ArrowUpRight className="w-3 h-3" />
                          </button>
                        ) : !row.isDashed ? (
                          <ActionPickerPopover
                            title={`向「${row.label}」添加步骤`}
                            align="end"
                            onSelect={(t) => callbacks.onInsertAt(row.parentStep.id, row.branch, t)}
                            trigger={
                              <button
                                type="button"
                                className="inline-flex items-center gap-0.5 px-2 py-0.5 rounded-md bg-white/90 hover:bg-white border border-[#e4e6ed] hover:border-[#2563eb]/50 text-[10.5px] font-medium text-[#52525b] hover:text-[#1d4ed8] transition"
                              >
                                <Plus className="w-3 h-3" /> 添加步骤
                              </button>
                            }
                          />
                        ) : null}
                      </div>
                    </div>
                  )
                }

                if (row.kind === 'branch_empty') {
                  const laneKey = `${row.parentStep.id}:${row.branch}:empty`
                  const isLaneDrop = !row.isDashed && dropTarget?.laneKey === laneKey
                  return (
                    <div
                      key={row.key}
                      className="flex items-stretch"
                      onDragOver={(e) => {
                        if (row.isDashed || !draggedStepId) return
                        e.preventDefault()
                        e.stopPropagation()
                        setDropTarget({ parentId: row.parentStep.id, branch: row.branch, index: 0, laneKey })
                      }}
                      onDrop={(e) => {
                        if (row.isDashed || !draggedStepId) return
                        e.preventDefault()
                        e.stopPropagation()
                        const srcId = draggedStepId
                        setDraggedStepId(null)
                        setDropTarget(null)
                        callbacks.onDropStep(srcId, row.parentStep.id, row.branch, 0)
                      }}
                    >
                      <div className="shrink-0" style={{ width: FLOW_GUTTER_W }} />
                      <div className="relative shrink-0" style={{ width: getRailIndent(row.depth) }}>
                        <svg className="absolute inset-0 w-full h-full overflow-visible" aria-hidden="true">
                          {row.activeRails.map((r) => (
                            <line
                              key={r.track}
                              x1={getRailX(r.track)}
                              y1="0%"
                              x2={getRailX(r.track)}
                              y2="100%"
                              stroke={r.color}
                              strokeWidth={r.track === row.track ? 1.75 : 1.35}
                              strokeOpacity={r.track === row.track ? 0.85 : 0.55}
                              strokeDasharray={r.dashed ? '3 3' : undefined}
                            />
                          ))}
                        </svg>
                      </div>
                      <div className="flex-1 min-w-0 py-1">
                        <div
                          className={cn(
                            'px-3 py-2 rounded-lg border border-dashed text-[11px] transition',
                            isLaneDrop
                              ? 'border-[#2563eb] bg-[#eff6ff] text-[#1d4ed8] font-medium'
                              : 'border-[#dfe3ec] bg-white/60 text-[#94a3b8]'
                          )}
                        >
                          {isLaneDrop ? '松开鼠标即可放入此分支' : row.label}
                        </div>
                      </div>
                    </div>
                  )
                }

                // row.kind === 'branch_footer' (Git merge curve back into parent trunk)
                return (
                  <div key={row.key} className="flex items-center h-7 select-none">
                    <div className="shrink-0" style={{ width: FLOW_GUTTER_W }} />
                    <BranchCurveRail
                      railWidth={getRailIndent(row.depth)}
                      fromTrack={row.fromTrack}
                      toTrack={row.toTrack}
                      railColor={row.railColor}
                      activeRails={row.activeRails}
                      isDashed={row.isDashed}
                      kind="merge"
                    />
                    <div className="flex-1 min-w-0 flex items-center justify-between gap-2 pl-1 text-[10.5px] text-[#94a3b8]">
                      <div className="flex items-center gap-1.5 min-w-0">
                        {row.isLoop && row.loopHint && (
                          <span className="inline-flex items-center gap-1 truncate">
                            <RotateCw className="w-2.5 h-2.5 shrink-0" style={{ color: row.railColor }} />
                            <span className="truncate">{row.loopHint}</span>
                          </span>
                        )}
                        {row.isDashed && row.subWorkflowName && (
                          <span className="text-[#818cf8] truncate">↵ 返回主流程继续执行</span>
                        )}
                      </div>

                      {row.showAddElse && (
                        <ActionPickerPopover
                          title="添加 ELSE 否则分支步骤"
                          align="end"
                          onSelect={(t) => callbacks.onInsertAt(row.parentStep.id, 'else_children', t)}
                          trigger={
                            <button
                              type="button"
                              className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded bg-white/80 hover:bg-[#fffbeb] border border-[#e4e6ed] hover:border-[#fcd34d] text-[10px] font-medium text-[#71717a] hover:text-[#b45309] transition shrink-0"
                            >
                              <Plus className="w-2.5 h-2.5" /> 添加 ELSE 分支
                            </button>
                          }
                        />
                      )}
                    </div>
                  </div>
                )
              })}

              {/* End Cap + Quick Append Strip anchored cleanly on Track 0 */}
              <div className="flex items-center pt-2 pb-10">
                <div className="shrink-0" style={{ width: FLOW_GUTTER_W }} />
                <div className="relative shrink-0 h-9" style={{ width: rootRailIndent }}>
                  <svg className="w-full h-full overflow-visible" aria-hidden="true">
                    <line x1={getRailX(0)} y1="-8" x2={getRailX(0)} y2="50%" stroke="#cbd5e1" strokeWidth={1.75} />
                    <circle cx={getRailX(0)} cy={18} r={4} fill="#ffffff" stroke="#cbd5e1" strokeWidth={2} />
                  </svg>
                </div>

                <div className="flex-1 flex items-center gap-1.5 flex-wrap">
                  <ActionPickerPopover
                    title="在流程末尾追加新步骤"
                    onSelect={(t) => callbacks.onInsertAt(null, null, t)}
                    align="start"
                    trigger={
                      <button
                        type="button"
                        className="inline-flex items-center gap-1.5 h-8 px-3.5 rounded-xl border border-dashed border-[#cbd5e1] hover:border-[#2563eb] bg-white hover:bg-[#f4f8ff] text-xs font-medium text-[#475569] hover:text-[#1d4ed8] transition"
                      >
                        <Plus className="w-3.5 h-3.5" /> 追加新步骤
                      </button>
                    }
                  />

                  <div className="hidden sm:flex items-center gap-1 pl-0.5 flex-wrap">
                    {QUICK_ADD_ACTIONS.map((qa) => {
                      const QIcon = qa.icon
                      return (
                        <button
                          key={qa.type}
                          type="button"
                          onClick={() => callbacks.onInsertAt(null, null, qa.type)}
                          className="inline-flex items-center gap-1 h-7 px-2 rounded-lg bg-white/85 hover:bg-white border border-[#e5e7ef] hover:border-[#cbd5e1] text-[11px] font-medium text-[#52525b] hover:text-[#18181b] transition"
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
    </div>
  )
}
