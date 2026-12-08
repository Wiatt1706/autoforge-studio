import type { WorkflowStep } from '../../types'
import { getStepPresentation } from '../../constants/actions'

export type BranchKey = 'children' | 'else_children'

export interface StepLocation {
  parentId: string | null
  branch: BranchKey | null
  index: number
}

export interface FlowMetrics {
  total: number
  actions: number
  containers: number
  waits: number
  aux: number
  breakpoints: number
  disabled: number
}

export interface CodeStepRange {
  stepId: string
  headerLine: number
  startLine: number
  endLine: number
  indent: number
  seq: number
  hasBreakpoint: boolean
  isDisabled: boolean
  title: string
}

/** Matches `# [1] [断点] [已禁用] 名称  @af:step_xxx` emitted by backend code_sync.py */
export const STEP_HEADER_RE = /^(\s*)#\s*\[(\d+)\]\s*((?:\[(?:断点|已禁用)\]\s*)*)(.*?)\s+@af:([A-Za-z0-9_-]+)\s*$/

export function makeStepId(): string {
  return `step_${Math.random().toString(36).slice(2, 10)}`
}

export function cloneStepDeep(step: WorkflowStep, renameRoot = false): WorkflowStep {
  const cloned: WorkflowStep = JSON.parse(JSON.stringify(step))
  const assignFreshIds = (node: WorkflowStep, isRoot: boolean): WorkflowStep => ({
    ...node,
    id: makeStepId(),
    name: isRoot && renameRoot ? `${node.name} (副本)` : node.name,
    children: (node.children || []).map((c) => assignFreshIds(c, false)),
    else_children: (node.else_children || []).map((c) => assignFreshIds(c, false)),
  })
  return assignFreshIds(cloned, true)
}

export function updateStepInTree(
  steps: WorkflowStep[],
  targetId: string,
  updater: (s: WorkflowStep) => WorkflowStep
): WorkflowStep[] {
  return steps.map((s) => {
    if (s.id === targetId) return updater(s)
    return {
      ...s,
      children: s.children?.length ? updateStepInTree(s.children, targetId, updater) : [],
      else_children: s.else_children?.length ? updateStepInTree(s.else_children, targetId, updater) : [],
    }
  })
}

export function deleteStepInTree(steps: WorkflowStep[], targetId: string): WorkflowStep[] {
  return steps
    .filter((s) => s.id !== targetId)
    .map((s) => ({
      ...s,
      children: s.children?.length ? deleteStepInTree(s.children, targetId) : [],
      else_children: s.else_children?.length ? deleteStepInTree(s.else_children, targetId) : [],
    }))
}

export function deleteManyStepsInTree(steps: WorkflowStep[], idSet: Set<string>): WorkflowStep[] {
  return steps
    .filter((s) => !idSet.has(s.id))
    .map((s) => ({
      ...s,
      children: s.children?.length ? deleteManyStepsInTree(s.children, idSet) : [],
      else_children: s.else_children?.length ? deleteManyStepsInTree(s.else_children, idSet) : [],
    }))
}

export function findStepInTree(steps: WorkflowStep[], targetId: string): WorkflowStep | null {
  for (const s of steps) {
    if (s.id === targetId) return s
    if (s.children?.length) {
      const c1 = findStepInTree(s.children, targetId)
      if (c1) return c1
    }
    if (s.else_children?.length) {
      const c2 = findStepInTree(s.else_children, targetId)
      if (c2) return c2
    }
  }
  return null
}

export function findStepLocation(
  steps: WorkflowStep[],
  targetId: string,
  parentId: string | null = null,
  branch: BranchKey | null = null
): StepLocation | null {
  for (let i = 0; i < steps.length; i++) {
    const s = steps[i]
    if (s.id === targetId) return { parentId, branch, index: i }
    if (s.children?.length) {
      const loc = findStepLocation(s.children, targetId, s.id, 'children')
      if (loc) return loc
    }
    if (s.else_children?.length) {
      const loc = findStepLocation(s.else_children, targetId, s.id, 'else_children')
      if (loc) return loc
    }
  }
  return null
}

export interface BreadcrumbItem {
  step: WorkflowStep
  branchFromParent?: BranchKey | null
}

export function findStepBreadcrumb(
  steps: WorkflowStep[],
  targetId: string,
  branchFromParent: BranchKey | null = null
): BreadcrumbItem[] | null {
  for (const s of steps) {
    if (s.id === targetId) return [{ step: s, branchFromParent }]
    if (s.children?.length) {
      const sub = findStepBreadcrumb(s.children, targetId, 'children')
      if (sub) return [{ step: s, branchFromParent }, ...sub]
    }
    if (s.else_children?.length) {
      const sub = findStepBreadcrumb(s.else_children, targetId, 'else_children')
      if (sub) return [{ step: s, branchFromParent }, ...sub]
    }
  }
  return null
}

export function isDescendantOf(steps: WorkflowStep[], ancestorId: string, candidateId: string): boolean {
  if (ancestorId === candidateId) return true
  const ancestor = findStepInTree(steps, ancestorId)
  if (!ancestor) return false
  return !!findStepInTree([...(ancestor.children || []), ...(ancestor.else_children || [])], candidateId)
}

export function addChildStepInTree(
  steps: WorkflowStep[],
  parentId: string,
  branch: BranchKey,
  newStep: WorkflowStep,
  index?: number
): WorkflowStep[] {
  return steps.map((s) => {
    if (s.id === parentId) {
      const list = [...(s[branch] || [])]
      if (index !== undefined && index >= 0 && index <= list.length) {
        list.splice(index, 0, newStep)
      } else {
        list.push(newStep)
      }
      return { ...s, [branch]: list }
    }
    return {
      ...s,
      children: s.children?.length ? addChildStepInTree(s.children, parentId, branch, newStep, index) : [],
      else_children: s.else_children?.length ? addChildStepInTree(s.else_children, parentId, branch, newStep, index) : [],
    }
  })
}

export function insertStepAtLocation(
  steps: WorkflowStep[],
  parentId: string | null,
  branch: BranchKey | null,
  newStep: WorkflowStep,
  index?: number
): WorkflowStep[] {
  if (!parentId || !branch) {
    const arr = [...steps]
    if (index !== undefined && index >= 0 && index <= arr.length) {
      arr.splice(index, 0, newStep)
    } else {
      arr.push(newStep)
    }
    return arr
  }
  return addChildStepInTree(steps, parentId, branch, newStep, index)
}

/**
 * Unified tree drag-and-drop relocation: moves `draggedId` to `(targetParentId, targetBranch, targetIndex)`.
 * Safely rejects drops onto self or own descendants, and adjusts index when moving within the same list.
 */
export function moveStepToLocation(
  steps: WorkflowStep[],
  draggedId: string,
  targetParentId: string | null,
  targetBranch: BranchKey | null,
  targetIndex: number
): WorkflowStep[] {
  if (targetParentId && isDescendantOf(steps, draggedId, targetParentId)) {
    return steps
  }
  const sourceLoc = findStepLocation(steps, draggedId)
  const draggedStep = findStepInTree(steps, draggedId)
  if (!sourceLoc || !draggedStep) return steps

  const sameList = sourceLoc.parentId === targetParentId && sourceLoc.branch === targetBranch
  let insertIdx = targetIndex
  if (sameList) {
    if (sourceLoc.index === targetIndex || sourceLoc.index + 1 === targetIndex) {
      return steps
    }
    if (sourceLoc.index < targetIndex) {
      insertIdx = targetIndex - 1
    }
  }

  const withoutDragged = deleteStepInTree(steps, draggedId)
  return insertStepAtLocation(withoutDragged, targetParentId, targetBranch, draggedStep, insertIdx)
}

export function moveStepRelative(steps: WorkflowStep[], targetId: string, dir: -1 | 1): WorkflowStep[] {
  const loc = findStepLocation(steps, targetId)
  if (!loc) return steps
  const list =
    !loc.parentId || !loc.branch
      ? steps
      : findStepInTree(steps, loc.parentId)?.[loc.branch] || []
  const next = loc.index + dir
  if (next < 0 || next >= list.length) return steps

  const reorder = (arr: WorkflowStep[]) => {
    const copy = [...arr]
    const [item] = copy.splice(loc.index, 1)
    copy.splice(next, 0, item)
    return copy
  }

  if (!loc.parentId || !loc.branch) return reorder(steps)
  return updateStepInTree(steps, loc.parentId, (s) => ({
    ...s,
    [loc.branch!]: reorder(s[loc.branch!] || []),
  }))
}

export function duplicateStepInTree(steps: WorkflowStep[], targetId: string): { steps: WorkflowStep[]; newId: string } | null {
  const loc = findStepLocation(steps, targetId)
  const found = findStepInTree(steps, targetId)
  if (!loc || !found) return null
  const cloned = cloneStepDeep(found, true)
  const nextSteps = insertStepAtLocation(steps, loc.parentId, loc.branch, cloned, loc.index + 1)
  return { steps: nextSteps, newId: cloned.id }
}

export function countAllSteps(steps: WorkflowStep[]): number {
  let total = 0
  for (const s of steps) {
    total += 1
    if (s.children?.length) total += countAllSteps(s.children)
    if (s.else_children?.length) total += countAllSteps(s.else_children)
  }
  return total
}

export function collectFlowMetrics(steps: WorkflowStep[]): FlowMetrics {
  const m: FlowMetrics = {
    total: 0,
    actions: 0,
    containers: 0,
    waits: 0,
    aux: 0,
    breakpoints: 0,
    disabled: 0,
  }
  const walk = (list: WorkflowStep[]) => {
    for (const s of list) {
      m.total += 1
      const tier = getStepPresentation(s.type)
      if (tier === 'action') m.actions += 1
      else if (tier === 'container') m.containers += 1
      else if (tier === 'connector') m.waits += 1
      else m.aux += 1
      if (s.breakpoint) m.breakpoints += 1
      if (!s.enabled) m.disabled += 1
      if (s.children?.length) walk(s.children)
      if (s.else_children?.length) walk(s.else_children)
    }
  }
  walk(steps)
  return m
}

export function collectContainerIds(steps: WorkflowStep[]): string[] {
  const out: string[] = []
  const walk = (list: WorkflowStep[]) => {
    for (const s of list) {
      if (getStepPresentation(s.type) === 'container') out.push(s.id)
      if (s.children?.length) walk(s.children)
      if (s.else_children?.length) walk(s.else_children)
    }
  }
  walk(steps)
  return out
}

export function flattenVisibleStepIds(
  steps: WorkflowStep[],
  collapsedIds: Set<string>,
  hideWaits: boolean
): string[] {
  const out: string[] = []
  const walk = (list: WorkflowStep[]) => {
    for (const s of list) {
      const tier = getStepPresentation(s.type)
      if (hideWaits && tier === 'connector') continue
      out.push(s.id)
      if (tier === 'container' && !collapsedIds.has(s.id)) {
        if (s.children?.length) walk(s.children)
        if (s.else_children?.length) walk(s.else_children)
      }
    }
  }
  walk(steps)
  return out
}

export function stepMatchesQuery(step: WorkflowStep, query: string): boolean {
  const q = query.trim().toLowerCase()
  if (!q) return true
  if (step.name.toLowerCase().includes(q)) return true
  if (step.type.toLowerCase().includes(q)) return true
  if (step.comment && step.comment.toLowerCase().includes(q)) return true
  const paramsStr = JSON.stringify(step.params || {}).toLowerCase()
  if (paramsStr.includes(q)) return true
  return false
}

export function subtreeHasMatch(step: WorkflowStep, query: string): boolean {
  if (stepMatchesQuery(step, query)) return true
  if (step.children?.some((c) => subtreeHasMatch(c, query))) return true
  if (step.else_children?.some((c) => subtreeHasMatch(c, query))) return true
  return false
}

/**
 * Parses rendered AutoForge Python code into precise line ranges for every `@af:<step_id>` block.
 * Enables bidirectional Steps <-> Code cursor/selection/execution highlighting and scrolling.
 */
export function parseCodeStepRanges(code: string): Map<string, CodeStepRange> {
  const lines = code.split('\n')
  const headers: Array<{
    stepId: string
    lineIdx: number
    indent: number
    seq: number
    hasBreakpoint: boolean
    isDisabled: boolean
    title: string
  }> = []

  for (let i = 0; i < lines.length; i++) {
    const m = lines[i].match(STEP_HEADER_RE)
    if (!m) continue
    const indent = m[1].length
    const seq = Number(m[2])
    const flags = m[3] || ''
    const title = (m[4] || '').trim()
    const stepId = m[5]
    headers.push({
      stepId,
      lineIdx: i,
      indent,
      seq,
      hasBreakpoint: flags.includes('断点'),
      isDisabled: flags.includes('已禁用'),
      title,
    })
  }

  const map = new Map<string, CodeStepRange>()

  for (let h = 0; h < headers.length; h++) {
    const cur = headers[h]
    const startIdx = cur.lineIdx
    let endIdx = startIdx

    // Scan forward until another statement/header at indent <= cur.indent (allowing `else:` at same indent)
    let seenCodeAtIndent = false
    for (let j = startIdx + 1; j < lines.length; j++) {
      const raw = lines[j]
      const trimmed = raw.trim()
      if (!trimmed) {
        continue
      }
      const lineIndent = raw.length - raw.trimStart().length

      // Another step header at same or outer indentation terminates this block
      if (STEP_HEADER_RE.test(raw) && lineIndent <= cur.indent) {
        break
      }

      if (lineIndent < cur.indent) {
        break
      }

      if (lineIndent === cur.indent) {
        if (cur.isDisabled) {
          // Disabled step renders commented lines directly below header
          if (trimmed.startsWith('#')) {
            endIdx = j
            continue
          }
          break
        }
        if (trimmed.startsWith('else:') || trimmed.startsWith('elif ')) {
          endIdx = j
          continue
        }
        // First top-level statement belonging to this step (or multi-line statements before next blank/header)
        if (!seenCodeAtIndent) {
          seenCodeAtIndent = true
          endIdx = j
          continue
        }
        // If there was a blank line before this same-indent line and it's not part of a chained stmt,
        // check if another header didn't appear — keep contiguous lines belonging to this step (e.g. `python_script`).
        endIdx = j
        continue
      }

      // Deeper indentation belongs to this block (nested children / multiline body)
      endIdx = j
    }

    map.set(cur.stepId, {
      stepId: cur.stepId,
      headerLine: startIdx + 1,
      startLine: startIdx + 1,
      endLine: endIdx + 1,
      indent: cur.indent,
      seq: cur.seq,
      hasBreakpoint: cur.hasBreakpoint,
      isDisabled: cur.isDisabled,
      title: cur.title,
    })
  }

  return map
}

/**
 * Given a 1-based cursor line in Monaco, returns the innermost (deepest) owning `CodeStepRange`.
 */
export function findStepAtCodeLine(ranges: Map<string, CodeStepRange>, lineNumber: number): CodeStepRange | null {
  let best: CodeStepRange | null = null
  for (const r of ranges.values()) {
    if (lineNumber >= r.startLine && lineNumber <= r.endLine) {
      if (
        !best ||
        r.indent > best.indent ||
        (r.indent === best.indent && r.endLine - r.startLine < best.endLine - best.startLine)
      ) {
        best = r
      }
    }
  }
  return best
}
