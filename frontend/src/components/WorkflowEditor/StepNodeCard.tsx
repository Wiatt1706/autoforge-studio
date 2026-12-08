import React, { useMemo, useState } from 'react'
import {
  ArrowDown,
  ArrowRight,
  ArrowUp,
  ChevronDown,
  ChevronRight,
  CircleDot,
  Clock,
  Code2,
  Copy,
  CornerDownRight,
  Crosshair,
  FastForward,
  GitBranch,
  GripVertical,
  Loader2,
  Plus,
  Power,
  Repeat,
  RotateCw,
  Smartphone,
  StepForward,
  Trash2,
  XCircle,
  CheckCircle2,
  AlertTriangle,
  Zap,
  MessageSquare,
} from 'lucide-react'
import { ACTION_MAP, getStepPresentation } from '../../constants/actions'
import type { DiagnosticIssue, StepExecState, Workflow, WorkflowStep } from '../../types'
import { getStepVisualMeta } from '../ui/BrandIcons'
import { Tooltip, TooltipContent, TooltipTrigger } from '../ui/tooltip'
import { Popover, PopoverContent, PopoverTrigger } from '../ui/popover'
import { ActionPickerPopover } from './ActionPickerPopover'
import {
  buildStepVisualSummary,
  formatDurationCompact,
  type StepChip,
} from './stepRegistry'
import { countAllSteps, stepMatchesQuery, type BranchKey } from './stepTree'
import { cn } from '../../lib/utils'

export interface DropTargetState {
  parentId: string | null
  branch: BranchKey | null
  index: number
  /** When dropping onto an empty or lane container */
  laneKey?: string
}

export interface StepFlowCallbacks {
  onSelectStep: (stepId: string) => void
  onHoverStep?: (stepId: string | null) => void
  onOpenCodeForStep?: (stepId: string) => void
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

interface StepNodeCardProps {
  step: WorkflowStep
  index: number
  siblingCount: number
  depth: number
  displayNo?: number
  parentId: string | null
  branch: BranchKey | null
  selectedStepId: string | null
  hoveredSelfId: string | null
  hoveredCodeStepId?: string | null
  activeRunningStepId?: string | null
  stepStates: Record<string, StepExecState>
  diagnosticsByStep: Record<string, DiagnosticIssue[]>
  allWorkflows: Workflow[]
  collapsedIds: Set<string>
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

/** Renders inline text with crisp sapphire {{variable}} pills */
function HighlightedVars({ text }: { text: string }) {
  if (!text) return null
  const parts = text.split(/(\{\{[^}]+\}\})/g)
  return (
    <>
      {parts.map((part, i) =>
        part.startsWith('{{') && part.endsWith('}}') ? (
          <span
            key={i}
            className="inline-flex items-center px-1.5 py-[1px] mx-0.5 rounded-[5px] bg-[#eff6ff] border border-[#dbeafe] text-[#1d4ed8] font-mono text-[10.5px] font-medium leading-[15px]"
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
  neutral: 'bg-[#f4f5f7] text-[#52525b] border-[#e6e8ee]',
  blue: 'bg-[#eff6ff] text-[#1d4ed8] border-[#dbeafe]',
  emerald: 'bg-[#ecfdf5] text-[#047857] border-[#d1fae5]',
  amber: 'bg-[#fffbeb] text-[#b45309] border-[#fde68a]',
  violet: 'bg-[#f5f3ff] text-[#6d28d9] border-[#ede9fe]',
  rose: 'bg-[#fff1f2] text-[#be123c] border-[#fecdd3]',
  fuchsia: 'bg-[#fdf4ff] text-[#a21caf] border-[#f5d0fe]',
}

const HTTP_METHOD_STYLES: Record<string, string> = {
  GET: 'bg-[#ecfdf5] text-[#047857] border-[#a7f3d0]',
  POST: 'bg-[#eff6ff] text-[#1d4ed8] border-[#bfdbfe]',
  PUT: 'bg-[#fffbeb] text-[#b45309] border-[#fde68a]',
  PATCH: 'bg-[#f5f3ff] text-[#6d28d9] border-[#ddd6fe]',
  DELETE: 'bg-[#fff1f2] text-[#be123c] border-[#fecdd3]',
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
                className="inline-flex items-center gap-1 px-1.5 py-[2px] rounded-md bg-[#f4f6fa] border border-[#e3e7f0] font-mono text-[10.5px] text-[#334155] tabular-nums max-w-full truncate"
              >
                <Crosshair className="w-2.5 h-2.5 text-[#3b82f6] shrink-0" />
                <span className="truncate">{chip.label}</span>
              </span>
            )

          case 'selector':
            return (
              <span
                key={idx}
                className="inline-flex items-center gap-1 px-1.5 py-[2px] rounded-md bg-[#f4f5f8] border border-[#e4e6ed] font-mono text-[10.5px] text-[#3f3f46] max-w-[280px] truncate"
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
                    <kbd className="inline-flex items-center justify-center min-w-[22px] h-[20px] px-1.5 rounded-[6px] bg-gradient-to-b from-white to-[#f1f3f6] border border-[#d6d9e0] shadow-[0_1.5px_0_#d6d9e0] font-mono text-[10.5px] font-semibold text-[#27272a] leading-none">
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
                className="inline-flex items-center gap-1 px-2 py-[2px] rounded-md bg-[#f8f9fc] border border-[#e8eaf0] text-[11px] text-[#3f3f46] max-w-[320px] truncate"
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
                className="inline-flex items-center gap-1 px-1.5 py-[2px] rounded-md bg-[#ecfdf5] border border-[#bbf7d0] font-mono text-[10.5px] font-medium text-[#047857] shrink-0"
              >
                <ArrowRight className="w-2.5 h-2.5 text-[#10b981]" />
                {`{{${chip.name}}}`}
              </span>
            )

          case 'var_assign':
            return (
              <span
                key={idx}
                className="inline-flex items-center gap-1.5 px-2 py-[2px] rounded-md bg-[#f4f7f5] border border-[#d8ebe0] font-mono text-[10.5px] text-[#1e293b] max-w-[360px] truncate"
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
              <span key={idx} className="inline-flex items-center gap-1.5 max-w-[320px] min-w-0">
                <span
                  className={cn(
                    'px-1.5 py-[1.5px] rounded-[5px] border font-mono text-[10px] font-bold tracking-wide shrink-0',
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
                className="inline-flex items-center gap-1 px-2 py-[2.5px] rounded-lg bg-white/90 border border-[#fde68a] text-[11px] text-[#451a03] max-w-full overflow-hidden shadow-[0_1px_2px_rgba(217,119,6,0.06)]"
              >
                {chip.negate && (
                  <span className="px-1 py-0 rounded bg-[#fef2f2] text-[#dc2626] font-mono text-[10px] font-bold shrink-0">
                    NOT
                  </span>
                )}
                <span className="font-mono text-[10.5px] truncate max-w-[180px]">
                  <HighlightedVars text={chip.left} />
                </span>
                {chip.op && (
                  <span className="px-1.5 py-0 rounded bg-[#fef3c7] text-[#b45309] font-semibold text-[10px] shrink-0">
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
                className="inline-flex items-center gap-1.5 px-1.5 py-[2px] rounded-md bg-[#fffbeb] border border-[#fde68a] text-[10.5px] text-[#92400e]"
              >
                <span className="font-mono truncate max-w-[140px]">{chip.filename}</span>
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
                className="inline-flex items-center gap-1 px-1.5 py-[2px] rounded-md bg-[#f4f5f8] border border-[#e4e6ed] text-[11px] text-[#27272a] max-w-[240px] truncate"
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
                  'inline-flex items-center px-1.5 py-[1.5px] rounded-md border text-[10px] font-medium leading-[15px] shrink-0',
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

export const StepNodeCard: React.FC<StepNodeCardProps> = ({
  step,
  index,
  siblingCount,
  depth,
  displayNo,
  parentId,
  branch,
  selectedStepId,
  hoveredSelfId,
  hoveredCodeStepId,
  activeRunningStepId,
  stepStates,
  diagnosticsByStep,
  allWorkflows,
  collapsedIds,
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

  const def = ACTION_MAP[step.type]
  const vis = getStepVisualMeta(step.type)
  const Icon = vis.icon
  const summary = useMemo(() => buildStepVisualSummary(step, allWorkflows), [step, allWorkflows])
  const tier = summary.tier
  const accent = summary.accent
  const p = step.params || {}

  const isSelected = selectedStepId === step.id
  const isHoveredSelf = hoveredSelfId === step.id
  const isCodeHovered = hoveredCodeStepId === step.id && !isSelected
  const isDraggingSelf = draggedStepId === step.id
  const st = stepStates[step.id]
  const stName = st?.status
  const isActiveStep = activeRunningStepId === step.id || stName === 'running'
  const issues = diagnosticsByStep[step.id] || []
  const errorIssue = issues.find((i) => i.severity === 'error')
  const warnIssue = issues.find((i) => i.severity === 'warning')
  const isSearchMatch = searchQuery.trim().length > 0 && stepMatchesQuery(step, searchQuery)
  const isCollapsed = collapsedIds.has(step.id)
  const isLast = index === siblingCount - 1

  const isDropBefore =
    dropTarget &&
    !dropTarget.laneKey &&
    dropTarget.parentId === parentId &&
    dropTarget.branch === branch &&
    dropTarget.index === index

  const isDropAfter =
    dropTarget &&
    !dropTarget.laneKey &&
    dropTarget.parentId === parentId &&
    dropTarget.branch === branch &&
    dropTarget.index === index + 1 &&
    isLast

  const selectThis = (e: React.MouseEvent) => {
    e.stopPropagation()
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

  const handleRowDragOver = (e: React.DragEvent) => {
    if (!draggedStepId || draggedStepId === step.id) return
    e.preventDefault()
    e.stopPropagation()
    const rect = (e.currentTarget as HTMLElement).getBoundingClientRect()
    const midY = rect.top + rect.height / 2
    const targetIdx = e.clientY < midY ? index : index + 1
    setDropTarget({ parentId, branch, index: targetIdx })
  }

  const handleRowDrop = (e: React.DragEvent) => {
    e.preventDefault()
    e.stopPropagation()
    const srcId = draggedStepId
    const target = dropTarget
    setDraggedStepId(null)
    setDropTarget(null)
    if (!srcId || !target || srcId === step.id) return
    callbacks.onDropStep(srcId, target.parentId, target.branch, target.index)
  }

  // ---- Compact Wait Connector when `hideWaits` is active ----
  if (tier === 'connector' && hideWaits) {
    const recorded = Number(p.ms ?? 1000)
    const idleCap = Number(p.idle_cap_ms ?? 1400)
    return (
      <div
        data-step-id={step.id}
        className="group relative flex items-center h-4"
        onMouseEnter={() => callbacks.onHoverStep?.(step.id)}
        onMouseLeave={() => callbacks.onHoverStep?.(null)}
      >
        {depth === 0 && (
          <div className="relative w-[50px] shrink-0 h-full">
            <span className="pointer-events-none absolute left-[13px] -top-1 -bottom-1 w-[1.5px] bg-[#e2e6ef]" />
          </div>
        )}
        <div className="relative flex items-center pl-4">
          <Tooltip>
            <TooltipTrigger asChild>
              <button
                type="button"
                onClick={selectThis}
                className={cn(
                  'inline-flex items-center gap-1 h-4 px-1.5 rounded-full text-[9.5px] font-mono transition-all',
                  isSelected
                    ? 'bg-[#eff6ff] text-[#1d4ed8] ring-1 ring-[#93c5fd]'
                    : 'text-[#a1a1aa] hover:bg-white hover:text-[#52525b] hover:shadow-xs'
                )}
              >
                {p.smart_wait ? <Zap className="w-2.5 h-2.5 text-[#d97706]" /> : <Clock className="w-2.5 h-2.5" />}
                <span>{p.smart_wait ? `≤${formatDurationCompact(idleCap)}` : formatDurationCompact(recorded)}</span>
              </button>
            </TooltipTrigger>
            <TooltipContent>
              {step.name} · {summary.plainText}（点击编辑，或在顶栏展开全部等待）
            </TooltipContent>
          </Tooltip>
        </div>
      </div>
    )
  }

  // ---- Floating Glass Action Dock (strictly per-card hover via `isHoveredSelf`, zero parent/child collision!) ----
  const floatingDock = (
    <div
      onClick={(e) => e.stopPropagation()}
      onMouseEnter={(e) => {
        e.stopPropagation()
        setHoveredSelfId(step.id)
      }}
      className={cn(
        'absolute -top-3.5 right-2.5 z-30 inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded-xl bg-white/95 backdrop-blur-md border border-[#dde2ec] shadow-[0_6px_18px_-4px_rgba(15,23,42,0.16)] transition-all duration-150',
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
              className="p-1 rounded-lg text-[#64748b] hover:bg-[#eff6ff] hover:text-[#2563eb] transition"
            >
              <Code2 className="w-3.5 h-3.5" />
            </button>
          </TooltipTrigger>
          <TooltipContent>在代码中定位此步</TooltipContent>
        </Tooltip>
      )}
      {depth === 0 && (
        <>
          <Tooltip>
            <TooltipTrigger asChild>
              <button
                type="button"
                onClick={() => callbacks.onRunToStep(step.id)}
                className="p-1 rounded-lg text-[#64748b] hover:bg-[#eff6ff] hover:text-[#2563eb] transition"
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
                className="p-1 rounded-lg text-[#64748b] hover:bg-[#eff6ff] hover:text-[#2563eb] transition"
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
                className="p-1 rounded-lg text-[#64748b] hover:bg-[#fef2f2] hover:text-[#dc2626] transition"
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
            className="p-1 rounded-lg text-[#64748b] hover:bg-[#f4f5f7] hover:text-[#18181b] disabled:opacity-30 transition"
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
            className="p-1 rounded-lg text-[#64748b] hover:bg-[#f4f5f7] hover:text-[#18181b] disabled:opacity-30 transition"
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
            className="p-1 rounded-lg text-[#64748b] hover:bg-[#f4f5f7] hover:text-[#18181b] transition"
          >
            <Copy className="w-3.5 h-3.5" />
          </button>
        </TooltipTrigger>
        <TooltipContent>复制步骤 (Ctrl+D)</TooltipContent>
      </Tooltip>
      <Tooltip>
        <TooltipTrigger asChild>
          <button
            type="button"
            onClick={() => callbacks.onToggleEnabled(step.id)}
            className={cn(
              'p-1 rounded-lg hover:bg-[#f4f5f7] transition',
              step.enabled ? 'text-[#16a34a]' : 'text-[#a1a1aa]'
            )}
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
            className="p-1 rounded-lg text-[#64748b] hover:bg-[#fef2f2] hover:text-[#dc2626] transition"
          >
            <Trash2 className="w-3.5 h-3.5" />
          </button>
        </TooltipTrigger>
        <TooltipContent>删除步骤 (Del)</TooltipContent>
      </Tooltip>
    </div>
  )

  // ---- Shared badges ----
  const diagnosticBadge = (errorIssue || warnIssue) && (
    <Tooltip>
      <TooltipTrigger asChild>
        <span
          className={cn(
            'inline-flex items-center gap-1 px-1.5 py-0.5 rounded-md text-[10px] font-medium shrink-0 border',
            errorIssue
              ? 'bg-[#fef2f2] border-[#fecaca] text-[#dc2626]'
              : 'bg-[#fffbeb] border-[#fde68a] text-[#b45309]'
          )}
        >
          {errorIssue ? <XCircle className="w-3 h-3" /> : <AlertTriangle className="w-3 h-3" />}
          {issues.length > 1 ? `${issues.length} 问题` : errorIssue ? '配置缺漏' : '建议检查'}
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
          <span className="px-1.5 py-0.5 rounded-md bg-[#fffbeb] text-[#b45309] border border-[#fde68a]/80">
            +{step.delay_before_ms}ms
          </span>
        )}
        {stName === 'running' && (
          <span className="px-1.5 py-0.5 rounded-md bg-[#eff6ff] text-[#1d4ed8] border border-[#bfdbfe] font-sans font-medium">
            执行中
          </span>
        )}
        {st?.duration_ms !== undefined && stName === 'ok' && (
          <span className="px-1.5 py-0.5 rounded-md bg-[#ecfdf5] text-[#047857] border border-[#bbf7d0]">
            {st.duration_ms}ms
          </span>
        )}
      </span>
    ) : null

  const categoryPill = (
    <span
      className={cn(
        'shrink-0 whitespace-nowrap inline-flex items-center px-2 py-[2px] rounded-full border text-[10px] font-medium tracking-wide',
        accent.tagBg,
        accent.tagText,
        accent.tagBorder
      )}
    >
      {vis.tagLabel}
    </span>
  )

  const inlineBreakpoint = depth > 0 && (
    <Tooltip>
      <TooltipTrigger asChild>
        <button
          type="button"
          onClick={(e) => {
            e.stopPropagation()
            callbacks.onToggleBreakpoint(step.id)
          }}
          className="w-4 h-4 flex items-center justify-center shrink-0"
        >
          <span
            className={cn(
              'w-2 h-2 rounded-full transition-all',
              step.breakpoint
                ? 'bg-[#dc2626] ring-2 ring-[#fecaca]'
                : 'bg-[#d4d4d8] group-hover/card:bg-[#dc2626]/40'
            )}
          />
        </button>
      </TooltipTrigger>
      <TooltipContent>{step.breakpoint ? '点击取消断点' : '点击设置断点'}</TooltipContent>
    </Tooltip>
  )

  const packCheckbox = packMode && depth === 0 && (
    <input
      type="checkbox"
      checked={packIds.has(step.id)}
      onChange={(e) => {
        e.stopPropagation()
        callbacks.onTogglePackId(step.id)
      }}
      onClick={(e) => e.stopPropagation()}
      className="w-4 h-4 shrink-0 cursor-pointer accent-[#2563eb] rounded"
    />
  )

  const dragGrip = (
    <span
      className={cn(
        'text-[#cbd5e1] hover:text-[#64748b] cursor-grab active:cursor-grabbing transition-opacity shrink-0 -ml-1',
        isHoveredSelf ? 'opacity-100' : 'opacity-0'
      )}
      title="拖拽排序或拖入循环/条件分支"
    >
      <GripVertical className="w-3.5 h-3.5" />
    </span>
  )

  const cardSurfaceClass = (base: string, idle: string) =>
    cn(
      base,
      stName === 'running'
        ? 'bg-[#f5f9ff] border-[#2563eb]/70 ring-[3px] ring-[#2563eb]/15 shadow-[0_8px_28px_-8px_rgba(37,99,235,0.28)]'
        : stName === 'error' || stName === 'error_paused'
        ? 'bg-[#fff8f8] border-[#f87171] ring-2 ring-[#fecaca]/60'
        : stName === 'paused'
        ? 'bg-[#fffcf0] border-[#f59e0b] ring-2 ring-[#fde68a]/70'
        : stName === 'waiting_approval'
        ? 'bg-[#fdf7ff] border-[#c084fc] ring-2 ring-[#f3e8ff]'
        : isSelected
        ? 'bg-white border-[#2563eb]/65 ring-[3px] ring-[#2563eb]/12 shadow-[0_10px_26px_-10px_rgba(37,99,235,0.22)]'
        : isCodeHovered
        ? 'bg-[#f8faff] border-[#6366f1]/55 ring-2 ring-[#6366f1]/12 shadow-[0_6px_18px_-8px_rgba(99,102,241,0.22)]'
        : isSearchMatch
        ? 'bg-[#fffef7] border-[#f59e0b]/70 ring-2 ring-[#fef3c7]'
        : idle,
      !step.enabled && 'opacity-50 grayscale-[35%]',
      isDraggingSelf && 'opacity-35 scale-[0.985]'
    )

  const renderEditableTitle = (bold = false) =>
    editingName ? (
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
        className="flex-1 min-w-[120px] max-w-[320px] h-6 px-2 rounded-md bg-[#f8fafc] border border-[#2563eb] text-[13px] font-medium text-[#18181b] focus:outline-none"
      />
    ) : (
      <span
        onDoubleClick={(e) => {
          e.stopPropagation()
          setNameDraft(step.name)
          setEditingName(true)
        }}
        title={`${step.name}（双击可快速重命名）`}
        className={cn(
          'text-[13px] leading-[19px] text-[#18181b] truncate cursor-text',
          bold ? 'font-semibold' : 'font-medium',
          !step.enabled && 'line-through text-[#71717a]'
        )}
      >
        {step.name}
      </span>
    )

  // ---- Click Anchor / Template Image Lightbox Thumbnail ----
  const mediaThumb = step.thumbnail ? (
    <Popover>
      <PopoverTrigger asChild>
        <button
          type="button"
          onClick={(e) => e.stopPropagation()}
          className="relative group/thumb w-14 h-9 rounded-lg overflow-hidden border border-[#e2e5ed] bg-[#f8fafc] shrink-0 shadow-xs hover:border-[#2563eb] transition"
          title="点击放大查看录制点击锚点"
        >
          <img
            src={`/media/thumbnails/${step.thumbnail}`}
            alt="anchor"
            className="w-full h-full object-cover group-hover/thumb:scale-105 transition-transform duration-200"
          />
        </button>
      </PopoverTrigger>
      <PopoverContent side="top" className="w-64 p-2 space-y-1.5">
        <img
          src={`/media/thumbnails/${step.thumbnail}`}
          alt="anchor preview"
          className="w-full rounded-lg border border-[#e4e4e7] object-contain bg-[#f8fafc]"
        />
        <div className="text-[11px] text-[#52525b] px-1">录制时抓拍的点击锚点现场（红圈为目标位置）</div>
      </PopoverContent>
    </Popover>
  ) : summary.templatePreview ? (
    <Popover>
      <PopoverTrigger asChild>
        <button
          type="button"
          onClick={(e) => e.stopPropagation()}
          className="relative w-12 h-9 rounded-lg overflow-hidden border border-[#fde68a] bg-[#fffbeb] p-0.5 shrink-0 hover:border-[#d97706] transition flex items-center justify-center"
          title="点击放大查看找图模板"
        >
          <img
            src={`/media/templates/${summary.templatePreview}`}
            alt="template"
            className="max-w-full max-h-full object-contain rounded-[4px]"
          />
        </button>
      </PopoverTrigger>
      <PopoverContent side="top" className="w-56 p-2 space-y-1.5">
        <div className="bg-[#f8fafc] rounded-lg border border-[#e4e4e7] p-2 flex items-center justify-center">
          <img
            src={`/media/templates/${summary.templatePreview}`}
            alt="template preview"
            className="max-h-36 object-contain rounded"
          />
        </div>
        <div className="text-[11px] font-mono text-[#52525b] truncate px-1">{summary.templatePreview}</div>
      </PopoverContent>
    </Popover>
  ) : null

  // =========================================================================
  // 1. WAIT CONNECTOR NODE (Timeline bridge between real actions)
  // =========================================================================
  const recordedMs = Number(p.ms ?? 1000)
  const idleCapMs = Number(p.idle_cap_ms ?? 1400)
  const connectorNode = (
    <div className="group/card relative flex items-center py-1 pl-2">
      {/* Vertical dashed spine aligned cleanly under the card's icon tile */}
      <span className="pointer-events-none absolute left-[28px] -top-2 -bottom-2 border-l border-dashed border-[#d4d8e2]" />
      <div className="relative z-10 inline-flex items-center gap-1">
        <div
          onClick={selectThis}
          className={cn(
            'inline-flex items-center gap-1.5 h-[26px] pl-1.5 pr-2.5 rounded-full border text-[11px] leading-none cursor-pointer transition-all duration-150 select-none',
            stName === 'running'
              ? 'border-[#2563eb] bg-[#eff6ff] text-[#1d4ed8] shadow-[0_2px_10px_-2px_rgba(37,99,235,0.3)]'
              : stName === 'error' || stName === 'error_paused'
              ? 'border-[#f87171] bg-[#fef2f2] text-[#dc2626]'
              : isSelected
              ? 'border-[#2563eb] bg-[#eff6ff] text-[#1d4ed8] ring-2 ring-[#2563eb]/15'
              : isCodeHovered
              ? 'border-[#6366f1] bg-[#eef2ff] text-[#4338ca]'
              : p.smart_wait
              ? 'border-[#fde68a] bg-white text-[#52525b] hover:border-[#f59e0b] hover:bg-[#fffdf5] shadow-[0_1px_2px_rgba(15,23,42,0.03)]'
              : 'border-[#dfe3ec] border-dashed bg-white/95 text-[#64748b] hover:border-[#94a3b8] hover:text-[#18181b]',
            !step.enabled && 'opacity-45 line-through'
          )}
        >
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
                  p.smart_wait
                    ? 'bg-[#fef3c7] text-[#d97706] hover:bg-[#fde68a]'
                    : 'bg-[#f1f5f9] text-[#64748b] hover:bg-[#e2e8f0]'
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
            <TooltipContent>
              {p.smart_wait ? '当前：智能等待（点击一键切换为固定等待）' : '当前：固定等待（点击一键升级为智能等待）'}
            </TooltipContent>
          </Tooltip>
          {p.smart_wait ? (
            <>
              <span className="font-medium text-[#b45309] text-[10.5px]">智能</span>
              <span className="font-mono tabular-nums font-medium text-[#27272a]">
                ≤{formatDurationCompact(idleCapMs)}
              </span>
              <span className="font-mono tabular-nums text-[10px] text-[#94a3b8]">
                原 {formatDurationCompact(recordedMs)}
              </span>
            </>
          ) : (
            <span className="font-mono tabular-nums font-medium">{formatDurationCompact(recordedMs)}</span>
          )}
        </div>

        {/* Inline quick controls for wait pill */}
        <div
          className={cn(
            'inline-flex items-center gap-0.5 transition-opacity',
            isHoveredSelf || isSelected ? 'opacity-100' : 'opacity-0'
          )}
        >
          {callbacks.onOpenCodeForStep && (
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation()
                callbacks.onOpenCodeForStep?.(step.id)
              }}
              className="p-1 rounded-md hover:bg-white text-[#94a3b8] hover:text-[#2563eb]"
              title="在代码中定位"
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
            className={cn('p-1 rounded-md hover:bg-white', step.enabled ? 'text-[#16a34a]' : 'text-[#a1a1aa]')}
            title={step.enabled ? '禁用等待' : '启用等待'}
          >
            <Power className="w-3 h-3" />
          </button>
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation()
              callbacks.onDeleteStep(step.id)
            }}
            className="p-1 rounded-md hover:bg-[#fef2f2] text-[#94a3b8] hover:text-[#dc2626]"
            title="删除等待"
          >
            <Trash2 className="w-3 h-3" />
          </button>
        </div>
      </div>
    </div>
  )

  // =========================================================================
  // 2. ACTION CARD (Core interactive UI step — flagship elevated surface)
  // =========================================================================
  const actionNode = (
    <div
      onClick={selectThis}
      className={cardSurfaceClass(
        cn(
          'group/card relative w-full rounded-2xl border bg-white cursor-pointer transition-all duration-150',
          compact ? 'px-3 py-2' : 'px-3.5 py-2.5'
        ),
        'border-[#e4e6ed] shadow-[0_1px_2px_rgba(15,23,42,0.03),0_2px_8px_-4px_rgba(15,23,42,0.04)] hover:border-[#cbd5e1] hover:shadow-[0_8px_22px_-10px_rgba(15,23,42,0.12)]'
      )}
    >
      {/* Subtle 3px semantic left edge indicator */}
      <span
        className={cn(
          'pointer-events-none absolute left-0 top-2.5 bottom-2.5 w-[3px] rounded-r-full transition-opacity',
          accent.stripe,
          isSelected || isActiveStep ? 'opacity-100' : 'opacity-55 group-hover/card:opacity-90'
        )}
      />

      {floatingDock}

      <div className="flex items-start gap-2.5 min-w-0">
        <div className="flex items-center gap-1.5 pt-0.5 shrink-0">
          {dragGrip}
          {inlineBreakpoint}
          {packCheckbox}
          <div
            className={cn(
              'relative rounded-xl border flex items-center justify-center shrink-0 shadow-[inset_0_1px_0_rgba(255,255,255,0.85)]',
              compact ? 'w-7 h-7' : 'w-9 h-9',
              accent.iconBg,
              accent.iconText,
              accent.iconBorder
            )}
          >
            {renderStateIcon(compact ? 'w-3.5 h-3.5' : 'w-[17px] h-[17px]')}
          </div>
        </div>

        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2 min-w-0">
            {depth > 0 && displayNo !== undefined && (
              <span className="text-[10.5px] font-mono text-[#94a3b8] tabular-nums shrink-0">
                {String(displayNo).padStart(2, '0')}
              </span>
            )}
            {renderEditableTitle(false)}
            {diagnosticBadge}
            {timingBadge}
            <div className="ml-auto flex items-center gap-1.5 shrink-0">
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

          <StepChipsRow chips={summary.chips} />

          {!compact && step.comment && (
            <div className="mt-1 text-[11px] text-[#94a3b8] truncate leading-snug">{step.comment}</div>
          )}
          {st?.error && (
            <div className="mt-1.5 px-2 py-1 rounded-lg bg-[#fef2f2] border border-[#fecaca] font-mono text-[10.5px] text-[#dc2626] truncate">
              {st.error}
            </div>
          )}
        </div>

        {mediaThumb && <div className="pt-0.5 shrink-0">{mediaThumb}</div>}
      </div>
    </div>
  )

  // =========================================================================
  // 3. AUXILIARY / DATA / SCRIPT CARD (Structured lower-elevation card)
  // =========================================================================
  const auxNode = (
    <div
      onClick={selectThis}
      className={cardSurfaceClass(
        cn(
          'group/card relative w-full rounded-xl border cursor-pointer transition-all duration-150',
          compact ? 'px-3 py-1.5' : 'px-3 py-2'
        ),
        'bg-white/85 border-[#e6e8ef] shadow-[0_1px_2px_rgba(15,23,42,0.025)] hover:bg-white hover:border-[#cbd5e1] hover:shadow-[0_6px_16px_-8px_rgba(15,23,42,0.09)]'
      )}
    >
      <span
        className={cn(
          'pointer-events-none absolute left-0 top-2 bottom-2 w-[2.5px] rounded-r-full opacity-45 group-hover/card:opacity-85',
          accent.stripe
        )}
      />

      {floatingDock}

      <div className="flex items-start gap-2.5 min-w-0">
        <div className="flex items-center gap-1.5 pt-0.5 shrink-0">
          {dragGrip}
          {inlineBreakpoint}
          {packCheckbox}
          <div
            className={cn(
              'w-7 h-7 rounded-lg border flex items-center justify-center shrink-0',
              accent.iconBg,
              accent.iconText,
              accent.iconBorder
            )}
          >
            {renderStateIcon('w-3.5 h-3.5')}
          </div>
        </div>

        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2 min-w-0">
            {depth > 0 && displayNo !== undefined && (
              <span className="text-[10.5px] font-mono text-[#94a3b8] tabular-nums shrink-0">
                {String(displayNo).padStart(2, '0')}
              </span>
            )}
            {renderEditableTitle(false)}
            {diagnosticBadge}
            {timingBadge}
            <div className="ml-auto shrink-0">{categoryPill}</div>
          </div>

          <StepChipsRow chips={summary.chips} />

          {/* Inline Syntax-Tinted Mini Preview for Python Script / Web Eval JS */}
          {summary.codePreview && summary.codePreview.lines.length > 0 && !compact && (
            <div className="mt-1.5 rounded-lg bg-[#f8f9fc] border border-[#e5e7f0] px-2.5 py-1.5 font-mono text-[10.5px] leading-[16px] text-[#334155] overflow-hidden">
              {summary.codePreview.lines.map((ln, i) => (
                <div key={i} className="truncate">
                  <span className="text-[#94a3b8] select-none mr-2">{i + 1}</span>
                  <span>{ln}</span>
                </div>
              ))}
              {summary.codePreview.totalLines > summary.codePreview.lines.length && (
                <div className="text-[10px] text-[#94a3b8] mt-0.5">
                  … 共 {summary.codePreview.totalLines} 行（点击右侧或切换代码视图编辑）
                </div>
              )}
            </div>
          )}

          {st?.error && (
            <div className="mt-1.5 px-2 py-1 rounded-lg bg-[#fef2f2] border border-[#fecaca] font-mono text-[10.5px] text-[#dc2626] truncate">
              {st.error}
            </div>
          )}
        </div>
      </div>
    </div>
  )

  // =========================================================================
  // 4. CONTROL FLOW CONTAINER (IF / LOOP_LIST / LOOP nested visual block)
  // =========================================================================
  const childCount = countAllSteps(step.children || [])
  const elseCount = countAllSteps(step.else_children || [])

  const renderBranchLane = (laneBranch: BranchKey) => {
    const list = step[laneBranch] || []
    const isElse = laneBranch === 'else_children'
    const laneKey = `${step.id}:${laneBranch}`
    const isLaneDropActive = dropTarget?.laneKey === laneKey

    const laneMeta = isElse
      ? {
          title: '否则执行 (ELSE)',
          badgeBg: 'bg-[#fef3c7] text-[#b45309] border-[#fde68a]',
          rail: 'bg-[#f59e0b]/70',
          btnHover: 'hover:border-[#f59e0b] hover:text-[#b45309] hover:bg-[#fffbeb]',
          icon: <GitBranch className="w-3 h-3" />,
        }
      : step.type === 'condition_if'
      ? {
          title: '满足条件执行 (THEN)',
          badgeBg: 'bg-[#ecfdf5] text-[#047857] border-[#a7f3d0]',
          rail: 'bg-[#10b981]/75',
          btnHover: 'hover:border-[#10b981] hover:text-[#047857] hover:bg-[#ecfdf5]',
          icon: <GitBranch className="w-3 h-3" />,
        }
      : step.type === 'loop_list'
      ? {
          title:
            p.click_before_children === false
              ? '单卡内部操作（自动相对定位）'
              : '每张卡片执行体',
          badgeBg: 'bg-[#ecfdf5] text-[#047857] border-[#a7f3d0]',
          rail: 'bg-[#10b981]/75',
          btnHover: 'hover:border-[#10b981] hover:text-[#047857] hover:bg-[#ecfdf5]',
          icon: <Repeat className="w-3 h-3" />,
        }
      : {
          title: p.loop_mode === 'data_pool' ? '每条数据执行体' : '循环体内步骤',
          badgeBg: 'bg-[#f5f3ff] text-[#6d28d9] border-[#ddd6fe]',
          rail: 'bg-[#8b5cf6]/75',
          btnHover: 'hover:border-[#8b5cf6] hover:text-[#6d28d9] hover:bg-[#f5f3ff]',
          icon: <Repeat className="w-3 h-3" />,
        }

    // Ultra-clean compact ELSE strip when empty (unless actively dragging over it)
    if (isElse && list.length === 0 && !draggedStepId) {
      return (
        <div
          onDragOver={(e) => {
            if (!draggedStepId) return
            e.preventDefault()
            e.stopPropagation()
            setDropTarget({ parentId: step.id, branch: laneBranch, index: 0, laneKey })
          }}
          onDrop={(e) => {
            e.preventDefault()
            e.stopPropagation()
            const srcId = draggedStepId
            setDraggedStepId(null)
            setDropTarget(null)
            if (srcId) callbacks.onDropStep(srcId, step.id, laneBranch, 0)
          }}
          className="flex items-center justify-between px-3 py-1.5 rounded-xl bg-white/70 border border-dashed border-[#e5e7eb] text-[11px] text-[#94a3b8]"
        >
          <span className="inline-flex items-center gap-1.5">
            <CornerDownRight className="w-3 h-3 text-[#d97706]/70" />
            <span>否则分支 (ELSE) · 未命中条件时跳过</span>
          </span>
          <ActionPickerPopover
            title="向 ELSE 分支添加步骤"
            align="end"
            onSelect={(t) => callbacks.onInsertAt(step.id, laneBranch, t)}
            trigger={
              <button
                type="button"
                onClick={(e) => e.stopPropagation()}
                className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-white border border-[#e4e4e7] text-[10.5px] font-medium text-[#71717a] hover:border-[#f59e0b] hover:text-[#b45309] transition"
              >
                <Plus className="w-3 h-3" /> 添加 ELSE
              </button>
            }
          />
        </div>
      )
    }

    return (
      <div
        onDragOver={(e) => {
          if (!draggedStepId) return
          e.preventDefault()
          e.stopPropagation()
          if (list.length === 0) {
            setDropTarget({ parentId: step.id, branch: laneBranch, index: 0, laneKey })
          }
        }}
        onDrop={(e) => {
          if (!draggedStepId) return
          if (list.length === 0 || isLaneDropActive) {
            e.preventDefault()
            e.stopPropagation()
            const srcId = draggedStepId
            setDraggedStepId(null)
            setDropTarget(null)
            callbacks.onDropStep(srcId, step.id, laneBranch, list.length)
          }
        }}
        className={cn(
          'relative rounded-xl pl-3.5 pr-2 py-2 transition-all',
          isLaneDropActive
            ? 'bg-[#eff6ff]/80 ring-2 ring-dashed ring-[#3b82f6]/60'
            : 'bg-white/65 border border-[#eceef4]'
        )}
      >
        {/* Colored vertical branch rail */}
        <span className={cn('pointer-events-none absolute left-1 top-2.5 bottom-2.5 w-[2.5px] rounded-full', laneMeta.rail)} />

        {/* Lane Header */}
        <div className="flex items-center justify-between gap-2 mb-2">
          <span
            className={cn(
              'inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full border text-[10.5px] font-semibold',
              laneMeta.badgeBg
            )}
          >
            {laneMeta.icon}
            {laneMeta.title}
            <span className="font-mono opacity-75">({list.length})</span>
          </span>

          <ActionPickerPopover
            title={`向「${laneMeta.title}」插入步骤`}
            align="end"
            onSelect={(t) => callbacks.onInsertAt(step.id, laneBranch, t)}
            trigger={
              <button
                type="button"
                onClick={(e) => e.stopPropagation()}
                className={cn(
                  'inline-flex items-center gap-1 px-2 py-0.5 rounded-lg bg-white border border-[#e4e6ed] text-[11px] font-medium text-[#52525b] transition shadow-2xs',
                  laneMeta.btnHover
                )}
              >
                <Plus className="w-3 h-3" /> 添加步骤
              </button>
            }
          />
        </div>

        {/* Nested Children */}
        {list.length === 0 ? (
          <div
            className={cn(
              'py-3 px-3 rounded-lg border border-dashed text-center text-[11px] transition',
              isLaneDropActive
                ? 'border-[#3b82f6] text-[#1d4ed8] bg-white font-medium'
                : 'border-[#dfe3ec] text-[#94a3b8]'
            )}
          >
            {isLaneDropActive ? '松开鼠标即可放入此分支' : '拖拽任意步骤到这里，或点击右上角「添加步骤」'}
          </div>
        ) : (
          <div className="space-y-0">
            {(() => {
              let childNo = 0
              return list.map((ch, ci) => (
                <StepNodeCard
                  key={ch.id}
                  step={ch}
                  index={ci}
                  siblingCount={list.length}
                  depth={depth + 1}
                  displayNo={getStepPresentation(ch.type) === 'connector' ? undefined : ++childNo}
                  parentId={step.id}
                  branch={laneBranch}
                  selectedStepId={selectedStepId}
                  hoveredSelfId={hoveredSelfId}
                  hoveredCodeStepId={hoveredCodeStepId}
                  activeRunningStepId={activeRunningStepId}
                  stepStates={stepStates}
                  diagnosticsByStep={diagnosticsByStep}
                  allWorkflows={allWorkflows}
                  collapsedIds={collapsedIds}
                  hideWaits={hideWaits}
                  compact={compact}
                  searchQuery={searchQuery}
                  packMode={false}
                  packIds={packIds}
                  draggedStepId={draggedStepId}
                  dropTarget={dropTarget}
                  setHoveredSelfId={setHoveredSelfId}
                  setDraggedStepId={setDraggedStepId}
                  setDropTarget={setDropTarget}
                  callbacks={callbacks}
                />
              ))
            })()}
          </div>
        )}

        {/* Loop-back footer hint for loops */}
        {step.type !== 'condition_if' && list.length > 0 && (
          <div className="mt-1.5 pt-1 border-t border-dashed border-[#e5e8f0] flex items-center justify-end gap-1 text-[10px] text-[#94a3b8] select-none">
            <RotateCw className="w-2.5 h-2.5" />
            <span>{step.type === 'loop_list' ? '本卡完成后自动继续下一张卡片' : '本轮结束后自动进入下一轮循环'}</span>
          </div>
        )}
      </div>
    )
  }

  const containerNode = (
    <div
      className={cardSurfaceClass(
        'group/card relative w-full rounded-2xl border transition-all duration-150',
        cn(accent.containerBorder, accent.containerBg, 'shadow-[0_2px_10px_-4px_rgba(15,23,42,0.06)]')
      )}
    >
      {floatingDock}

      {/* Container Header */}
      <div
        onClick={selectThis}
        className={cn(
          'flex items-start gap-2.5 px-3.5 py-2.5 cursor-pointer rounded-t-2xl',
          accent.containerHeaderBg,
          !isCollapsed && 'border-b border-[#e8ebf2]'
        )}
      >
        <div className="flex items-center gap-1 pt-0.5 shrink-0">
          {dragGrip}
          {inlineBreakpoint}
          {packCheckbox}
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation()
              callbacks.onToggleCollapse(step.id)
            }}
            className="w-5 h-5 rounded-md hover:bg-black/5 flex items-center justify-center text-[#64748b] transition"
            title={isCollapsed ? '展开分支步骤' : '折叠分支步骤'}
          >
            {isCollapsed ? <ChevronRight className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
          </button>
          <div
            className={cn(
              'w-8 h-8 rounded-xl border bg-white flex items-center justify-center shrink-0 shadow-2xs',
              accent.iconText,
              accent.iconBorder
            )}
          >
            {renderStateIcon('w-4 h-4')}
          </div>
        </div>

        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2 min-w-0">
            {depth > 0 && displayNo !== undefined && (
              <span className="text-[10.5px] font-mono text-[#94a3b8] tabular-nums shrink-0">
                {String(displayNo).padStart(2, '0')}
              </span>
            )}
            {renderEditableTitle(true)}
            {isCollapsed && (
              <span className="px-2 py-0.5 rounded-full bg-white/90 border border-[#e4e6ed] font-mono text-[10px] text-[#64748b] shrink-0">
                {step.type === 'condition_if'
                  ? `已折叠 · THEN ${childCount}${elseCount ? ` / ELSE ${elseCount}` : ''}`
                  : `已折叠 · ${childCount} 步`}
              </span>
            )}
            {diagnosticBadge}
            {timingBadge}
            <div className="ml-auto shrink-0">{categoryPill}</div>
          </div>

          <StepChipsRow chips={summary.chips} />

          {st?.error && (
            <div className="mt-1.5 px-2 py-1 rounded-lg bg-[#fef2f2] border border-[#fecaca] font-mono text-[10.5px] text-[#dc2626] truncate">
              {st.error}
            </div>
          )}
        </div>
      </div>

      {/* Container Lanes Body */}
      {!isCollapsed && (
        <div className="p-2.5 space-y-2 rounded-b-2xl">
          {def?.hasChildren && renderBranchLane('children')}
          {def?.hasElse && renderBranchLane('else_children')}
        </div>
      )}
    </div>
  )

  const body =
    tier === 'connector'
      ? connectorNode
      : tier === 'container'
      ? containerNode
      : tier === 'aux'
      ? auxNode
      : actionNode

  // =========================================================================
  // Left Timeline Gutter (Root level only: Continuous Spine + Breakpoint + Seq)
  // =========================================================================
  const gutter = depth === 0 && (
    <div className="relative w-[50px] shrink-0 select-none">
      {/* Continuous Spine Line */}
      <span
        className={cn(
          'pointer-events-none absolute left-[13px] w-[1.5px] transition-colors',
          isActiveStep ? 'bg-[#2563eb]' : stName === 'ok' ? 'bg-[#86efac]' : 'bg-[#e2e6ef]',
          index === 0 ? 'top-0' : '-top-2',
          isLast ? 'bottom-0' : '-bottom-2'
        )}
      />

      {tier !== 'connector' && (
        <div
          className={cn(
            'absolute inset-0 flex items-center',
            tier === 'container' && !isCollapsed ? 'items-start pt-[16px]' : 'items-center'
          )}
        >
          {/* Breakpoint Dot Slot */}
          <div className="w-[26px] shrink-0 flex justify-center">
            <Tooltip>
              <TooltipTrigger asChild>
                <button
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation()
                    callbacks.onToggleBreakpoint(step.id)
                  }}
                  className="group/bp relative z-10 w-5 h-5 flex items-center justify-center"
                >
                  <span
                    className={cn(
                      'rounded-full transition-all duration-150',
                      step.breakpoint
                        ? 'w-2.5 h-2.5 bg-[#dc2626] ring-[3px] ring-[#fecaca] shadow-[0_0_0_1px_#fff]'
                        : isActiveStep
                        ? 'w-2.5 h-2.5 bg-[#2563eb] ring-[3px] ring-[#bfdbfe]'
                        : stName === 'ok'
                        ? 'w-2 h-2 bg-[#16a34a] ring-2 ring-[#f6f7fa]'
                        : 'w-2 h-2 bg-[#cbd5e1] ring-2 ring-[#f6f7fa] group-hover/bp:w-2.5 group-hover/bp:h-2.5 group-hover/bp:bg-[#ef4444]/60'
                    )}
                  />
                </button>
              </TooltipTrigger>
              <TooltipContent>{step.breakpoint ? '点击取消断点 (F9)' : '点击设置断点 (F9)'}</TooltipContent>
            </Tooltip>
          </div>

          {/* Monospace Step Sequence Number */}
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation()
              callbacks.onToggleBreakpoint(step.id)
            }}
            className={cn(
              'w-[22px] text-left font-mono text-[11px] leading-none tabular-nums transition-colors',
              step.breakpoint
                ? 'text-[#dc2626] font-bold'
                : isSelected
                ? 'text-[#2563eb] font-bold'
                : isCodeHovered
                ? 'text-[#4f46e5] font-semibold'
                : 'text-[#94a3b8] hover:text-[#475569]'
            )}
          >
            {String(displayNo ?? index + 1).padStart(2, '0')}
          </button>
        </div>
      )}
    </div>
  )

  return (
    <div
      data-step-id={step.id}
      className={cn(
        'group/row relative flex',
        tier === 'connector' ? 'py-0' : compact ? 'py-1' : 'py-1.5'
      )}
      draggable={!editingName}
      onDragStart={(e) => {
        if (editingName) {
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
        setHoveredSelfId(step.id)
        callbacks.onHoverStep?.(step.id)
      }}
      onMouseLeave={(e) => {
        e.stopPropagation()
        if (hoveredSelfId === step.id) setHoveredSelfId(null)
        callbacks.onHoverStep?.(null)
      }}
    >
      {/* Glowing Drag Insertion Indicator (Before) */}
      {isDropBefore && (
        <div
          className="pointer-events-none absolute -top-[2px] right-1 z-30 flex items-center"
          style={{ left: depth === 0 ? 50 : 0 }}
        >
          <span className="w-2.5 h-2.5 rounded-full bg-[#2563eb] ring-2 ring-[#bfdbfe] -ml-1" />
          <span className="flex-1 h-[2.5px] rounded-full bg-[#2563eb] shadow-[0_0_8px_rgba(37,99,235,0.6)]" />
        </div>
      )}

      {gutter}
      <div className="flex-1 min-w-0">{body}</div>

      {/* Glowing Drag Insertion Indicator (After last item) */}
      {isDropAfter && (
        <div
          className="pointer-events-none absolute -bottom-[2px] right-1 z-30 flex items-center"
          style={{ left: depth === 0 ? 50 : 0 }}
        >
          <span className="w-2.5 h-2.5 rounded-full bg-[#2563eb] ring-2 ring-[#bfdbfe] -ml-1" />
          <span className="flex-1 h-[2.5px] rounded-full bg-[#2563eb] shadow-[0_0_8px_rgba(37,99,235,0.6)]" />
        </div>
      )}

      {/* Sleek Between-Step Micro Insert Button (Top Seam) */}
      {tier !== 'connector' && !draggedStepId && (
        <div
          className={cn(
            'pointer-events-none absolute -top-2 right-0 z-10 flex items-center justify-center transition-opacity duration-150',
            isHoveredSelf ? 'opacity-100' : 'opacity-0'
          )}
          style={{ left: depth === 0 ? 50 : 0 }}
        >
          <ActionPickerPopover
            title={parentId ? `在此分支第 ${index + 1} 步前插入` : `在第 ${index + 1} 步之前插入新步骤`}
            align="center"
            onSelect={(t) => callbacks.onInsertAt(parentId, branch, t, index)}
            trigger={
              <button
                type="button"
                aria-label="在此步之前插入"
                className="pointer-events-auto inline-flex items-center gap-1 h-4 px-2 rounded-full bg-white border border-[#dce1eb] shadow-[0_2px_6px_rgba(15,23,42,0.08)] text-[10px] font-medium text-[#64748b] hover:bg-[#2563eb] hover:border-[#2563eb] hover:text-white transition-all"
              >
                <Plus className="w-2.5 h-2.5" />
                <span>插入</span>
              </button>
            }
          />
        </div>
      )}
    </div>
  )
}
