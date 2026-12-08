import React, { useMemo, useState } from 'react'
import {
  AlertTriangle,
  ArrowDown,
  ArrowRight,
  ArrowUp,
  ArrowUpRight,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  CircleDot,
  Clock,
  Code2,
  Copy,
  Crosshair,
  Eye,
  EyeOff,
  FastForward,
  GripVertical,
  Loader2,
  MessageSquare,
  Plus,
  Power,
  Smartphone,
  StepForward,
  Trash2,
  XCircle,
  Zap,
} from 'lucide-react'
import type { DiagnosticIssue, StepExecState, Workflow, WorkflowStep } from '../../types'
import { getStepVisualMeta } from '../ui/BrandIcons'
import { Tooltip, TooltipContent, TooltipTrigger } from '../ui/tooltip'
import { Popover, PopoverContent, PopoverTrigger } from '../ui/popover'
import { ActionPickerPopover } from './ActionPickerPopover'
import { StepRailCell } from './GitRailColumn'
import {
  buildStepVisualSummary,
  formatDurationCompact,
  type StepChip,
} from './stepRegistry'
import {
  collectFoldedSummary,
  stepMatchesQuery,
  type ActiveRail,
  type BranchKey,
} from './stepTree'
import { cn } from '../../lib/utils'

export interface DropTargetState {
  parentId: string | null
  branch: BranchKey | null
  index: number
  laneKey?: string
}

export interface StepFlowCallbacks {
  onSelectStep: (stepId: string) => void
  onHoverStep?: (stepId: string | null) => void
  onOpenCodeForStep?: (stepId: string) => void
  onOpenSubWorkflow?: (workflowId: string) => void
  onToggleExpandSubWorkflow?: (stepId: string) => void
  onToggleBreakpoint: (stepId: string) => void
  onToggleEnabled: (stepId: string) => void
  onDuplicateStep: (stepId: string) => void
  onDeleteStep: (stepId: string) => void
  onMoveStep: (stepId: string, dir: -1 | 1) => void
  onRenameStep: (stepId: string, newName: string) => void
  onToggleSmartWait: (stepId: string) => void
  onInsertAt: (parentId: string | null, branch: BranchKey | null, actionType: string, index?: number) => void
  onRunToStep: (stepId: string) => void
  onRunFromStep: (stepId: string) => void
  onReplayThenRecord: (stepId: string) => void
  onTogglePackId: (stepId: string) => void
  onToggleCollapse: (stepId: string) => void
  onDropStep: (draggedId: string, targetParentId: string | null, targetBranch: BranchKey | null, targetIndex: number) => void
}

interface FlatStepRowProps {
  rowKey: string
  step: WorkflowStep
  index: number
  siblingCount: number
  depth: number
  track: number
  railWidth: number
  railColor: string
  activeRails: ActiveRail[]
  hierarchicalNo?: string
  parentId: string | null
  branch: BranchKey | null
  isFirstRoot: boolean
  isLastRoot: boolean
  hasChildrenOpen: boolean
  isReadOnlySubWf?: boolean
  subWorkflowId?: string
  subWorkflowName?: string
  isDashed?: boolean
  isCollapsed: boolean
  isSubWfExpanded: boolean
  selectedStepId: string | null
  hoveredSelfId: string | null
  hoveredCodeStepId?: string | null
  activeRunningStepId?: string | null
  stepStates: Record<string, StepExecState>
  diagnosticsByStep: Record<string, DiagnosticIssue[]>
  allWorkflows: Workflow[]
  hideWaits: boolean
  compact: boolean
  searchQuery: string
  packMode: boolean
  packIds: Set<string>
  draggedStepId: string | null
  dropTarget: DropTargetState | null
  setHoveredSelfId: (id: string | null) => void
  setDraggedStepId: (id: string | null) => void
  setDropTarget: (target: DropTargetState | null) => void
  callbacks: StepFlowCallbacks
}

/** Renders inline text with crisp restrained sapphire {{variable}} tokens */
function HighlightedVars({ text }: { text: string }) {
  if (!text) return null
  const parts = text.split(/(\{\{[^}]+\}\})/g)
  return (
    <>
      {parts.map((part, i) =>
        part.startsWith('{{') && part.endsWith('}}') ? (
          <span
            key={i}
            className="inline-flex items-center px-1 py-[0.5px] mx-0.5 rounded bg-[#eff6ff] border border-[#dbeafe] text-[#1d4ed8] font-mono text-[10.5px] font-medium leading-[15px]"
          >
            {part}
          </span>
        ) : (
          <span key={i}>{part}</span>
        )
      )}
    </>
  )
}

const FLAG_TONES: Record<string, string> = {
  neutral: 'bg-[#f4f5f7] text-[#52525b] border-[#e7e9ef]',
  blue: 'bg-[#f2f7ff] text-[#1d4ed8] border-[#dbeafe]',
  emerald: 'bg-[#f0fdf7] text-[#047857] border-[#d1fae5]',
  amber: 'bg-[#fffbeb] text-[#b45309] border-[#fde68a]',
  violet: 'bg-[#f7f4ff] text-[#6d28d9] border-[#ede9fe]',
  rose: 'bg-[#fff5f6] text-[#be123c] border-[#fecdd3]',
  fuchsia: 'bg-[#fdf4ff] text-[#a21caf] border-[#f5d0fe]',
}

const HTTP_METHOD_STYLES: Record<string, string> = {
  GET: 'bg-[#f0fdf7] text-[#047857] border-[#a7f3d0]',
  POST: 'bg-[#f2f7ff] text-[#1d4ed8] border-[#bfdbfe]',
  PUT: 'bg-[#fffbeb] text-[#b45309] border-[#fde68a]',
  PATCH: 'bg-[#f7f4ff] text-[#6d28d9] border-[#ddd6fe]',
  DELETE: 'bg-[#fff5f6] text-[#be123c] border-[#fecdd3]',
}

function StepChipsRow({ chips }: { chips: StepChip[] }) {
  if (!chips.length) return null
  return (
    <div className="flex items-center flex-wrap gap-1.5 mt-1 min-w-0">
      {chips.map((chip, idx) => {
        switch (chip.kind) {
          case 'coord':
            return (
              <span
                key={idx}
                className="inline-flex items-center gap-1 px-1.5 py-[1.5px] rounded bg-[#f5f7fa] border border-[#e5e8f0] font-mono text-[10.5px] text-[#334155] tabular-nums max-w-full truncate"
              >
                <Crosshair className="w-2.5 h-2.5 text-[#3b82f6] shrink-0" />
                <span className="truncate">{chip.label}</span>
              </span>
            )

          case 'selector':
            return (
              <span
                key={idx}
                className="inline-flex items-center gap-1 px-1.5 py-[1.5px] rounded bg-[#f5f6f9] border border-[#e6e8ef] font-mono text-[10.5px] text-[#3f3f46] max-w-[300px] truncate"
                title={chip.label}
              >
                {chip.prefix && <span className="text-[#8b92a2] font-sans font-medium shrink-0">{chip.prefix}</span>}
                <span className="truncate">
                  <HighlightedVars text={chip.label} />
                </span>
              </span>
            )

          case 'keycap':
            return (
              <span key={idx} className="inline-flex items-center gap-1">
                {chip.keys.map((k, ki) => (
                  <React.Fragment key={ki}>
                    {ki > 0 && <span className="text-[10px] text-[#a1a1aa] font-medium">+</span>}
                    <kbd className="inline-flex items-center justify-center min-w-[20px] h-[19px] px-1.5 rounded-[5px] bg-[#fbfcfd] border border-[#d6dae2] shadow-[0_1px_0_#d6dae2] font-mono text-[10px] font-semibold text-[#27272a] leading-none">
                      {k}
                    </kbd>
                  </React.Fragment>
                ))}
              </span>
            )

          case 'text':
            return (
              <span
                key={idx}
                className="inline-flex items-center gap-1 px-1.5 py-[1.5px] rounded bg-[#f8f9fb] border border-[#e8eaf0] text-[11px] text-[#3f3f46] max-w-[340px] truncate"
                title={chip.value}
              >
                {chip.prefix && <span className="text-[#71717a] text-[10.5px] shrink-0">{chip.prefix}</span>}
                <span className="truncate">
                  <HighlightedVars text={chip.value} />
                </span>
              </span>
            )

          case 'var_out':
            return (
              <span
                key={idx}
                className="inline-flex items-center gap-1 px-1.5 py-[1.5px] rounded bg-[#f0fdf7] border border-[#bbf7d0] font-mono text-[10.5px] font-medium text-[#047857] shrink-0"
              >
                <ArrowRight className="w-2.5 h-2.5 text-[#10b981]" />
                {`{{${chip.name}}}`}
              </span>
            )

          case 'var_assign':
            return (
              <span
                key={idx}
                className="inline-flex items-center gap-1.5 px-1.5 py-[1.5px] rounded bg-[#f5f8f6] border border-[#dcece2] font-mono text-[10.5px] text-[#1e293b] max-w-[380px] truncate"
              >
                <span className="text-[#047857] font-semibold shrink-0">{`{{${chip.key}}}`}</span>
                <span className="text-[#94a3b8]">=</span>
                <span className="truncate text-[#475569]">
                  <HighlightedVars text={chip.value} />
                </span>
                {chip.isExpr && (
                  <span className="px-1 rounded bg-[#ede9fe] text-[#6d28d9] text-[9.5px] font-sans shrink-0">Py</span>
                )}
              </span>
            )

          case 'method':
            return (
              <span key={idx} className="inline-flex items-center gap-1.5 max-w-[340px] min-w-0">
                <span
                  className={cn(
                    'px-1.5 py-[1px] rounded border font-mono text-[10px] font-bold tracking-wide shrink-0',
                    HTTP_METHOD_STYLES[chip.method] || HTTP_METHOD_STYLES.GET
                  )}
                >
                  {chip.method}
                </span>
                <span className="font-mono text-[10.5px] text-[#52525b] truncate" title={chip.url}>
                  <HighlightedVars text={chip.url} />
                </span>
              </span>
            )

          case 'condition':
            return (
              <span
                key={idx}
                className="inline-flex items-center gap-1 px-2 py-[1.5px] rounded-md bg-[#fffdf6] border border-[#fde68a] text-[11px] text-[#451a03] max-w-full overflow-hidden"
              >
                {chip.negate && (
                  <span className="px-1 py-0 rounded bg-[#fef2f2] text-[#dc2626] font-mono text-[9.5px] font-bold shrink-0">
                    NOT
                  </span>
                )}
                <span className="font-mono text-[10.5px] truncate max-w-[180px]">
                  <HighlightedVars text={chip.left} />
                </span>
                {chip.op && (
                  <span className="px-1 py-0 rounded bg-[#fef3c7] text-[#b45309] font-semibold text-[10px] shrink-0">
                    {chip.op}
                  </span>
                )}
                {chip.right !== undefined && (
                  <span className="font-medium text-[#18181b] truncate max-w-[160px]">
                    「<HighlightedVars text={chip.right} />」
                  </span>
                )}
              </span>
            )

          case 'template':
            return (
              <span
                key={idx}
                className="inline-flex items-center gap-1.5 px-1.5 py-[1.5px] rounded bg-[#fffbeb] border border-[#fde68a] text-[10.5px] text-[#92400e]"
              >
                <span className="font-mono truncate max-w-[150px]">{chip.filename}</span>
                {chip.confidence !== undefined && (
                  <span className="px-1 rounded bg-white/80 text-[#b45309] font-mono text-[9.5px] tabular-nums">
                    {Math.round(chip.confidence * 100)}%
                  </span>
                )}
              </span>
            )

          case 'target':
            return (
              <span
                key={idx}
                className="inline-flex items-center gap-1 px-1.5 py-[1.5px] rounded bg-[#f5f6f9] border border-[#e6e8ef] text-[11px] text-[#27272a] max-w-[260px] truncate"
              >
                {chip.prefix && <span className="text-[#71717a] text-[10px] shrink-0">{chip.prefix}</span>}
                <span className="font-medium truncate">
                  <HighlightedVars text={chip.label} />
                </span>
              </span>
            )

          case 'flag':
            return (
              <span
                key={idx}
                className={cn(
                  'inline-flex items-center px-1.5 py-[1px] rounded border text-[10px] font-medium leading-[15px] whitespace-nowrap shrink-0',
                  FLAG_TONES[chip.tone || 'neutral']
                )}
              >
                {chip.label}
              </span>
            )

          default:
            return null
        }
      })}
    </div>
  )
}

export const StepNodeCard: React.FC<FlatStepRowProps> = ({
  rowKey,
  step,
  index,
  siblingCount,
  depth,
  track,
  railWidth,
  railColor,
  activeRails,
  hierarchicalNo,
  parentId,
  branch,
  isFirstRoot,
  isLastRoot,
  hasChildrenOpen,
  isReadOnlySubWf = false,
  subWorkflowId,
  subWorkflowName,
  isDashed = false,
  isCollapsed,
  isSubWfExpanded,
  selectedStepId,
  hoveredSelfId,
  hoveredCodeStepId,
  activeRunningStepId,
  stepStates,
  diagnosticsByStep,
  allWorkflows,
  hideWaits,
  compact,
  searchQuery,
  packMode,
  packIds,
  draggedStepId,
  dropTarget,
  setHoveredSelfId,
  setDraggedStepId,
  setDropTarget,
  callbacks,
}) => {
  const [editingName, setEditingName] = useState(false)
  const [nameDraft, setNameDraft] = useState(step.name)

  const vis = getStepVisualMeta(step.type)
  const Icon = vis.icon
  const summary = useMemo(() => buildStepVisualSummary(step, allWorkflows), [step, allWorkflows])
  const tier = summary.tier
  const accent = summary.accent
  const p = step.params || {}

  const isSelected = !isReadOnlySubWf && selectedStepId === step.id
  const isHoveredSelf = hoveredSelfId === rowKey
  const isCodeHovered = !isReadOnlySubWf && hoveredCodeStepId === step.id && !isSelected
  const isDraggingSelf = !isReadOnlySubWf && draggedStepId === step.id
  const st = stepStates[step.id]
  const stName = st?.status
  const isActiveStep = activeRunningStepId === step.id || stName === 'running'
  const issues = !isReadOnlySubWf ? diagnosticsByStep[step.id] || [] : []
  const errorIssue = issues.find((i) => i.severity === 'error')
  const warnIssue = issues.find((i) => i.severity === 'warning')
  const isSearchMatch = searchQuery.trim().length > 0 && stepMatchesQuery(step, searchQuery)
  const isLast = index === siblingCount - 1
  const isContainer = tier === 'container'
  const isCallWorkflow = step.type === 'call_workflow' && !isReadOnlySubWf
  const targetSubWf = isCallWorkflow && p.workflow_id ? allWorkflows.find((w) => w.id === p.workflow_id) : undefined

  const foldedInfo = useMemo(
    () => (isContainer && isCollapsed ? collectFoldedSummary(step) : null),
    [isContainer, isCollapsed, step]
  )

  const isDropBefore =
    !isReadOnlySubWf &&
    dropTarget &&
    !dropTarget.laneKey &&
    dropTarget.parentId === parentId &&
    dropTarget.branch === branch &&
    dropTarget.index === index

  const isDropAfter =
    !isReadOnlySubWf &&
    dropTarget &&
    !dropTarget.laneKey &&
    dropTarget.parentId === parentId &&
    dropTarget.branch === branch &&
    dropTarget.index === index + 1 &&
    isLast

  const selectThis = (e: React.MouseEvent) => {
    e.stopPropagation()
    if (isReadOnlySubWf) {
      if (subWorkflowId) callbacks.onOpenSubWorkflow?.(subWorkflowId)
      return
    }
    if (packMode && depth === 0) {
      callbacks.onTogglePackId(step.id)
      return
    }
    callbacks.onSelectStep(step.id)
  }

  const commitInlineName = () => {
    const trimmed = nameDraft.trim()
    setEditingName(false)
    if (trimmed && trimmed !== step.name) {
      callbacks.onRenameStep(step.id, trimmed)
    } else {
      setNameDraft(step.name)
    }
  }

  const renderStateIcon = (cls: string) => {
    if (stName === 'running') return <Loader2 className={cn(cls, 'text-[#2563eb] animate-spin')} />
    if (stName === 'ok') return <CheckCircle2 className={cn(cls, 'text-[#16a34a]')} />
    if (stName === 'error' || stName === 'error_paused') return <XCircle className={cn(cls, 'text-[#dc2626]')} />
    if (stName === 'waiting_approval') return <Smartphone className={cn(cls, 'text-[#a21caf]')} />
    return <Icon className={cls} />
  }

  const railNodeDotColor =
    stName === 'running'
      ? '#2563eb'
      : stName === 'ok'
      ? '#16a34a'
      : stName === 'error' || stName === 'error_paused'
      ? '#dc2626'
      : isSelected
      ? '#2563eb'
      : isContainer || isCallWorkflow
      ? accent.railHex
      : track === 0
      ? '#94a3b8'
      : railColor

  const handleRowDragOver = (e: React.DragEvent) => {
    if (isReadOnlySubWf || !draggedStepId || draggedStepId === step.id) return
    e.preventDefault()
    e.stopPropagation()
    const rect = (e.currentTarget as HTMLElement).getBoundingClientRect()
    const midY = rect.top + rect.height / 2
    const targetIdx = e.clientY < midY ? index : index + 1
    setDropTarget({ parentId, branch, index: targetIdx })
  }

  const handleRowDrop = (e: React.DragEvent) => {
    if (isReadOnlySubWf) return
    e.preventDefault()
    e.stopPropagation()
    const srcId = draggedStepId
    const target = dropTarget
    setDraggedStepId(null)
    setDropTarget(null)
    if (!srcId || !target || srcId === step.id) return
    callbacks.onDropStep(srcId, target.parentId, target.branch, target.index)
  }

  // ---- Left Unified Gutter (Consistent Breakpoint + Number across ALL nesting depths!) ----
  const unifiedGutter = (
    <div className="w-[54px] shrink-0 flex items-center gap-1 select-none pr-1">
      {isReadOnlySubWf ? (
        <span className="w-full text-right pr-1 font-mono text-[10px] text-[#818cf8] tabular-nums">
          {hierarchicalNo ? `↳${hierarchicalNo}` : '·'}
        </span>
      ) : tier === 'connector' ? (
        <span className="w-full" />
      ) : (
        <>
          <Tooltip>
            <TooltipTrigger asChild>
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation()
                  callbacks.onToggleBreakpoint(step.id)
                }}
                className="group/bp w-5 h-5 flex items-center justify-center shrink-0"
              >
                <span
                  className={cn(
                    'rounded-full transition-all duration-150',
                    step.breakpoint
                      ? 'w-2.5 h-2.5 bg-[#dc2626] ring-[3px] ring-[#fecaca]'
                      : isActiveStep
                      ? 'w-2.5 h-2.5 bg-[#2563eb] ring-[3px] ring-[#bfdbfe]'
                      : stName === 'ok'
                      ? 'w-2 h-2 bg-[#16a34a]'
                      : 'w-[7px] h-[7px] bg-[#d4d8e2] group-hover/bp:w-2.5 group-hover/bp:h-2.5 group-hover/bp:bg-[#ef4444]/65'
                  )}
                />
              </button>
            </TooltipTrigger>
            <TooltipContent>{step.breakpoint ? '点击取消断点 (F9)' : '点击设置断点 (F9)'}</TooltipContent>
          </Tooltip>
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation()
              callbacks.onToggleBreakpoint(step.id)
            }}
            className={cn(
              'flex-1 text-left font-mono text-[10.5px] leading-none tabular-nums truncate transition-colors',
              step.breakpoint
                ? 'text-[#dc2626] font-bold'
                : isSelected
                ? 'text-[#2563eb] font-semibold'
                : isCodeHovered
                ? 'text-[#4f46e5] font-medium'
                : 'text-[#94a3b8] hover:text-[#475569]'
            )}
            title={`步骤 ${hierarchicalNo || ''}（点击切换断点）`}
          >
            {hierarchicalNo}
          </button>
        </>
      )}
    </div>
  )

  // ---- Compact Wait Connector when `hideWaits` is active ----
  if (tier === 'connector' && hideWaits) {
    const recorded = Number(p.ms ?? 1000)
    const idleCap = Number(p.idle_cap_ms ?? 1400)
    return (
      <div
        data-step-id={isReadOnlySubWf ? undefined : step.id}
        className="relative flex items-stretch h-4"
        onMouseOver={(e) => {
          e.stopPropagation()
          setHoveredSelfId(rowKey)
        }}
        onMouseLeave={() => {
          if (hoveredSelfId === rowKey) setHoveredSelfId(null)
        }}
      >
        {unifiedGutter}
        <StepRailCell
          railWidth={railWidth}
          track={track}
          railColor={railColor}
          activeRails={activeRails}
          isDashed={isDashed}
          dotColor={p.smart_wait ? '#d97706' : '#94a3b8'}
          isConnector
          isFirstRoot={isFirstRoot}
          isLastRoot={isLastRoot}
        />
        <div className="flex items-center pl-1">
          <Tooltip>
            <TooltipTrigger asChild>
              <button
                type="button"
                onClick={selectThis}
                className={cn(
                  'inline-flex items-center gap-1 h-4 px-1.5 rounded-full text-[9.5px] font-mono transition',
                  isSelected
                    ? 'bg-[#eff6ff] text-[#1d4ed8] ring-1 ring-[#93c5fd]'
                    : 'text-[#94a3b8] hover:bg-white hover:text-[#52525b]'
                )}
              >
                {p.smart_wait ? <Zap className="w-2.5 h-2.5 text-[#d97706]" /> : <Clock className="w-2.5 h-2.5" />}
                <span>{p.smart_wait ? `≤${formatDurationCompact(idleCap)}` : formatDurationCompact(recorded)}</span>
              </button>
            </TooltipTrigger>
            <TooltipContent>{step.name} · {summary.plainText}</TooltipContent>
          </Tooltip>
        </div>
      </div>
    )
  }

  // ---- Floating Glass Action Dock (Strictly per hovered card!) ----
  const floatingDock = !isReadOnlySubWf && (
    <div
      onClick={(e) => e.stopPropagation()}
      onMouseEnter={(e) => {
        e.stopPropagation()
        setHoveredSelfId(rowKey)
      }}
      className={cn(
        'absolute -top-3.5 right-2.5 z-30 inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded-lg bg-white/95 backdrop-blur-md border border-[#dfe3ec] shadow-[0_6px_16px_-4px_rgba(15,23,42,0.14)] transition-all duration-150',
        isHoveredSelf
          ? 'opacity-100 translate-y-0 pointer-events-auto'
          : 'opacity-0 translate-y-0.5 pointer-events-none focus-within:opacity-100 focus-within:translate-y-0 focus-within:pointer-events-auto'
      )}
    >
      {callbacks.onOpenCodeForStep && (
        <Tooltip>
          <TooltipTrigger asChild>
            <button
              type="button"
              onClick={() => callbacks.onOpenCodeForStep?.(step.id)}
              className="p-1 rounded-md text-[#64748b] hover:bg-[#eff6ff] hover:text-[#2563eb] transition"
            >
              <Code2 className="w-3.5 h-3.5" />
            </button>
          </TooltipTrigger>
          <TooltipContent>在代码中定位</TooltipContent>
        </Tooltip>
      )}
      {depth === 0 && (
        <>
          <Tooltip>
            <TooltipTrigger asChild>
              <button
                type="button"
                onClick={() => callbacks.onRunToStep(step.id)}
                className="p-1 rounded-md text-[#64748b] hover:bg-[#eff6ff] hover:text-[#2563eb] transition"
              >
                <StepForward className="w-3.5 h-3.5" />
              </button>
            </TooltipTrigger>
            <TooltipContent>运行到此步停下</TooltipContent>
          </Tooltip>
          <Tooltip>
            <TooltipTrigger asChild>
              <button
                type="button"
                onClick={() => callbacks.onRunFromStep(step.id)}
                className="p-1 rounded-md text-[#64748b] hover:bg-[#eff6ff] hover:text-[#2563eb] transition"
              >
                <FastForward className="w-3.5 h-3.5" />
              </button>
            </TooltipTrigger>
            <TooltipContent>从此步往后运行</TooltipContent>
          </Tooltip>
          <Tooltip>
            <TooltipTrigger asChild>
              <button
                type="button"
                onClick={() => callbacks.onReplayThenRecord(step.id)}
                className="p-1 rounded-md text-[#64748b] hover:bg-[#fef2f2] hover:text-[#dc2626] transition"
              >
                <CircleDot className="w-3.5 h-3.5" />
              </button>
            </TooltipTrigger>
            <TooltipContent>跑完此步无缝接录</TooltipContent>
          </Tooltip>
          <span className="w-px h-3.5 bg-[#e6e8ee] mx-0.5" />
        </>
      )}
      <Tooltip>
        <TooltipTrigger asChild>
          <button
            type="button"
            disabled={index === 0}
            onClick={() => callbacks.onMoveStep(step.id, -1)}
            className="p-1 rounded-md text-[#64748b] hover:bg-[#f4f5f7] hover:text-[#18181b] disabled:opacity-30 transition"
          >
            <ArrowUp className="w-3.5 h-3.5" />
          </button>
        </TooltipTrigger>
        <TooltipContent>上移</TooltipContent>
      </Tooltip>
      <Tooltip>
        <TooltipTrigger asChild>
          <button
            type="button"
            disabled={isLast}
            onClick={() => callbacks.onMoveStep(step.id, 1)}
            className="p-1 rounded-md text-[#64748b] hover:bg-[#f4f5f7] hover:text-[#18181b] disabled:opacity-30 transition"
          >
            <ArrowDown className="w-3.5 h-3.5" />
          </button>
        </TooltipTrigger>
        <TooltipContent>下移</TooltipContent>
      </Tooltip>
      <Tooltip>
        <TooltipTrigger asChild>
          <button
            type="button"
            onClick={() => callbacks.onDuplicateStep(step.id)}
            className="p-1 rounded-md text-[#64748b] hover:bg-[#f4f5f7] hover:text-[#18181b] transition"
          >
            <Copy className="w-3.5 h-3.5" />
          </button>
        </TooltipTrigger>
        <TooltipContent>复制 (Ctrl+D)</TooltipContent>
      </Tooltip>
      <Tooltip>
        <TooltipTrigger asChild>
          <button
            type="button"
            onClick={() => callbacks.onToggleEnabled(step.id)}
            className={cn('p-1 rounded-md hover:bg-[#f4f5f7] transition', step.enabled ? 'text-[#16a34a]' : 'text-[#a1a1aa]')}
          >
            <Power className="w-3.5 h-3.5" />
          </button>
        </TooltipTrigger>
        <TooltipContent>{step.enabled ? '禁用此步' : '启用此步'}</TooltipContent>
      </Tooltip>
      <Tooltip>
        <TooltipTrigger asChild>
          <button
            type="button"
            onClick={() => callbacks.onDeleteStep(step.id)}
            className="p-1 rounded-md text-[#64748b] hover:bg-[#fef2f2] hover:text-[#dc2626] transition"
          >
            <Trash2 className="w-3.5 h-3.5" />
          </button>
        </TooltipTrigger>
        <TooltipContent>删除 (Del)</TooltipContent>
      </Tooltip>
    </div>
  )

  const diagnosticBadge = (errorIssue || warnIssue) && (
    <Tooltip>
      <TooltipTrigger asChild>
        <span
          className={cn(
            'inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-[10px] font-medium whitespace-nowrap shrink-0 border',
            errorIssue
              ? 'bg-[#fef2f2] border-[#fecaca] text-[#dc2626]'
              : 'bg-[#fffbeb] border-[#fde68a] text-[#b45309]'
          )}
        >
          {errorIssue ? <XCircle className="w-3 h-3" /> : <AlertTriangle className="w-3 h-3" />}
          {issues.length > 1 ? `${issues.length} 问题` : errorIssue ? '缺配置' : '注意'}
        </span>
      </TooltipTrigger>
      <TooltipContent className="max-w-xs leading-relaxed">
        {(errorIssue || warnIssue)!.message}
        {(errorIssue || warnIssue)!.suggestion ? ` — ${(errorIssue || warnIssue)!.suggestion}` : ''}
      </TooltipContent>
    </Tooltip>
  )

  const timingBadge =
    step.delay_before_ms > 0 || (st?.duration_ms !== undefined && stName === 'ok') || stName === 'running' ? (
      <span className="shrink-0 inline-flex items-center gap-1 font-mono text-[10px] tabular-nums">
        {step.delay_before_ms > 0 && (
          <span className="px-1.5 py-0.5 rounded bg-[#fffbeb] text-[#b45309] border border-[#fde68a]/80">
            +{step.delay_before_ms}ms
          </span>
        )}
        {stName === 'running' && (
          <span className="px-1.5 py-0.5 rounded bg-[#eff6ff] text-[#1d4ed8] border border-[#bfdbfe] font-sans font-medium">
            执行中
          </span>
        )}
        {st?.duration_ms !== undefined && stName === 'ok' && (
          <span className="px-1.5 py-0.5 rounded bg-[#f0fdf7] text-[#047857] border border-[#bbf7d0]">
            {st.duration_ms}ms
          </span>
        )}
      </span>
    ) : null

  const categoryPill = (
    <span
      className={cn(
        'shrink-0 whitespace-nowrap inline-flex items-center px-1.5 py-[1.5px] rounded-md border text-[10px] font-medium tracking-wide',
        accent.tagBg,
        accent.tagText,
        accent.tagBorder
      )}
    >
      {vis.tagLabel}
    </span>
  )

  const mediaThumb = step.thumbnail ? (
    <Popover>
      <PopoverTrigger asChild>
        <button
          type="button"
          onClick={(e) => e.stopPropagation()}
          className="relative w-12 h-8 rounded-md overflow-hidden border border-[#e2e5ed] bg-[#f8fafc] shrink-0 hover:border-[#2563eb] transition"
          title="点击放大查看录制锚点"
        >
          <img src={`/media/thumbnails/${step.thumbnail}`} alt="anchor" className="w-full h-full object-cover" />
        </button>
      </PopoverTrigger>
      <PopoverContent side="top" className="w-64 p-2 space-y-1.5">
        <img src={`/media/thumbnails/${step.thumbnail}`} alt="anchor preview" className="w-full rounded-lg border border-[#e4e4e7]" />
        <div className="text-[11px] text-[#52525b] px-1">录制抓拍点击锚点（红圈为目标位置）</div>
      </PopoverContent>
    </Popover>
  ) : summary.templatePreview ? (
    <Popover>
      <PopoverTrigger asChild>
        <button
          type="button"
          onClick={(e) => e.stopPropagation()}
          className="relative w-11 h-8 rounded-md overflow-hidden border border-[#fde68a] bg-[#fffbeb] p-0.5 shrink-0 hover:border-[#d97706] transition flex items-center justify-center"
          title="点击放大查看找图模板"
        >
          <img src={`/media/templates/${summary.templatePreview}`} alt="template" className="max-w-full max-h-full object-contain rounded-[3px]" />
        </button>
      </PopoverTrigger>
      <PopoverContent side="top" className="w-56 p-2 space-y-1.5">
        <div className="bg-[#f8fafc] rounded-lg border border-[#e4e4e7] p-2 flex items-center justify-center">
          <img src={`/media/templates/${summary.templatePreview}`} alt="template preview" className="max-h-36 object-contain rounded" />
        </div>
        <div className="text-[11px] font-mono text-[#52525b] truncate px-1">{summary.templatePreview}</div>
      </PopoverContent>
    </Popover>
  ) : null

  const renderEditableTitle = () =>
    editingName && !isReadOnlySubWf ? (
      <input
        autoFocus
        value={nameDraft}
        onClick={(e) => e.stopPropagation()}
        onChange={(e) => setNameDraft(e.target.value)}
        onBlur={commitInlineName}
        onKeyDown={(e) => {
          e.stopPropagation()
          if (e.key === 'Enter') commitInlineName()
          if (e.key === 'Escape') {
            setNameDraft(step.name)
            setEditingName(false)
          }
        }}
        className="flex-1 min-w-[120px] max-w-[320px] h-6 px-2 rounded bg-[#f8fafc] border border-[#2563eb] text-[12.5px] font-medium text-[#18181b] focus:outline-none"
      />
    ) : (
      <span
        onDoubleClick={(e) => {
          if (isReadOnlySubWf) return
          e.stopPropagation()
          setNameDraft(step.name)
          setEditingName(true)
        }}
        title={isReadOnlySubWf ? `来自组件「${subWorkflowName}」` : `${step.name}（双击可快速重命名）`}
        className={cn(
          'text-[12.5px] leading-[18px] text-[#18181b] truncate',
          isContainer || isCallWorkflow ? 'font-semibold' : 'font-medium',
          !isReadOnlySubWf && 'cursor-text',
          !step.enabled && 'line-through text-[#94a3b8]'
        )}
      >
        {step.name}
      </span>
    )

  // ---- WAIT CONNECTOR ROW ----
  if (tier === 'connector') {
    const recordedMs = Number(p.ms ?? 1000)
    const idleCapMs = Number(p.idle_cap_ms ?? 1400)
    return (
      <div
        data-step-id={isReadOnlySubWf ? undefined : step.id}
        className="relative flex items-stretch"
        draggable={!isReadOnlySubWf}
        onDragStart={(e) => {
          if (isReadOnlySubWf) return
          e.stopPropagation()
          e.dataTransfer.effectAllowed = 'move'
          e.dataTransfer.setData('text/plain', step.id)
          setDraggedStepId(step.id)
        }}
        onDragEnd={() => {
          setDraggedStepId(null)
          setDropTarget(null)
        }}
        onDragOver={handleRowDragOver}
        onDrop={handleRowDrop}
        onMouseOver={(e) => {
          e.stopPropagation()
          setHoveredSelfId(rowKey)
          if (!isReadOnlySubWf) callbacks.onHoverStep?.(step.id)
        }}
        onMouseLeave={() => {
          if (hoveredSelfId === rowKey) setHoveredSelfId(null)
          if (!isReadOnlySubWf) callbacks.onHoverStep?.(null)
        }}
      >
        {unifiedGutter}
        <StepRailCell
          railWidth={railWidth}
          track={track}
          railColor={railColor}
          activeRails={activeRails}
          isDashed={isDashed}
          dotColor={p.smart_wait ? '#d97706' : '#94a3b8'}
          isConnector
          isFirstRoot={isFirstRoot}
          isLastRoot={isLastRoot}
        />
        <div className="flex-1 min-w-0 py-1 flex items-center gap-1.5">
          <div
            onClick={selectThis}
            className={cn(
              'inline-flex items-center gap-1.5 h-6 pl-1.5 pr-2.5 rounded-full border text-[11px] leading-none cursor-pointer transition select-none',
              stName === 'running'
                ? 'border-[#2563eb] bg-[#eff6ff] text-[#1d4ed8]'
                : isSelected
                ? 'border-[#2563eb] bg-[#eff6ff] text-[#1d4ed8] ring-2 ring-[#2563eb]/12'
                : isCodeHovered
                ? 'border-[#6366f1] bg-[#eef2ff] text-[#4338ca]'
                : p.smart_wait
                ? 'border-[#fde68a] bg-white text-[#52525b] hover:border-[#f59e0b]'
                : 'border-[#e2e5ed] border-dashed bg-white/90 text-[#64748b] hover:border-[#94a3b8]',
              !step.enabled && 'opacity-45 line-through'
            )}
          >
            {!isReadOnlySubWf ? (
              <Tooltip>
                <TooltipTrigger asChild>
                  <button
                    type="button"
                    onClick={(e) => {
                      e.stopPropagation()
                      callbacks.onToggleSmartWait(step.id)
                    }}
                    className={cn(
                      'w-4 h-4 rounded-full flex items-center justify-center transition',
                      p.smart_wait ? 'bg-[#fef3c7] text-[#d97706] hover:bg-[#fde68a]' : 'bg-[#f1f5f9] text-[#64748b] hover:bg-[#e2e8f0]'
                    )}
                  >
                    {stName === 'running' ? (
                      <Loader2 className="w-2.5 h-2.5 animate-spin text-[#2563eb]" />
                    ) : p.smart_wait ? (
                      <Zap className="w-2.5 h-2.5" />
                    ) : (
                      <Clock className="w-2.5 h-2.5" />
                    )}
                  </button>
                </TooltipTrigger>
                <TooltipContent>{p.smart_wait ? '智能等待（点击切固定等待）' : '固定等待（点击升级智能等待）'}</TooltipContent>
              </Tooltip>
            ) : (
              <Clock className="w-3 h-3 text-[#94a3b8]" />
            )}
            {p.smart_wait ? (
              <>
                <span className="font-medium text-[#b45309] text-[10.5px]">智能</span>
                <span className="font-mono tabular-nums font-medium text-[#27272a]">≤{formatDurationCompact(idleCapMs)}</span>
                <span className="font-mono tabular-nums text-[10px] text-[#94a3b8]">原 {formatDurationCompact(recordedMs)}</span>
              </>
            ) : (
              <span className="font-mono tabular-nums font-medium">{formatDurationCompact(recordedMs)}</span>
            )}
          </div>

          {!isReadOnlySubWf && (
            <div className={cn('inline-flex items-center gap-0.5 transition-opacity', isHoveredSelf || isSelected ? 'opacity-100' : 'opacity-0')}>
              {callbacks.onOpenCodeForStep && (
                <button
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation()
                    callbacks.onOpenCodeForStep?.(step.id)
                  }}
                  className="p-1 rounded hover:bg-white text-[#94a3b8] hover:text-[#2563eb]"
                  title="定位代码"
                >
                  <Code2 className="w-3 h-3" />
                </button>
              )}
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation()
                  callbacks.onToggleEnabled(step.id)
                }}
                className={cn('p-1 rounded hover:bg-white', step.enabled ? 'text-[#16a34a]' : 'text-[#a1a1aa]')}
                title={step.enabled ? '禁用' : '启用'}
              >
                <Power className="w-3 h-3" />
              </button>
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation()
                  callbacks.onDeleteStep(step.id)
                }}
                className="p-1 rounded hover:bg-[#fef2f2] text-[#94a3b8] hover:text-[#dc2626]"
                title="删除"
              >
                <Trash2 className="w-3 h-3" />
              </button>
            </div>
          )}
        </div>
      </div>
    )
  }

  // ---- MAIN UNIFIED FLAT CARD (Action / Aux / Container Header / Sub-Workflow Block) ----
  const isFoldedContainer = isContainer && isCollapsed

  return (
    <div
      data-step-id={isReadOnlySubWf ? undefined : step.id}
      className={cn('relative flex items-stretch', isFoldedContainer && 'pb-2')}
      draggable={!editingName && !isReadOnlySubWf}
      onDragStart={(e) => {
        if (editingName || isReadOnlySubWf) {
          e.preventDefault()
          return
        }
        e.stopPropagation()
        e.dataTransfer.effectAllowed = 'move'
        e.dataTransfer.setData('text/plain', step.id)
        setDraggedStepId(step.id)
      }}
      onDragEnd={() => {
        setDraggedStepId(null)
        setDropTarget(null)
      }}
      onDragOver={handleRowDragOver}
      onDrop={handleRowDrop}
      onMouseOver={(e) => {
        e.stopPropagation()
        setHoveredSelfId(rowKey)
        if (!isReadOnlySubWf) callbacks.onHoverStep?.(step.id)
      }}
      onMouseLeave={() => {
        if (hoveredSelfId === rowKey) setHoveredSelfId(null)
        if (!isReadOnlySubWf) callbacks.onHoverStep?.(null)
      }}
    >
      {/* Glowing Drag Insertion Indicator (Before) */}
      {isDropBefore && (
        <div
          className="pointer-events-none absolute -top-[1.5px] right-0 z-30 flex items-center"
          style={{ left: 54 + railWidth }}
        >
          <span className="w-2 h-2 rounded-full bg-[#2563eb] -ml-1" />
          <span className="flex-1 h-[2px] rounded-full bg-[#2563eb]" />
        </div>
      )}

      {unifiedGutter}
      <StepRailCell
        railWidth={railWidth}
        track={track}
        railColor={railColor}
        activeRails={activeRails}
        isDashed={isDashed}
        dotColor={railNodeDotColor}
        isFirstRoot={isFirstRoot}
        isLastRoot={isLastRoot}
        hasChildrenOpen={hasChildrenOpen}
      />

      <div className={cn('flex-1 min-w-0 relative', compact ? 'py-[3px]' : 'py-[5px]')}>
        <div
          onClick={selectThis}
          className={cn(
            'relative w-full rounded-xl border cursor-pointer transition-all duration-150',
            compact ? 'px-3 py-1.5' : 'px-3 py-2',
            isFoldedContainer && 'af-folded-card',
            isReadOnlySubWf
              ? 'bg-[#fafbff] border-dashed border-[#c7d2fe] hover:border-[#818cf8]'
              : stName === 'running'
              ? 'bg-[#f5f9ff] border-[#2563eb]/75 ring-2 ring-[#2563eb]/15'
              : stName === 'error' || stName === 'error_paused'
              ? 'bg-[#fff8f8] border-[#f87171] ring-2 ring-[#fecaca]/60'
              : stName === 'paused'
              ? 'bg-[#fffcf0] border-[#f59e0b] ring-2 ring-[#fde68a]/60'
              : stName === 'waiting_approval'
              ? 'bg-[#fdf7ff] border-[#c084fc]'
              : isSelected
              ? 'bg-white border-[#2563eb]/70 ring-2 ring-[#2563eb]/12 shadow-[0_4px_14px_-6px_rgba(37,99,235,0.2)]'
              : isCodeHovered
              ? 'bg-[#f8faff] border-[#6366f1]/55 ring-1 ring-[#6366f1]/20'
              : isSearchMatch
              ? 'bg-[#fffef5] border-[#f59e0b]/70 ring-1 ring-[#fde68a]'
              : isFoldedContainer
              ? 'border-[#d4dae4]'
              : tier === 'aux'
              ? 'bg-[#fcfcfd] border-[#e6e8ee] hover:bg-white hover:border-[#cbd5e1]'
              : 'bg-white border-[#e4e6ed] shadow-[0_1px_2px_rgba(15,23,42,0.025)] hover:border-[#cbd5e1]',
            !step.enabled && 'opacity-45 grayscale-[35%]',
            isDraggingSelf && 'opacity-35 scale-[0.99]'
          )}
        >
          {/* Crisp 2.5px semantic left bar — clean type differentiation without noisy backgrounds */}
          <span
            className={cn(
              'pointer-events-none absolute left-0 top-2 bottom-2 w-[2.5px] rounded-r-full transition-opacity',
              accent.stripe,
              isSelected || isActiveStep || isContainer || isCallWorkflow
                ? 'opacity-95'
                : 'opacity-50'
            )}
          />

          {floatingDock}

          <div className="flex items-start gap-2 min-w-0">
            <div className="flex items-center gap-1 pt-[1px] shrink-0">
              {!isReadOnlySubWf && (
                <span
                  className={cn(
                    'text-[#cbd5e1] hover:text-[#64748b] cursor-grab active:cursor-grabbing transition-opacity -ml-1',
                    isHoveredSelf ? 'opacity-100' : 'opacity-0'
                  )}
                  title="拖拽排序或拖入任意分支"
                >
                  <GripVertical className="w-3.5 h-3.5" />
                </span>
              )}

              {packMode && depth === 0 && !isReadOnlySubWf && (
                <input
                  type="checkbox"
                  checked={packIds.has(step.id)}
                  onChange={(e) => {
                    e.stopPropagation()
                    callbacks.onTogglePackId(step.id)
                  }}
                  onClick={(e) => e.stopPropagation()}
                  className="w-3.5 h-3.5 shrink-0 cursor-pointer accent-[#2563eb] rounded mr-0.5"
                />
              )}

              {/* Collapse / Expand toggle for Containers (IF / Loop / LoopList) */}
              {isContainer && (
                <button
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation()
                    callbacks.onToggleCollapse(step.id)
                  }}
                  className={cn(
                    'w-5 h-5 rounded-md flex items-center justify-center transition',
                    isCollapsed
                      ? 'bg-[#eff6ff] text-[#2563eb] hover:bg-[#dbeafe]'
                      : 'text-[#64748b] hover:bg-[#f1f5f9] hover:text-[#18181b]'
                  )}
                  title={isCollapsed ? '展开嵌套分支' : '折叠嵌套分支'}
                >
                  {isCollapsed ? <ChevronRight className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
                </button>
              )}

              {/* Restrained flat semantic icon square */}
              <div
                className={cn(
                  'rounded-lg border flex items-center justify-center shrink-0',
                  compact ? 'w-6 h-6' : 'w-7 h-7',
                  accent.iconBg,
                  accent.iconText,
                  accent.iconBorder
                )}
              >
                {renderStateIcon('w-3.5 h-3.5')}
              </div>
            </div>

            <div className="flex-1 min-w-0">
              {/* Row 1: Title + Status/Diagnostic/Sub-workflow controls + Tag */}
              <div className="flex items-center gap-1.5 min-w-0">
                {renderEditableTitle()}
                {diagnosticBadge}
                {timingBadge}

                <div className="ml-auto flex items-center gap-1.5 shrink-0">
                  {/* Inline Sub-Workflow Component Controls: Preview & Jump-to-Edit */}
                  {isCallWorkflow && targetSubWf && (
                    <>
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation()
                          callbacks.onToggleExpandSubWorkflow?.(step.id)
                        }}
                        className={cn(
                          'inline-flex items-center gap-1 px-1.5 py-[1.5px] rounded-md border text-[10.5px] font-medium transition',
                          isSubWfExpanded
                            ? 'bg-[#eef2ff] border-[#c7d2fe] text-[#4338ca]'
                            : 'bg-white border-[#e4e6ed] text-[#64748b] hover:border-[#c7d2fe] hover:text-[#4338ca]'
                        )}
                        title={isSubWfExpanded ? '收起组件内部步骤预览' : '原地展开预览组件内部步骤'}
                      >
                        {isSubWfExpanded ? <EyeOff className="w-3 h-3" /> : <Eye className="w-3 h-3" />}
                        <span>{isSubWfExpanded ? '收起' : '预览'}</span>
                      </button>
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation()
                          callbacks.onOpenSubWorkflow?.(targetSubWf.id)
                        }}
                        className="inline-flex items-center gap-0.5 px-1.5 py-[1.5px] rounded-md bg-[#eef2ff] hover:bg-[#e0e7ff] border border-[#c7d2fe] text-[10.5px] font-medium text-[#4338ca] transition"
                        title={`进入编辑组件流程「${targetSubWf.name}」`}
                      >
                        <span>进入</span>
                        <ArrowUpRight className="w-3 h-3" />
                      </button>
                    </>
                  )}

                  {!compact && step.comment && (
                    <Tooltip>
                      <TooltipTrigger asChild>
                        <span className="text-[#a1a1aa] hover:text-[#52525b]">
                          <MessageSquare className="w-3 h-3" />
                        </span>
                      </TooltipTrigger>
                      <TooltipContent className="max-w-xs">{step.comment}</TooltipContent>
                    </Tooltip>
                  )}

                  {categoryPill}
                </div>
              </div>

              {/* Row 2: Rich Structured Parameter Chips */}
              <StepChipsRow chips={summary.chips} />

              {/* Distinct Folded Summary Strip when a Container is Collapsed */}
              {isFoldedContainer && foldedInfo && (
                <div
                  onClick={(e) => {
                    e.stopPropagation()
                    callbacks.onToggleCollapse(step.id)
                  }}
                  className="mt-2 pt-1.5 border-t border-dashed border-[#e2e6ef] flex items-center justify-between gap-2 text-[11px]"
                >
                  <div className="flex items-center gap-2 min-w-0">
                    <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-[#f1f5f9] text-[#475569] font-mono text-[10px] font-medium shrink-0">
                      已折叠 ·{' '}
                      {step.type === 'condition_if'
                        ? `THEN ${foldedInfo.thenCount}${foldedInfo.elseCount ? ` / ELSE ${foldedInfo.elseCount}` : ''}`
                        : `${foldedInfo.total} 步`}
                      {foldedInfo.nestedContainers > 0 ? ` · 含 ${foldedInfo.nestedContainers} 嵌套` : ''}
                    </span>
                    {foldedInfo.dotColors.length > 0 && (
                      <span className="inline-flex items-center gap-1" title="内部包含的步骤类型">
                        {foldedInfo.dotColors.map((hex, di) => (
                          <span key={di} className="w-1.5 h-1.5 rounded-full" style={{ backgroundColor: hex }} />
                        ))}
                      </span>
                    )}
                  </div>
                  <span className="inline-flex items-center gap-0.5 text-[10.5px] font-medium text-[#2563eb] hover:underline shrink-0">
                    展开 <ChevronDown className="w-3 h-3" />
                  </span>
                </div>
              )}

              {/* Syntax-Tinted Mini Code Preview for Python Script / Eval JS */}
              {summary.codePreview && summary.codePreview.lines.length > 0 && !compact && (
                <div className="mt-1.5 rounded-lg bg-[#f8f9fb] border border-[#e6e8ef] px-2.5 py-1 font-mono text-[10.5px] leading-[16px] text-[#334155] overflow-hidden">
                  {summary.codePreview.lines.map((ln, i) => (
                    <div key={i} className="truncate">
                      <span className="text-[#94a3b8] select-none mr-2">{i + 1}</span>
                      <span>{ln}</span>
                    </div>
                  ))}
                </div>
              )}

              {!compact && step.comment && !isFoldedContainer && (
                <div className="mt-1 text-[10.5px] text-[#94a3b8] truncate">{step.comment}</div>
              )}

              {st?.error && (
                <div className="mt-1.5 px-2 py-1 rounded-md bg-[#fef2f2] border border-[#fecaca] font-mono text-[10.5px] text-[#dc2626] truncate">
                  {st.error}
                </div>
              )}
            </div>

            {mediaThumb && <div className="pt-0.5 shrink-0">{mediaThumb}</div>}
          </div>
        </div>

        {/* Clean Between-Step Micro Insert Button (Top Seam) */}
        {!isReadOnlySubWf && !draggedStepId && (
          <div
            className={cn(
              'pointer-events-none absolute -top-2 inset-x-0 z-10 flex items-center justify-center transition-opacity duration-150',
              isHoveredSelf ? 'opacity-100' : 'opacity-0'
            )}
          >
            <ActionPickerPopover
              title={parentId ? `在此分支第 ${index + 1} 步前插入` : `在第 ${index + 1} 步前插入新步骤`}
              align="center"
              onSelect={(t) => callbacks.onInsertAt(parentId, branch, t, index)}
              trigger={
                <button
                  type="button"
                  aria-label="在此步之前插入"
                  className="pointer-events-auto inline-flex items-center gap-0.5 h-4 px-2 rounded-full bg-white border border-[#dce1eb] shadow-[0_1px_4px_rgba(15,23,42,0.08)] text-[10px] font-medium text-[#64748b] hover:bg-[#2563eb] hover:border-[#2563eb] hover:text-white transition"
                >
                  <Plus className="w-2.5 h-2.5" />
                  <span>插入</span>
                </button>
              }
            />
          </div>
        )}
      </div>

      {/* Glowing Drag Insertion Indicator (After last item) */}
      {isDropAfter && (
        <div
          className="pointer-events-none absolute -bottom-[1.5px] right-0 z-30 flex items-center"
          style={{ left: 54 + railWidth }}
        >
          <span className="w-2 h-2 rounded-full bg-[#2563eb] -ml-1" />
          <span className="flex-1 h-[2px] rounded-full bg-[#2563eb]" />
        </div>
      )}
    </div>
  )
}
