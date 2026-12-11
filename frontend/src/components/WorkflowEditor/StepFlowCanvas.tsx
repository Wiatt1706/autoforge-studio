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
  GripVertical,
  Layers,
  MousePointerClick,
  Play,
  Plus,
  Redo2,
  Repeat,
  RotateCw,
  Search,
  Type,
  Undo2,
  X,
} from 'lucide-react'
import type { DiagnosticIssue, StepExecState, Workflow, WorkflowStep } from '../../types'
import { Button } from '../ui/button'
import { Tooltip, TooltipContent, TooltipTrigger } from '../ui/tooltip'
import { ActionPickerPopover } from './ActionPickerPopover'
import { BranchCurveRail, FLOW_GUTTER_W, getRailIndent, getRailX } from './GitRailColumn'
import { StepNodeCard, type StepFlowCallbacks } from './StepNodeCard'
import {
  buildFlattenedFlowRows,
  collectAllStepIds,
  collectContainerIds,
  collectFlowMetrics,
  findStepInTree,
  findStepLocation,
  flattenVisibleStepIds,
  isDescendantOf,
  stepMatchesQuery,
  subtreeHasMatch,
  type BranchKey,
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

// ---- 统一拖拽模型：把画布上每个可落点抽象成「内容坐标系」里的几何槽位 ----
type DropEntryKind = 'row' | 'lane' | 'end'

interface DropEntry {
  kind: DropEntryKind
  /** 内容坐标系（随滚动稳定，不需逐帧重测） */
  top: number
  bottom: number
  left: number
  width: number
  parentId: string | null
  branch: BranchKey | null
  index: number
  laneKey?: string
  stepId?: string
}

interface DropIndicator {
  key: string
  parentId: string | null
  branch: BranchKey | null
  index: number
  laneKey?: string
  y: number
  left: number
  width: number
}

interface DragSession {
  /** 被拖动的步骤 id（首个为抓手所在步骤） */
  ids: string[]
  /** 实际参与移动的顶层步骤（与 moveStepsToLocation 的 picked 一致：命中祖先后不再深入） */
  pickedIds: string[]
  draggedSet: Set<string>
  /** 列表 key -> 被移动项在该列表中的原始下标（升序） */
  sourceByList: Map<string, number[]>
}

/** 指针移动超过该距离才判定为拖拽，保证点击/选择不受影响 */
const DRAG_THRESHOLD = 4
/** 距上下边缘多少像素内开始自动滚动 */
const AUTO_SCROLL_EDGE = 72
const AUTO_SCROLL_MAX = 22
/** 悬停折叠容器多久后自动展开，方便把步骤拖进去 */
const AUTO_EXPAND_DELAY = 550

const listKeyOf = (parentId: string | null, branch: BranchKey | null) => `${parentId ?? '__root__'}|${branch ?? ''}`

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
  // 默认紧凑密度 + 等待节点默认收紧为刻度，点击等待刻度时再展开成完整卡片
  const hideWaits = true
  const compact = true
  const [collapsedIds, setCollapsedIds] = useState<Set<string>>(() => new Set())
  const [expandedSubWfStepIds, setExpandedSubWfStepIds] = useState<Set<string>>(() => new Set())
  const [hoveredSelfId, setHoveredSelfId] = useState<string | null>(null)
  // ---- 统一拖拽会话（单选 / 多选同一套）----
  const [dragging, setDragging] = useState(false)
  const [draggedStepIds, setDraggedStepIds] = useState<string[]>([])
  /** 需要置灰的步骤：被拖动步骤 + 其全部子孙（整棵子树一起淡出） */
  const [dimmedStepIds, setDimmedStepIds] = useState<string[]>([])
  const [dropTarget, setDropTarget] = useState<DropIndicator | null>(null)
  const dragPendingRef = useRef<{ ids: string[]; x: number; y: number } | null>(null)
  const dragSessionRef = useRef<DragSession | null>(null)
  const dragEntriesRef = useRef<DropEntry[]>([])
  const pointerRef = useRef<{ x: number; y: number }>({ x: 0, y: 0 })
  const ghostRef = useRef<HTMLDivElement | null>(null)
  const rafRef = useRef<number | null>(null)
  const lastTargetRef = useRef<DropIndicator | null>(null)
  const hoverExpandRef = useRef<{ id: string; since: number } | null>(null)
  const suppressClickRef = useRef(false)
  const stepsRef = useRef(workflow.steps)
  stepsRef.current = workflow.steps
  const collapsedIdsRef = useRef(collapsedIds)
  collapsedIdsRef.current = collapsedIds
  const callbacksRef = useRef(callbacks)
  callbacksRef.current = callbacks
  const toggleCollapseRef = useRef<(stepId: string) => void>(() => {})
  const dragApiRef = useRef<{
    measure: () => void
    resolve: (clientY: number) => DropIndicator | null
    start: (ids: string[]) => void
    end: (commit: boolean, target: DropIndicator | null) => void
    schedule: () => void
  } | null>(null)
  // 多选编排：画布框选（坐标统一使用内容坐标系，随滚动稳定；贴边自动滚动）
  const [marqueeActive, setMarqueeActive] = useState(false)
  /** 框选起点（内容坐标），滚动时保持不动 */
  const marqueeAnchorRef = useRef<{ x: number; y: number } | null>(null)
  const marqueeBoxRef = useRef<{ x0: number; y0: number; x1: number; y1: number } | null>(null)
  const marqueeElRef = useRef<HTMLDivElement | null>(null)
  const marqueePointerRef = useRef<{ x: number; y: number }>({ x: 0, y: 0 })
  const marqueeRafRef = useRef<number | null>(null)
  const marqueeAdditiveRef = useRef(false)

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

  // 搜索命中列表（文档顺序），用于 Enter / Shift+Enter 逐条定位
  const searchMatches = useMemo(() => {
    const q = searchQuery.trim()
    if (!q) return []
    const ids: string[] = []
    const walk = (list: WorkflowStep[]) => {
      for (const s of list) {
        if (stepMatchesQuery(s, q)) ids.push(s.id)
        if (s.children?.length) walk(s.children)
        if (s.else_children?.length) walk(s.else_children)
      }
    }
    walk(workflow.steps)
    return ids
  }, [workflow.steps, searchQuery])
  const matchCount = searchMatches.length
  const [activeMatchIdx, setActiveMatchIdx] = useState(0)
  const activeMatchId =
    matchCount > 0 ? searchMatches[Math.min(activeMatchIdx, matchCount - 1)] : null

  const scrollToMatch = (id: string) => {
    const el = scrollContainerRef.current?.querySelector<HTMLElement>(`[data-step-id="${CSS.escape(id)}"]`)
    el?.scrollIntoView({ behavior: 'smooth', block: 'center' })
  }

  // 搜索时自动滚动定位到当前命中项
  useEffect(() => {
    if (!activeMatchId) return
    scrollToMatch(activeMatchId)
  }, [activeMatchId, searchQuery])

  // Compile flat Git-branch flow graph rows (ZERO width shrinkage across arbitrary depth!)
  const { rows: flowRows } = useMemo(
    () =>
      buildFlattenedFlowRows({
        steps: workflow.steps,
        collapsedIds: effectiveCollapsedIds,
        expandedSubWfStepIds,
        allWorkflows,
        currentWorkflowId: workflow.id,
        dragging,
      }),
    [workflow.steps, effectiveCollapsedIds, expandedSubWfStepIds, allWorkflows, workflow.id, dragging]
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

  // 新增/选中的步骤若落在可视区外（窗口较小、或追加到末尾超出底部），自动滚动到可见位置
  useEffect(() => {
    if (!selectedStepId) return
    const container = scrollContainerRef.current
    if (!container) return
    const el = container.querySelector<HTMLElement>(`[data-step-id="${CSS.escape(selectedStepId)}"]`)
    if (!el) return
    const view = container.getBoundingClientRect()
    const rect = el.getBoundingClientRect()
    if (rect.top < view.top || rect.bottom > view.bottom) {
      el.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
    }
  }, [selectedStepId])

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

      // 搜索状态优先：Esc 只退出搜索，不触发步骤取消选中/退出多选
      if (e.key === 'Escape' && searchQuery.trim()) {
        if (document.querySelector('[data-radix-popper-content-wrapper], [role="dialog"]')) return
        e.preventDefault()
        e.stopImmediatePropagation()
        setSearchQuery('')
        return
      }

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

      if (e.key === 'Delete' && !packMode) {
        e.preventDefault()
        callbacks.onDeleteStep(selectedStepId)
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [workflow.steps, selectedStepId, effectiveCollapsedIds, hideWaits, callbacks, onUndo, onRedo, packMode, searchQuery])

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

  // ---- 统一拖拽控制器：单选/多选同一套，几何槽位 + rAF 解析，指针事件驱动 ----
  toggleCollapseRef.current = handleToggleCollapse

  /** 一次性把画布上所有可落点测成「内容坐标系」槽位，拖拽期间不再逐帧读 DOM */
  const measureDropEntries = () => {
    const container = scrollContainerRef.current
    if (!container) {
      dragEntriesRef.current = []
      return
    }
    const cr = container.getBoundingClientRect()
    const sy = container.scrollTop
    const sx = container.scrollLeft
    const entries: DropEntry[] = []
    const pushEntry = (
      el: HTMLElement,
      kind: DropEntryKind,
      extra: Pick<DropEntry, 'parentId' | 'branch' | 'index'> & { laneKey?: string; stepId?: string }
    ) => {
      const r = el.getBoundingClientRect()
      const body = el.querySelector<HTMLElement>('[data-drop-body]')
      const br = body ? body.getBoundingClientRect() : r
      entries.push({
        kind,
        top: r.top - cr.top + sy,
        bottom: r.bottom - cr.top + sy,
        left: br.left - cr.left + sx,
        width: br.width,
        ...extra,
      })
    }
    container.querySelectorAll<HTMLElement>('[data-drop-row]').forEach((el) => {
      pushEntry(el, 'row', {
        parentId: el.dataset.dropParent || null,
        branch: (el.dataset.dropBranch as BranchKey) || null,
        index: Number(el.dataset.dropIndex ?? 0),
        stepId: el.dataset.stepId,
      })
    })
    container.querySelectorAll<HTMLElement>('[data-drop-lane]').forEach((el) => {
      pushEntry(el, 'lane', {
        parentId: el.dataset.dropParent || null,
        branch: (el.dataset.dropBranch as BranchKey) || null,
        index: 0,
        laneKey: el.dataset.dropLane,
      })
    })
    container.querySelectorAll<HTMLElement>('[data-drop-end]').forEach((el) => {
      pushEntry(el, 'end', { parentId: null, branch: null, index: stepsRef.current.length })
    })
    dragEntriesRef.current = entries
  }

  /** 落点合法性：不能拖进自己的子树；同列表内原地不动视为无效（不显示指示线） */
  const isDropTargetValid = (
    session: DragSession,
    parentId: string | null,
    branch: BranchKey | null,
    index: number
  ) => {
    const steps = stepsRef.current
    if (parentId) {
      for (const id of session.ids) {
        if (parentId === id || isDescendantOf(steps, id, parentId)) return false
      }
    }
    const idxs = session.sourceByList.get(listKeyOf(parentId, branch))
    if (idxs && idxs.length === session.pickedIds.length) {
      const min = idxs[0]
      const max = idxs[idxs.length - 1]
      // 只有连续块内的落点才是「原地不动」；非连续选择落进去会真实改变顺序
      const contiguous = max - min + 1 === idxs.length
      if (contiguous && index >= min && index <= max + 1) return false
    }
    return true
  }

  const resolveDropIndicator = (clientY: number): DropIndicator | null => {
    const container = scrollContainerRef.current
    const session = dragSessionRef.current
    if (!container || !session) return null
    const entries = dragEntriesRef.current
    if (!entries.length) return null
    const cr = container.getBoundingClientRect()
    const y = clientY - cr.top + container.scrollTop

    const build = (e: DropEntry, index: number, lineY: number): DropIndicator | null => {
      if (!isDropTargetValid(session, e.parentId, e.branch, index)) return null
      return {
        key: `${e.parentId ?? ''}|${e.branch ?? ''}|${index}|${e.laneKey ?? ''}`,
        parentId: e.parentId,
        branch: e.branch,
        index,
        laneKey: e.kind === 'lane' ? e.laneKey : undefined,
        y: lineY,
        left: e.left,
        width: e.width,
      }
    }

    // 1) 区域优先：分支头 / 空分支 / 流程末尾
    for (const e of entries) {
      if (e.kind === 'row') continue
      if (y >= e.top && y <= e.bottom) return build(e, e.index, e.top)
    }
    // 2) 命中步骤行：按行中点精确判断「之前 / 之后」
    for (const e of entries) {
      if (e.kind !== 'row') continue
      if (y >= e.top && y <= e.bottom) {
        const before = y < (e.top + e.bottom) / 2
        return build(e, before ? e.index : e.index + 1, before ? e.top : e.bottom)
      }
    }
    // 3) 行间空隙：取最近的边界
    let best: { e: DropEntry; index: number; y: number; dist: number } | null = null
    for (const e of entries) {
      if (e.kind !== 'row') continue
      const dTop = Math.abs(y - e.top)
      if (!best || dTop < best.dist) best = { e, index: e.index, y: e.top, dist: dTop }
      const dBottom = Math.abs(y - e.bottom)
      if (dBottom < best.dist) best = { e, index: e.index + 1, y: e.bottom, dist: dBottom }
    }
    return best ? build(best.e, best.index, best.y) : null
  }

  const updateGhostPosition = () => {
    const el = ghostRef.current
    if (!el) return
    const { x, y } = pointerRef.current
    el.style.transform = `translate3d(${Math.round(x + 14)}px, ${Math.round(y + 12)}px, 0)`
  }

  const scheduleDragFrame = () => {
    if (rafRef.current !== null) return
    rafRef.current = requestAnimationFrame(runDragFrame)
  }

  const runDragFrame = () => {
    rafRef.current = null
    const session = dragSessionRef.current
    const container = scrollContainerRef.current
    if (!session || !container) return
    const { y } = pointerRef.current
    const cr = container.getBoundingClientRect()

    // 贴近上下边缘时自动滚动，速度随距离线性增强
    let scrolled = false
    if (y < cr.top + AUTO_SCROLL_EDGE) {
      const ratio = Math.min(1, (cr.top + AUTO_SCROLL_EDGE - y) / AUTO_SCROLL_EDGE)
      const before = container.scrollTop
      container.scrollTop = before - Math.max(2, Math.round(ratio * AUTO_SCROLL_MAX))
      scrolled = container.scrollTop !== before
    } else if (y > cr.bottom - AUTO_SCROLL_EDGE) {
      const ratio = Math.min(1, (y - (cr.bottom - AUTO_SCROLL_EDGE)) / AUTO_SCROLL_EDGE)
      const before = container.scrollTop
      container.scrollTop = before + Math.max(2, Math.round(ratio * AUTO_SCROLL_MAX))
      scrolled = container.scrollTop !== before
    }

    const target = resolveDropIndicator(y)
    if ((target?.key ?? null) !== (lastTargetRef.current?.key ?? null)) {
      lastTargetRef.current = target
      setDropTarget(target)
    }

    // 悬停在折叠容器上超过阈值后自动展开，方便把步骤拖进分支
    const cy = y - cr.top + container.scrollTop
    const hovered = dragEntriesRef.current.find((e) => e.kind === 'row' && cy >= e.top && cy <= e.bottom)
    const hid = hovered?.stepId
    if (hid && !session.draggedSet.has(hid) && collapsedIdsRef.current.has(hid)) {
      const h = hoverExpandRef.current
      if (!h || h.id !== hid) hoverExpandRef.current = { id: hid, since: performance.now() }
      else if (performance.now() - h.since > AUTO_EXPAND_DELAY) {
        hoverExpandRef.current = null
        toggleCollapseRef.current(hid)
      }
    } else {
      hoverExpandRef.current = null
    }

    updateGhostPosition()
    // 边缘滚动或等待自动展开期间保持帧循环，静止悬停也能触发
    if (scrolled || hoverExpandRef.current) scheduleDragFrame()
  }

  const startDragSession = (ids: string[]) => {
    const steps = stepsRef.current
    const draggedSet = new Set(ids)
    // 与 stepTree.moveStepsToLocation 保持一致：祖先已被拖动时，其后代不重复参与移动
    const pickedIds = ids.filter(
      (id) => !ids.some((other) => other !== id && isDescendantOf(steps, other, id))
    )
    const sourceByList = new Map<string, number[]>()
    for (const id of pickedIds) {
      const loc = findStepLocation(steps, id)
      if (!loc) continue
      const k = listKeyOf(loc.parentId, loc.branch)
      const arr = sourceByList.get(k)
      if (arr) arr.push(loc.index)
      else sourceByList.set(k, [loc.index])
    }
    sourceByList.forEach((arr) => arr.sort((a, b) => a - b))
    dragSessionRef.current = { ids, pickedIds, draggedSet, sourceByList }
    lastTargetRef.current = null
    hoverExpandRef.current = null
    suppressClickRef.current = true
    setDraggedStepIds(ids)
    // 整棵子树一起置灰：容器被拖走时，展开的子步骤视觉上要跟着一起淡出
    const dimSeen = new Set<string>()
    const dimIds: string[] = []
    for (const id of ids) {
      const node = findStepInTree(steps, id)
      if (!node) continue
      for (const subId of collectAllStepIds([node])) {
        if (dimSeen.has(subId)) continue
        dimSeen.add(subId)
        dimIds.push(subId)
      }
    }
    setDimmedStepIds(dimIds)
    setDragging(true)
    // 清掉按下瞬间可能已经产生的文字选区，避免拖拽时出现选中高亮
    window.getSelection()?.removeAllRanges()
    document.body.style.userSelect = 'none'
    document.body.style.cursor = 'grabbing'
    measureDropEntries()
  }

  const endDragSession = (commit: boolean, target: DropIndicator | null) => {
    const session = dragSessionRef.current
    if (!session) return
    dragSessionRef.current = null
    if (rafRef.current !== null) {
      cancelAnimationFrame(rafRef.current)
      rafRef.current = null
    }
    lastTargetRef.current = null
    hoverExpandRef.current = null
    dragEntriesRef.current = []
    document.body.style.userSelect = ''
    document.body.style.cursor = ''
    setDragging(false)
    setDraggedStepIds([])
    setDimmedStepIds([])
    setDropTarget(null)
    // 紧跟 pointerup 的 click 会被捕获拦截；延后复位，避免取消拖拽后吞掉下一次正常点击
    window.setTimeout(() => {
      suppressClickRef.current = false
    }, 0)
    if (commit && target) {
      const cb = callbacksRef.current
      if (cb.onDropSteps) cb.onDropSteps(session.ids, target.parentId, target.branch, target.index)
      else cb.onDropStep(session.ids[0], target.parentId, target.branch, target.index)
    }
  }

  // 每次渲染后刷新控制器引用，保证全局监听始终调用最新实现
  useEffect(() => {
    dragApiRef.current = {
      measure: measureDropEntries,
      resolve: resolveDropIndicator,
      start: startDragSession,
      end: endDragSession,
      schedule: scheduleDragFrame,
    }
  })

  // 行结构变化（拖拽中自动展开分支等）后重新测量槽位
  useEffect(() => {
    if (dragSessionRef.current) measureDropEntries()
  }, [flowRows])

  // 全局指针 / 键盘监听：拖拽会话期间接管移动、落下、取消
  useEffect(() => {
    const onPointerMove = (e: PointerEvent) => {
      pointerRef.current = { x: e.clientX, y: e.clientY }
      const api = dragApiRef.current
      if (!api) return
      const pending = dragPendingRef.current
      if (pending && !dragSessionRef.current) {
        const dx = e.clientX - pending.x
        const dy = e.clientY - pending.y
        if (dx * dx + dy * dy < DRAG_THRESHOLD * DRAG_THRESHOLD) return
        dragPendingRef.current = null
        api.start(pending.ids)
      }
      if (dragSessionRef.current) api.schedule()
    }
    const onPointerUp = (e: PointerEvent) => {
      dragPendingRef.current = null
      const api = dragApiRef.current
      if (!api || !dragSessionRef.current) return
      pointerRef.current = { x: e.clientX, y: e.clientY }
      const target = api.resolve(e.clientY)
      api.end(true, target)
    }
    const onPointerCancel = () => {
      dragPendingRef.current = null
      dragApiRef.current?.end(false, null)
    }
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key !== 'Escape' || !dragSessionRef.current) return
      e.preventDefault()
      e.stopPropagation()
      dragPendingRef.current = null
      dragApiRef.current?.end(false, null)
    }
    // 拦截浏览器原生拖拽（图片/文字），避免与指针拖拽打架
    const onNativeDragStart = (e: Event) => {
      if (dragSessionRef.current || dragPendingRef.current) e.preventDefault()
    }
    // 拖拽结束后紧跟的 click 不应触发选中/勾选
    const onClickCapture = (e: MouseEvent) => {
      if (!suppressClickRef.current) return
      suppressClickRef.current = false
      e.preventDefault()
      e.stopPropagation()
    }
    const onResize = () => {
      if (dragSessionRef.current) dragApiRef.current?.measure()
    }
    // 任何新的按下都作废上一次未升级为拖拽的待定手势
    const onPointerDownCapture = () => {
      dragPendingRef.current = null
    }
    window.addEventListener('pointerdown', onPointerDownCapture, true)
    window.addEventListener('pointermove', onPointerMove)
    window.addEventListener('pointerup', onPointerUp)
    window.addEventListener('pointercancel', onPointerCancel)
    window.addEventListener('keydown', onKeyDown, true)
    window.addEventListener('dragstart', onNativeDragStart, true)
    window.addEventListener('click', onClickCapture, true)
    window.addEventListener('resize', onResize)
    window.addEventListener('blur', onPointerCancel)
    return () => {
      window.removeEventListener('pointerdown', onPointerDownCapture, true)
      window.removeEventListener('pointermove', onPointerMove)
      window.removeEventListener('pointerup', onPointerUp)
      window.removeEventListener('pointercancel', onPointerCancel)
      window.removeEventListener('keydown', onKeyDown, true)
      window.removeEventListener('dragstart', onNativeDragStart, true)
      window.removeEventListener('click', onClickCapture, true)
      window.removeEventListener('resize', onResize)
      window.removeEventListener('blur', onPointerCancel)
      dragApiRef.current?.end(false, null)
      document.body.style.userSelect = ''
      document.body.style.cursor = ''
    }
  }, [])

  /** 指针位置 -> 内容坐标系（以滚动容器可视区为原点，叠加当前滚动量，滚动时稳定） */
  const toCanvasPoint = (clientX: number, clientY: number) => {
    const container = scrollContainerRef.current
    if (!container) return null
    const cr = container.getBoundingClientRect()
    const x = Math.min(Math.max(clientX - cr.left, 0), container.clientWidth)
    const y = Math.min(Math.max(clientY - cr.top, 0), container.clientHeight)
    return { x: x + container.scrollLeft, y: y + container.scrollTop }
  }

  /** 直接改选框 DOM，避免框选/自动滚动期间逐帧触发整棵流程重渲染 */
  const applyMarqueeBox = (box: { x0: number; y0: number; x1: number; y1: number }) => {
    marqueeBoxRef.current = box
    const el = marqueeElRef.current
    if (!el) return
    el.style.left = `${Math.min(box.x0, box.x1)}px`
    el.style.top = `${Math.min(box.y0, box.y1)}px`
    el.style.width = `${Math.abs(box.x1 - box.x0)}px`
    el.style.height = `${Math.abs(box.y1 - box.y0)}px`
  }

  /** 锚点固定 + 最新指针 + 当前滚动 重算选框：滚动时起点不会跟着视口漂移 */
  const syncMarqueeBox = () => {
    const anchor = marqueeAnchorRef.current
    const p = toCanvasPoint(marqueePointerRef.current.x, marqueePointerRef.current.y)
    if (!anchor || !p) return
    applyMarqueeBox({ x0: anchor.x, y0: anchor.y, x1: p.x, y1: p.y })
  }

  const scheduleMarqueeFrame = () => {
    if (marqueeRafRef.current !== null) return
    marqueeRafRef.current = requestAnimationFrame(runMarqueeFrame)
  }

  const runMarqueeFrame = () => {
    marqueeRafRef.current = null
    const container = scrollContainerRef.current
    if (!container || !marqueeAnchorRef.current) return
    const cr = container.getBoundingClientRect()
    const { y } = marqueePointerRef.current

    // 贴近上下边缘时自动滚动，速度随距离线性增强
    let scrolled = false
    if (y < cr.top + AUTO_SCROLL_EDGE) {
      const ratio = Math.min(1, (cr.top + AUTO_SCROLL_EDGE - y) / AUTO_SCROLL_EDGE)
      const before = container.scrollTop
      container.scrollTop = before - Math.max(2, Math.round(ratio * AUTO_SCROLL_MAX))
      scrolled = container.scrollTop !== before
    } else if (y > cr.bottom - AUTO_SCROLL_EDGE) {
      const ratio = Math.min(1, (y - (cr.bottom - AUTO_SCROLL_EDGE)) / AUTO_SCROLL_EDGE)
      const before = container.scrollTop
      container.scrollTop = before + Math.max(2, Math.round(ratio * AUTO_SCROLL_MAX))
      scrolled = container.scrollTop !== before
    }

    syncMarqueeBox()
    // 仍在边缘且还能继续滚动时保持帧循环，选框随内容一起延伸
    if (scrolled) scheduleMarqueeFrame()
  }

  // 画布按下：卡片上 = 准备拖拽（移动超过阈值才真正开始）；空白处 = 框选（仅多选编排模式）
  const handleCanvasPointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0) return
    const target = e.target as HTMLElement
    // 按钮/输入框/断点圆点等交互元素不参与拖拽与框选
    if (
      target.closest(
        'button, input, textarea, select, a, [role="button"], [contenteditable="true"], [data-no-drag]'
      )
    )
      return
    const rowEl = target.closest<HTMLElement>('[data-step-id]')
    if (rowEl?.dataset.stepId && !rowEl.dataset.readonlySubwf) {
      const id = rowEl.dataset.stepId
      // 多选时拖动任一选中项 = 整体移动；拖动未选中项 = 只移动它
      const ids =
        packMode && packIds.has(id) ? [id, ...Array.from(packIds).filter((x) => x !== id)] : [id]
      dragPendingRef.current = { ids, x: e.clientX, y: e.clientY }
      pointerRef.current = { x: e.clientX, y: e.clientY }
      return
    }
    if (!packMode || !callbacks.onSetPackIds) return
    if (target.closest('[data-step-id], [data-readonly-subwf], [data-no-marquee]')) return
    const start = toCanvasPoint(e.clientX, e.clientY)
    if (!start) return
    marqueeAnchorRef.current = start
    marqueePointerRef.current = { x: e.clientX, y: e.clientY }
    marqueeAdditiveRef.current = e.ctrlKey || e.metaKey || e.shiftKey
    setMarqueeActive(true)
    applyMarqueeBox({ x0: start.x, y0: start.y, x1: start.x, y1: start.y })
    e.currentTarget.setPointerCapture(e.pointerId)
    e.preventDefault()
  }

  const handleCanvasPointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!marqueeAnchorRef.current) return
    marqueePointerRef.current = { x: e.clientX, y: e.clientY }
    syncMarqueeBox()
    const container = scrollContainerRef.current
    if (!container) return
    const cr = container.getBoundingClientRect()
    // 贴边后启动自动滚动帧循环，即使指针不再移动也能持续延伸选框
    if (e.clientY < cr.top + AUTO_SCROLL_EDGE || e.clientY > cr.bottom - AUTO_SCROLL_EDGE) {
      scheduleMarqueeFrame()
    }
  }

  const handleCanvasPointerUp = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!marqueeAnchorRef.current) return
    // 用最终指针位置与当前滚动量结算，保证自动滚动后选框仍然精确
    marqueePointerRef.current = { x: e.clientX, y: e.clientY }
    syncMarqueeBox()
    const box = marqueeBoxRef.current
    marqueeAnchorRef.current = null
    marqueeBoxRef.current = null
    setMarqueeActive(false)
    if (marqueeRafRef.current !== null) {
      cancelAnimationFrame(marqueeRafRef.current)
      marqueeRafRef.current = null
    }
    const additive = marqueeAdditiveRef.current
    const container = scrollContainerRef.current
    if (!container || !box) return
    const dx = Math.abs(box.x1 - box.x0)
    const dy = Math.abs(box.y1 - box.y0)
    if (dx < 4 && dy < 4) {
      // 空白处单击：退出多选（按住 Ctrl/Shift 时保留）
      if (!additive) callbacks.onSetPackIds?.([])
      return
    }
    const cr = container.getBoundingClientRect()
    const sx = container.scrollLeft
    const sy = container.scrollTop
    const left = Math.min(box.x0, box.x1)
    const right = Math.max(box.x0, box.x1)
    const top = Math.min(box.y0, box.y1)
    const bottom = Math.max(box.y0, box.y1)
    const picked: string[] = []
    container.querySelectorAll<HTMLElement>('[data-step-id]').forEach((el) => {
      const r = el.getBoundingClientRect()
      const elLeft = r.left - cr.left + sx
      const elRight = r.right - cr.left + sx
      const elTop = r.top - cr.top + sy
      const elBottom = r.bottom - cr.top + sy
      if (elRight >= left && elLeft <= right && elBottom >= top && elTop <= bottom) {
        const id = el.dataset.stepId
        if (id) picked.push(id)
      }
    })
    // 子流程预览卡片没有 data-step-id，天然不会被框选
    const next = additive ? Array.from(new Set([...packIds, ...picked])) : picked
    callbacks.onSetPackIds?.(next)
    // 防止 pointerup 之后产生点击选中
    if (picked.length > 0) e.stopPropagation()
  }

  // 拖拽跟随浮标上的标题（抓手所在步骤）
  const dragPrimaryName = useMemo(() => {
    if (!draggedStepIds.length) return ''
    return findStepInTree(workflow.steps, draggedStepIds[0])?.name || '步骤'
  }, [draggedStepIds, workflow.steps])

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
                onChange={(e) => {
                  setSearchQuery(e.target.value)
                  setActiveMatchIdx(0)
                }}
                onKeyDown={(e) => {
                  if (e.key === 'Escape') {
                    e.preventDefault()
                    e.stopPropagation()
                    e.nativeEvent.stopImmediatePropagation()
                    setSearchQuery('')
                    setActiveMatchIdx(0)
                    e.currentTarget.blur()
                    return
                  }
                  if (e.key === 'Enter' && matchCount > 0) {
                    e.preventDefault()
                    const dir = e.shiftKey ? -1 : 1
                    setActiveMatchIdx((prev) => (prev + dir + matchCount) % matchCount)
                  }
                }}
                placeholder="筛选步骤 / 变量..."
                title="Enter 下一个命中 · Shift+Enter 上一个 · Esc 退出搜索"
                className="w-full h-7 pl-8 pr-6 rounded-lg bg-[#f4f5f8] border border-transparent focus:border-[#2563eb]/45 focus:bg-white text-[11.5px] text-[#18181b] placeholder:text-[#94a3b8] focus:outline-none focus:ring-2 focus:ring-[#2563eb]/12 transition"
              />
              {searchQuery && (
                <button
                  type="button"
                  onClick={() => {
                    setSearchQuery('')
                    setActiveMatchIdx(0)
                  }}
                  className="absolute right-1.5 top-1/2 -translate-y-1/2 p-0.5 rounded text-[#94a3b8] hover:text-[#18181b]"
                >
                  <X className="w-3 h-3" />
                </button>
              )}
            </div>

            {searchQuery && (
              <span
                className="text-[10.5px] font-mono text-[#b45309] bg-[#fffbeb] border border-[#fde68a] px-1.5 py-0.5 rounded whitespace-nowrap shrink-0"
                title="Enter 下一个 / Shift+Enter 上一个"
              >
                {matchCount > 0 ? `${activeMatchIdx + 1}/${matchCount}` : 0} 命中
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
          className={cn(
            'relative flex-1 overflow-y-auto px-4 sm:px-6 py-5 af-flow-canvas-grid',
            packMode && !dragging && 'cursor-crosshair',
            (marqueeActive || dragging) && 'select-none'
          )}
          onPointerDown={handleCanvasPointerDown}
          onPointerMove={handleCanvasPointerMove}
          onPointerUp={handleCanvasPointerUp}
          onPointerCancel={handleCanvasPointerUp}
          onScroll={() => {
            // 框选期间滚动（滚轮或自动滚动）时按内容坐标系重算选框
            if (marqueeAnchorRef.current) syncMarqueeBox()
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
                      searchActiveStepId={activeMatchId}
                      packMode={packMode}
                      packIds={packIds}
                      dragging={dragging}
                      draggedStepIds={dimmedStepIds}
                      setHoveredSelfId={setHoveredSelfId}
                      callbacks={fullCallbacks}
                    />
                  )
                }

                if (row.kind === 'branch_header') {
                  const laneKey = `${row.parentStep.id}:${row.branch}`
                  const isLaneDrop = !row.isDashed && dropTarget?.laneKey === laneKey
                  const isDimmed = dimmedStepIds.includes(row.parentStep.id)
                  return (
                    <div
                      key={row.key}
                      className={cn(
                        'flex items-center h-7 select-none',
                        isDimmed && 'opacity-40 saturate-50'
                      )}
                      data-drop-lane={!row.isDashed ? laneKey : undefined}
                      data-drop-parent={!row.isDashed ? row.parentStep.id : undefined}
                      data-drop-branch={!row.isDashed ? row.branch : undefined}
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
                  const isDimmed = dimmedStepIds.includes(row.parentStep.id)
                  return (
                    <div
                      key={row.key}
                      className={cn('flex items-stretch', isDimmed && 'opacity-40 saturate-50')}
                      data-drop-lane={!row.isDashed ? laneKey : undefined}
                      data-drop-parent={!row.isDashed ? row.parentStep.id : undefined}
                      data-drop-branch={!row.isDashed ? row.branch : undefined}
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
                  <div
                    key={row.key}
                    className={cn(
                      'flex items-center h-7 select-none',
                      dimmedStepIds.includes(row.parentStep.id) && 'opacity-40 saturate-50'
                    )}
                  >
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
              <div className="flex items-center pt-2 pb-10" data-drop-end="1">
                <div className="shrink-0" style={{ width: FLOW_GUTTER_W }} />
                <div className="relative shrink-0 h-9" style={{ width: rootRailIndent }}>
                  <svg className="w-full h-full overflow-visible" aria-hidden="true">
                    <line x1={getRailX(0)} y1="-8" x2={getRailX(0)} y2="50%" stroke="#cbd5e1" strokeWidth={1.75} />
                    <circle cx={getRailX(0)} cy={18} r={4} fill="#ffffff" stroke="#cbd5e1" strokeWidth={2} />
                  </svg>
                </div>

                <div className="flex-1 flex items-center gap-1.5 flex-wrap" data-drop-body>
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

          {/* 统一插入指示线：单选/多选同一套，位置来自几何槽位（内容坐标系，随滚动稳定） */}
          {dropTarget && !dropTarget.laneKey && (
            <div
              className="pointer-events-none absolute z-30 flex items-center"
              style={{ top: dropTarget.y - 1, left: dropTarget.left, width: dropTarget.width }}
            >
              <span className="w-2 h-2 rounded-full bg-[#2563eb] ring-2 ring-white -ml-1 shrink-0" />
              <span className="flex-1 h-[2px] rounded-full bg-[#2563eb] shadow-[0_0_0_1px_rgba(37,99,235,0.18)]" />
            </div>
          )}

          {/* 框选矩形（仅多选编排模式）：内容坐标系，随滚动与内容同步位移；rAF 直接改样式不触发重渲染 */}
          {marqueeActive && marqueeBoxRef.current && (
            <div
              ref={marqueeElRef}
              className="pointer-events-none absolute z-30 rounded-md border border-[#2563eb]/70 bg-[#2563eb]/10"
              style={{
                left: Math.min(marqueeBoxRef.current.x0, marqueeBoxRef.current.x1),
                top: Math.min(marqueeBoxRef.current.y0, marqueeBoxRef.current.y1),
                width: Math.abs(marqueeBoxRef.current.x1 - marqueeBoxRef.current.x0),
                height: Math.abs(marqueeBoxRef.current.y1 - marqueeBoxRef.current.y0),
              }}
            />
          )}
        </div>
      </div>

      {/* 跟随指针的轻量拖拽浮标：浅色卡片 + 多选堆叠层（rAF 直接改 transform，不触发重渲染） */}
      {dragging && (
        <div
          ref={ghostRef}
          className="pointer-events-none fixed left-0 top-0 z-50 will-change-transform"
          style={{
            transform: `translate3d(${Math.round(pointerRef.current.x + 14)}px, ${Math.round(
              pointerRef.current.y + 12
            )}px, 0)`,
          }}
        >
          <div className="relative">
            {draggedStepIds.length > 2 && (
              <span className="absolute left-0 top-0 h-8 w-full translate-x-[6px] translate-y-[6px] rounded-lg bg-white/70 border border-[#e6e8ef]" />
            )}
            {draggedStepIds.length > 1 && (
              <span className="absolute left-0 top-0 h-8 w-full translate-x-[3px] translate-y-[3px] rounded-lg bg-white/90 border border-[#e2e5ee]" />
            )}
            <div className="relative inline-flex items-center gap-1.5 h-8 px-2.5 rounded-lg bg-white border border-[#dfe3ec] shadow-[0_12px_28px_-14px_rgba(15,23,42,0.35)]">
              <GripVertical className="w-3.5 h-3.5 text-[#94a3b8] shrink-0" />
              <span className="max-w-[220px] truncate text-[11.5px] font-medium text-[#18181b]">
                {dragPrimaryName}
              </span>
              {draggedStepIds.length > 1 && (
                <span className="ml-0.5 inline-flex items-center justify-center min-w-[18px] h-[18px] px-1 rounded-full bg-[#f4f5f8] border border-[#e6e8ef] font-mono text-[10px] font-semibold text-[#52525b] leading-none shrink-0">
                  {draggedStepIds.length}
                </span>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
