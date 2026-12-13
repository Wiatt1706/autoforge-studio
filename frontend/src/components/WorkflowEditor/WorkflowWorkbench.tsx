import { WorkflowChecks } from './ScreenChecks'
import { ScanEye } from 'lucide-react'
import { t as tr } from '../../locale'
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  AlertTriangle,
  ArrowLeft,
  Blocks,
  BookOpenCheck,
  Bug,
  Check,
  CheckCircle2,
  ChevronRight,
  ChevronDown,
  CircleDot,
  Code2,
  Columns2,
  Copy,
  Download,
  Folder,
  FolderOpen,
  FolderPlus,
  GitBranch,
  Info,
  Layers,
  Loader2,
  PanelLeft,
  PanelLeftClose,
  PanelLeftOpen,
  PanelRight,
  Pause,
  Play,
  Plus,
  Power,
  Repeat,
  RotateCcw,
  Save,
  Search,
  Settings2,
  ShieldAlert,
  ShieldCheck,
  SlidersHorizontal,
  Square,
  Trash2,
  Upload,
  Webhook,
  X,
  XCircle,
  Zap,
} from 'lucide-react'
import { api } from '../../api/client'
import { createNewStep } from '../../constants/actions'
import type { ActiveRunInfo, StepExecState, Workflow, WorkflowDiagnosis, WorkflowInput, WorkflowOutput, WorkflowStep } from '../../types'
import { WorkflowAssistant } from './WorkflowAssistant'
import { ActionPickerPopover } from './ActionPickerPopover'
import { RunToolbar } from './RunToolbar'
import { StepFlowCanvas } from './StepFlowCanvas'
import {
  applyDraft,
  collectAllStepIds,
  countAllSteps,
  countWorkflowReferences,
  deleteManyStepsInTree,
  deleteStepInTree,
  duplicateStepInTree,
  findStepInTree,
  findStepBreadcrumb,
  findStepLocation,
  findCommonSelectionList,
  insertStepAtLocation,
  mapStepsInTree,
  moveStepRelative,
  moveStepsToLocation,
  moveStepToLocation,
  optimizeWaitSteps,
  updateStepInTree,
  type BranchKey,
} from './stepTree'
import { Button } from '../ui/button'
import { Badge } from '../ui/badge'
import { Popover, PopoverContent, PopoverTrigger } from '../ui/popover'
import { Switch } from '../ui/switch'
import { SimpleSelect } from '../ui/select'
import { Tooltip, TooltipContent, TooltipTrigger } from '../ui/tooltip'
import { cn } from '../../lib/utils'

const StepInspector = React.lazy(() => import('./StepInspector').then(m => ({ default: m.StepInspector })))

const ScriptModeEditor = React.lazy(() => import('./ScriptModeEditor').then(m => ({ default: m.ScriptModeEditor })))

interface Props {
  workflows: Workflow[]
  selectedId: string | null
  activeRun: ActiveRunInfo | null
  stepStates: Record<string, StepExecState>
  onClearRunStates?: () => void
  onOpenApprovals: () => void
  recorderTick: number
  onSelect: (id: string) => void
  onRefresh: () => Promise<void>
  onInspect: () => void
  onOpenBlueprints?: () => void
  onRunStarted: (runId: string) => void
  onNotify: (msg: string, level?: 'info' | 'success' | 'warn' | 'error') => void
}

type EditorViewMode = 'steps' | 'split' | 'code'

const MAX_HISTORY = 40

const FOLDERS_KEY = 'af.workflow.folders'
const FOLDER_MAP_KEY = 'af.workflow.folderMap'

function FolderChip({ label, active, onClick }: { label: string; active?: boolean; onClick: () => void }) {
  return (
    <button
      onClick={onClick}
      title={label}
      className={cn(
        'px-2 h-[22px] max-w-[116px] truncate rounded-md border text-[10.5px] transition',
        active
          ? 'bg-[#eff6ff] border-[#bfdbfe] text-[#1d4ed8] font-medium'
          : 'bg-white border-[#e5e7ef] text-[#475569] hover:border-[#cbd5e1] hover:bg-[#f8fafc]'
      )}
    >
      {label}
    </button>
  )
}

function readLocal<T>(key: string, fallback: T): T {
  try {
    const raw = localStorage.getItem(key)
    return raw ? (JSON.parse(raw) as T) : fallback
  } catch {
    return fallback
  }
}

export const WorkflowWorkbench: React.FC<Props> = ({
  workflows,
  selectedId,
  activeRun,
  stepStates,
  onOpenApprovals,
  onClearRunStates,
  recorderTick,
  onSelect,
  onRefresh,
  onInspect, onOpenBlueprints,
  onRunStarted,
  onNotify,
}) => {
  const [draft, setDraft] = useState<Workflow | null>(null)
  const [dirty, setDirty] = useState(false)
  const [saving, setSaving] = useState(false)
  // Auto-save: an edit tick restarts the debounce for every change (steps, params, code)
  const [editTick, setEditTick] = useState(0)
  const editVersion = useRef(0)
  editVersion.current = editTick
  const syncVersion = useRef(0)
  const [autoSavedAt, setAutoSavedAt] = useState<string>('')
  const [selectedStepId, setSelectedStepId] = useState<string | null>(null)
  const [wfSearch, setWfSearch] = useState('')
  /** Breadcrumb stack when drilling into a sub-workflow component via "进入编辑" */
  const [parentNavStack, setParentNavStack] = useState<Array<{ id: string; name: string }>>([])
  const [showLeftList, setShowLeftList] = useState(true)
  const [leftCollapsed, setLeftCollapsed] = useState(false)
  const [leftWidth, setLeftWidth] = useState(240)
  const [inspectorWidth, setInspectorWidth] = useState(378)
  // Workflow folders are a pure client-side organisation layer (no backend change needed)
  const [folders, setFolders] = useState<string[]>(() => readLocal< string[] >(FOLDERS_KEY, []))
  const [wfFolderMap, setWfFolderMap] = useState<Record<string, string>>(() =>
    readLocal<Record<string, string>>(FOLDER_MAP_KEY, {})
  )
  const [collapsedFolders, setCollapsedFolders] = useState<Set<string>>(() => new Set())
  const [folderPickerWfId, setFolderPickerWfId] = useState<string | null>(null)
  const [renamingFolder, setRenamingFolder] = useState<string | null>(null)
  const [dragOverFolder, setDragOverFolder] = useState<string | null>(null)
  const [mobileActions, setMobileActions] = useState(false)
  const [createMenuOpen, setCreateMenuOpen] = useState(false)
  const [showInspector, setShowInspector] = useState(() =>
    typeof window !== 'undefined' ? window.innerWidth >= 1280 : true
  )
  const [showSettings, setShowSettings] = useState(false)
  const [varsJsonText, setVarsJsonText] = useState('{}')
  const [copiedWebhook, setCopiedWebhook] = useState(false)
  const [diag, setDiag] = useState<WorkflowDiagnosis | null>(null)
  const [diagOpen, setDiagOpen] = useState(false)
  const [diagBusy, setDiagBusy] = useState(false)
  // 环境体检（反检测自检）忙碌态
  const [detectBusy, setDetectBusy] = useState(false)

  // Unified Steps <-> Split <-> Code single-entity synchronized view state
  const [viewMode, setViewMode] = useState<EditorViewMode>('steps')
  const [splitRatio, setSplitRatio] = useState(54) // % width for Steps canvas in Split mode
  const [codeText, setCodeText] = useState('')
  const [codeDirty, setCodeDirty] = useState(false)
  const [codeSyncError, setCodeSyncError] = useState<string | null>(null)
  const [codeSyncing, setCodeSyncing] = useState(false)
  const [hoveredFlowStepId, setHoveredFlowStepId] = useState<string | null>(null)
  const [hoveredCodeStepId, setHoveredCodeStepId] = useState<string | null>(null)
  const [codeFocusTick, setCodeFocusTick] = useState(0)
  const [collapsedIds, setCollapsedIds] = useState<Set<string>>(() => new Set())
  const [flowScrollTick, setFlowScrollTick] = useState(0)
  const [followRun, setFollowRun] = useState(true)

  const codeSyncTimerRef = useRef<any>(null)
  const stepsToCodeTimerRef = useRef<any>(null)
  const splitContainerRef = useRef<HTMLDivElement | null>(null)
  const draftRef = useRef<Workflow | null>(null)
  draftRef.current = draft
  const viewModeRef = useRef<EditorViewMode>(viewMode)
  viewModeRef.current = viewMode

  // Undo / Redo stacks for steps editing
  const [undoStack, setUndoStack] = useState<WorkflowStep[][]>([])
  const [redoStack, setRedoStack] = useState<WorkflowStep[][]>([])

  // Multi-select batch orchestration mode (pack into loop / IF / toggle / delete)
  const [packMode, setPackMode] = useState(false)
  const [packIds, setPackIds] = useState<string[]>([])
  const packIdSet = useMemo(() => new Set(packIds), [packIds])

  // 快捷键：Ctrl/⌘+A 全选 · Delete/Backspace 删除选中 · Esc 逐级退出（清选择 → 退多选 → 取消步骤激活）
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (document.querySelector('.settings-shell, .studio-drawer')) return
      const el = document.activeElement as HTMLElement | null
      const typing = !!el && (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA' || el.isContentEditable)
      if (typing) return
      // 弹层/对话框打开时交给它们自己处理 Esc
      const layerOpen = !!document.querySelector('[data-radix-popper-content-wrapper], [role="dialog"]')
      if (e.key === 'Escape' && !layerOpen) {
        if (packIds.length > 0) {
          e.preventDefault()
          setPackIds([])
          return
        }
        if (packMode) {
          e.preventDefault()
          setPackMode(false)
          setPackIds([])
          return
        }
        if (selectedStepId) {
          e.preventDefault()
          setSelectedStepId(null)
          setShowInspector(false)
        }
        return
      }
      if (packMode && (e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'a') {
        e.preventDefault()
        setPackIds(collectAllStepIds(draftRef.current?.steps || []))
        return
      }
      if (packIds.length > 0 && (e.key === 'Delete' || e.key === 'Backspace')) {
        e.preventDefault()
        handleBatchDelete()
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [packMode, packIds, selectedStepId])

  // High-fidelity Recorder state & options
  const [recording, setRecording] = useState(false)
  const [recPaused, setRecPaused] = useState(false)
  const [recSaveFailed, setRecSaveFailed] = useState(false)
  const [recCount, setRecCount] = useState(0)
  const [recLastStep, setRecLastStep] = useState('')
  const [recScope, setRecScope] = useState<{ branch: 'main' | 'then' | 'else' | 'loop'; step_id: string; label: string }>({
    branch: 'main',
    step_id: '',
    label: '主流程',
  })
  const [recLiveVars, setRecLiveVars] = useState<Record<string, string>>({})
  const [recOpts, setRecOpts] = useState({
    record_delays: true,
    min_delay_ms: 400,
    delay_mode: 'inline' as 'wait_step' | 'inline',
    auto_window_activate: true,
    use_relative_coords: false,
    capture_thumbnails: true,
  })

  const fileInputRef = useRef<HTMLInputElement | null>(null)
  const currentWf = workflows.find((w) => w.id === selectedId) || workflows[0] || null

  const renderCodeForSteps = useCallback(async (steps: WorkflowStep[]) => {
    const version = ++syncVersion.current
    clearTimeout(stepsToCodeTimerRef.current)
    try {
      setCodeSyncing(true)
      const res = await api.renderCode(steps)
      if (version !== syncVersion.current) return ''
      setCodeText(res.code)
      setCodeDirty(false)
      setCodeSyncError(null)
      return res.code
    } catch {
      return ''
    } finally {
      if (version === syncVersion.current) setCodeSyncing(false)
    }
  }, [])

  const scheduleCodeRefresh = useCallback(
    (steps: WorkflowStep[]) => {
      if (stepsToCodeTimerRef.current) clearTimeout(stepsToCodeTimerRef.current)
      if (viewModeRef.current !== 'split' && viewModeRef.current !== 'code') return
      stepsToCodeTimerRef.current = setTimeout(() => {
        renderCodeForSteps(steps)
      }, 180)
    },
    [renderCodeForSteps]
  )

  // Sync draft when switching workflow (auto-hydrating legacy script-only workflows into unified steps!)
  useEffect(() => {
    if (currentWf && (!draft || draft.id !== currentWf.id)) {
      ++syncVersion.current
      clearTimeout(codeSyncTimerRef.current)
      clearTimeout(stepsToCodeTimerRef.current)
      setCodeSyncing(false)
      setAutoSavedAt('')
      setCollapsedIds(new Set())
      const cloned: Workflow = JSON.parse(JSON.stringify(currentWf))
      setDraft(cloned)
      setVarsJsonText(JSON.stringify(cloned.variables || {}, null, 2))
      setDirty(false)
      setCodeDirty(false)
      setCodeSyncError(null)
      setSelectedStepId(cloned.steps?.[0]?.id || null)
      setDiag(null)
      setDiagOpen(false)
      setUndoStack([])
      setRedoStack([])
      setPackMode(false)
      setPackIds([])

      if ((!cloned.steps || cloned.steps.length === 0) && cloned.script_code?.trim()) {
        setCodeText(cloned.script_code)
        api
          .syncCode(cloned.script_code, [])
          .then((res) => {
            if (draftRef.current?.steps === cloned.steps && res.ok && res.steps.length) {
              setDraft((prev) => (prev && prev.id === cloned.id ? { ...prev, steps: res.steps } : prev))
              setSelectedStepId(res.steps[0]?.id || null)
            }
          })
          .catch(() => {})
      } else if (viewMode === 'code' || viewMode === 'split') {
        renderCodeForSteps(cloned.steps || [])
      } else {
        setCodeText(cloned.script_code || '')
      }
    }
  }, [currentWf?.id, workflows.length])

  // Reload fresh workflow directly from server after recorder finishes
  useEffect(() => {
    if (recorderTick > 0 && draft?.id) {
      api
        .getWorkflow(draft.id)
        .then(async (fresh) => {
          setDraft(fresh)
          setDirty(false)
          setCodeDirty(false)
          setCodeSyncError(null)
          if (fresh.steps?.length) setSelectedStepId(fresh.steps[fresh.steps.length - 1].id)
          if (viewModeRef.current === 'code' || viewModeRef.current === 'split') {
            await renderCodeForSteps(fresh.steps || [])
          } else {
            setCodeText(fresh.script_code || '')
          }
        })
        .catch(() => {})
    }
  }, [recorderTick, renderCodeForSteps])

  useEffect(() => {
    return () => {
      if (codeSyncTimerRef.current) clearTimeout(codeSyncTimerRef.current)
      if (stepsToCodeTimerRef.current) clearTimeout(stepsToCodeTimerRef.current)
    }
  }, [])

  // Poll recorder live status
  useEffect(() => {
    let disposed = false
    let pending = false
    const syncRec = async () => {
      if (pending) return
      pending = true
      try {
        const st = await api.recorderStatus()
        if (disposed) return
        setRecording(!!st.recording)
        setRecPaused(!!st.paused)
        setRecSaveFailed(!!st.save_failed)
        setRecCount(st.step_count || 0)
        setRecLastStep(st.last_step || '')
        setRecLiveVars(st.live_vars || {})
        if (st.active_scope) {
          setRecScope({
            branch: st.active_scope.branch || 'main',
            step_id: st.active_scope.step_id || '',
            label: st.active_scope.label || '主流程',
          })
        } else {
          setRecScope({ branch: 'main', step_id: '', label: '主流程' })
        }
      } catch {
        // Keep the last confirmed status during a transient disconnect.
      } finally {
        pending = false
      }
    }
    syncRec()
    const timer = recording ? setInterval(syncRec, 450) : undefined
    return () => {
      disposed = true
      clearInterval(timer)
    }
  }, [recording, recorderTick])

  const patchDraft = useCallback((patch: Partial<Workflow>) => {
    setDraft((prev) => (prev ? { ...prev, ...patch } : prev))
    setDirty(true)
    setEditTick((t) => t + 1)
  }, [])

  /** Commit a steps tree mutation with undo history + live code refresh in Split/Code views */
  const commitSteps = useCallback(
    (nextSteps: WorkflowStep[], opts?: { pushHistory?: boolean; immediateCode?: boolean }) => {
      const cur = draftRef.current
      if (!cur) return
      if (cur.steps === nextSteps) return
      ++syncVersion.current
      clearTimeout(codeSyncTimerRef.current)
      clearTimeout(stepsToCodeTimerRef.current)
      setRedoStack([])
      if (opts?.pushHistory !== false) {
        const snapshot = cur.steps
        setUndoStack((prev) => [...prev.slice(-(MAX_HISTORY - 1)), snapshot])
      }
      setDraft((prev) => (prev ? { ...prev, steps: nextSteps } : prev))
      setDirty(true)
      setEditTick((t) => t + 1)
      if (opts?.immediateCode) {
        if (viewModeRef.current === 'split' || viewModeRef.current === 'code') {
          renderCodeForSteps(nextSteps)
        }
      } else {
        scheduleCodeRefresh(nextSteps)
      }
    },
    [renderCodeForSteps, scheduleCodeRefresh]
  )

  const handleUndo = useCallback(() => {
    const cur = draftRef.current
    if (!cur || undoStack.length === 0) return
    const previous = undoStack[undoStack.length - 1]
    setUndoStack((prev) => prev.slice(0, -1))
    setRedoStack((prev) => [...prev, cur.steps])
    setDraft((prev) => (prev ? { ...prev, steps: previous } : prev))
    setDirty(true)
    setSelectedStepId(id => id && findStepInTree(previous, id) ? id : null)
    setEditTick(t => t + 1)
    scheduleCodeRefresh(previous)
    onNotify('已撤销上一步流程修改', 'info')
  }, [undoStack, scheduleCodeRefresh, onNotify])

  const handleRedo = useCallback(() => {
    const cur = draftRef.current
    if (!cur || redoStack.length === 0) return
    const restored = redoStack[redoStack.length - 1]
    setRedoStack((prev) => prev.slice(0, -1))
    setUndoStack((prev) => [...prev, cur.steps])
    setDraft((prev) => (prev ? { ...prev, steps: restored } : prev))
    setDirty(true)
    setSelectedStepId(id => id && findStepInTree(restored, id) ? id : null)
    setEditTick(t => t + 1)
    scheduleCodeRefresh(restored)
    onNotify('已重做流程修改', 'info')
  }, [redoStack, scheduleCodeRefresh, onNotify])

  /** Synchronize edits in Code/Split view back into `draft.steps` cleanly before view switch / save / run / diagnose. */
  const syncCodeIntoDraft = async (formatCode = false): Promise<Workflow | null> => {
    const cur = draftRef.current
    if (!cur) return null
    if (viewMode === 'steps') return cur
    if (!codeDirty && !codeSyncError && !formatCode) return cur
    clearTimeout(codeSyncTimerRef.current)
    const version = ++syncVersion.current
    setCodeSyncing(true)
    try {
      const res = await api.syncCode(codeText, cur.steps)
      if (version !== syncVersion.current || draftRef.current !== cur) return null
      if (!res.ok) {
        setCodeSyncError(res.error || 'Python 语法错误')
        onNotify(res.error || '代码存在语法错误，请修正后再继续', 'error')
        return null
      }
      const nextDraft: Workflow = { ...cur, mode: 'steps', steps: res.steps, script_code: codeText }
      if (formatCode) {
        const rendered = await api.renderCode(res.steps)
        if (version !== syncVersion.current || draftRef.current !== cur) return null
        nextDraft.script_code = rendered.code
        setCodeText(rendered.code)
      }
      setDraft(nextDraft)
      setCodeDirty(false)
      setCodeSyncError(null)
      return nextDraft
    } catch (e: any) {
      onNotify(`代码同步失败: ${e.message}`, 'error')
      return null
    } finally {
      setCodeSyncing(false)
    }
  }

  const handleSwitchView = async (target: EditorViewMode) => {
    if (!draft || target === viewMode) return
    if (codeSyncTimerRef.current) {
      clearTimeout(codeSyncTimerRef.current)
      codeSyncTimerRef.current = null
    }
    if (stepsToCodeTimerRef.current) {
      clearTimeout(stepsToCodeTimerRef.current)
      stepsToCodeTimerRef.current = null
    }

    if (viewMode === 'steps') {
      // Steps → Split or Code: render latest steps to Python
      await renderCodeForSteps(draft.steps)
      if (target === 'split') {
        setShowInspector(false)
      }
      setViewMode(target)
      if (selectedStepId) {
        setTimeout(() => setCodeFocusTick((t) => t + 1), 60)
      }
    } else if (target === 'steps') {
      // Split/Code → Steps: sync any pending code changes first
      const synced = await syncCodeIntoDraft(false)
      if (!synced) return
      setViewMode('steps')
      if (!selectedStepId && synced.steps.length) {
        setSelectedStepId(synced.steps[0].id)
      }
    } else {
      // Split <-> Code: sync pending code if needed, keep code buffer hot
      if (codeDirty) {
        const synced = await syncCodeIntoDraft(false)
        if (!synced) return
      } else if (!codeText.trim() && draft.steps.length) {
        await renderCodeForSteps(draft.steps)
      }
      if (target === 'split') setShowInspector(false)
      setViewMode(target)
      if (selectedStepId) {
        setTimeout(() => setCodeFocusTick((t) => t + 1), 60)
      }
    }
  }

  const handleCodeChange = (nextCode: string) => {
    clearTimeout(stepsToCodeTimerRef.current)
    const version = ++syncVersion.current
    setCodeText(nextCode)
    setCodeDirty(true)
    setDirty(true)
    setEditTick((t) => t + 1)
    if (codeSyncTimerRef.current) clearTimeout(codeSyncTimerRef.current)
    codeSyncTimerRef.current = setTimeout(async () => {
      const cur = draftRef.current
      if (!cur) return
      setCodeSyncing(true)
      try {
        const res = await api.syncCode(nextCode, cur.steps)
        if (version !== syncVersion.current || draftRef.current?.steps !== cur.steps) return
        if (res.ok) {
          setDraft((prev) => (prev && prev.id === cur.id ? { ...prev, steps: res.steps, script_code: nextCode } : prev))
          setCodeDirty(false)
          setCodeSyncError(null)
        } else {
          setCodeSyncError(res.error || 'Python 语法错误')
        }
      } catch {
        // ignore transient typing errors
      } finally {
        setCodeSyncing(false)
      }
    }, 450)
  }

  /** Jump straight to a step's exact code block (auto-opens Split view if in Steps-only mode!) */
  const handleOpenCodeForStep = useCallback(
    async (stepId: string) => {
      const cur = draftRef.current
      if (!cur) return
      setSelectedStepId(stepId)
      if (viewModeRef.current === 'steps') {
        await renderCodeForSteps(cur.steps)
        setShowInspector(false)
        setViewMode('split')
        setTimeout(() => setCodeFocusTick((t) => t + 1), 90)
      } else {
        setCodeFocusTick((t) => t + 1)
      }
    },
    [renderCodeForSteps]
  )

  // Ctrl+S shortcut
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (document.querySelector('.settings-shell, .studio-drawer')) return
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
        e.preventDefault()
        if (draft) handleSave()
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [draft, dirty, varsJsonText, viewMode, codeText, codeDirty, codeSyncError])

  const runDiagnosis = async () => {
    if (!draft) return
    const target = await syncCodeIntoDraft(false)
    if (!target) return
    setDiagBusy(true)
    try {
      const res = await api.diagnoseDraft({ ...target, mode: 'steps' }, target.id)
      setDiag(res)
      setDiagOpen(true)
      if (res.summary.errors === 0 && res.summary.warnings === 0) {
        onNotify(`体检通过（${res.score} 分 · ${res.lane_label}）`, 'success')
      } else {
        onNotify(
          `体检发现 ${res.summary.errors} 个错误、${res.summary.warnings} 个警告，点击下方列表即可定位`,
          res.summary.errors > 0 ? 'error' : 'warn'
        )
      }
    } catch (e: any) {
      onNotify(`诊断失败: ${e.message}`, 'error')
    } finally {
      setDiagBusy(false)
    }
  }

  const handleSave = async (opts?: { silent?: boolean }): Promise<Workflow | null> => {
    if (!draft) return null
    setSaving(true)
    try {
      const synced = await syncCodeIntoDraft(false)
      if (!synced) return null

      let parsedVars = synced.variables
      try {
        parsedVars = JSON.parse(varsJsonText || '{}')
      } catch {
        onNotify('流程变量 JSON 格式有误，已保留上次有效变量', 'warn')
      }
      // Empty script_code asks the server to render in the same save request.
      const latestCode = viewMode === 'steps' ? '' : codeText
      const saved = await api.updateWorkflow(synced.id, {
        name: synced.name,
        description: synced.description,
        category: synced.category,
        tags: synced.tags,
        mode: 'steps',
        steps: synced.steps,
        script_code: latestCode,
        variables: parsedVars,
        inputs: synced.inputs || [],
        outputs: synced.outputs || [],
        settings: synced.settings,
        hotkey: synced.hotkey || null,
      })
      if (draftRef.current?.id !== synced.id || editVersion.current !== editTick) return null
      if (viewModeRef.current === 'steps') setCodeText(saved.script_code)
      setDraft({ ...saved, steps: synced.steps })
      setDirty(false)
      setCodeDirty(false)
      setCodeSyncError(null)
      setAutoSavedAt(
        new Date().toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit', hour12: false })
      )
      await onRefresh()
      if (!opts?.silent) onNotify(`已保存「${saved.name}」`, 'success')
      return saved
    } catch (e: any) {
      onNotify(`保存失败: ${e.message}`, 'error')
      return null
    } finally {
      setSaving(false)
    }
  }

  // Latest save fn for the debounced auto-save (avoids re-arming on every render)
  const handleSaveRef = useRef(handleSave)
  useEffect(() => {
    handleSaveRef.current = handleSave
  })

  // Auto-save: debounce ~1.2s after the last edit, skip while saving/recording or on code syntax errors
  useEffect(() => {
    if (!draft || saving || recording) return
    if (!dirty && !codeDirty) return
    if (codeSyncError) return
    const timer = window.setTimeout(() => {
      void handleSaveRef.current({ silent: true })
    }, 1200)
    return () => window.clearTimeout(timer)
  }, [editTick, dirty, codeDirty, codeSyncError, draft?.id, saving, recording])

  const launchRun = async (opts: {
    debug_mode?: boolean
    pause_on_error?: boolean
    start_from_step_id?: string
    stop_after_step_id?: string
    then_record?: boolean
  }) => {
    if (!draft) return
    const target = dirty || codeDirty ? await handleSave() : draft
    if (!target) return
    try {
      const res = await api.runWorkflow(target.id, {
        ...opts,
        record_options: opts.then_record ? recOpts : undefined,
      })
      onRunStarted(res.run_id)
      if (opts.then_record) {
        onNotify('正在自动复现前置步骤，完成后将无缝进入后续追加录制（按 ESC 结束）', 'info')
      } else if (opts.debug_mode) {
        onNotify('已进入断点调试模式：遇断点或报错将冻结现场，修改保存后可原地重试', 'info')
      } else {
        onNotify(`已启动执行「${target.name}」（按 F12 急停）`, 'info')
      }
    } catch (e: any) {
      onNotify(`启动失败: ${e.message}`, 'error')
    }
  }

  const handleCreateWorkflow = async (asComponent = false): Promise<Workflow | null> => {
    try {
      const compCount = workflows.filter((w) => w.category === '组件流程').length
      const created = await api.createWorkflow({
        name: asComponent ? `组件 ${compCount + 1}` : `新建流程 ${workflows.length + 1}`,
        description: asComponent
          ? '可复用积木组件流程，可在任意主流程中通过「调用子流程」嵌套组合'
          : '支持可视化步骤流与 Python 代码双向同体编排',
        category: asComponent ? '组件流程' : '自定义',
        tags: asComponent ? ['组件'] : [],
        mode: 'steps',
        steps: [],
        script_code: '',
      })
      await onRefresh()
      onSelect(created.id)
      setDraft(created)
      setVarsJsonText('{}')
      setDirty(false)
      setCodeDirty(false)
      setCodeSyncError(null)
      setSelectedStepId(null)
      setUndoStack([])
      setRedoStack([])
      if (viewMode === 'code' || viewMode === 'split') {
        await renderCodeForSteps([])
      } else {
        setCodeText('')
      }
      onNotify(`已创建${asComponent ? '组件流程' : ''}「${created.name}」`, 'success')
      return created
    } catch (e: any) {
      onNotify(e.message, 'error')
      return null
    }
  }

  /** Drill down into a referenced sub-workflow component (auto-saves pending changes if dirty) */
  const handleOpenSubWorkflow = useCallback(
    async (subWorkflowId: string) => {
      const cur = draftRef.current
      if (!subWorkflowId || (cur && subWorkflowId === cur.id)) return
      if (cur && (dirty || codeDirty)) {
        const saved = await handleSave()
        if (!saved) return
      }
      if (cur) {
        setParentNavStack((prev) => [...prev.filter((p) => p.id !== cur.id), { id: cur.id, name: cur.name }])
      }
      onSelect(subWorkflowId)
    },
    [dirty, codeDirty, onSelect]
  )

  /** Create a fresh component sub-workflow and bind it directly to a `call_workflow` step */
  const handleCreateAndBindComponent = useCallback(
    async (stepId: string, suggestedName?: string) => {
      const cur = draftRef.current
      if (!cur) return
      try {
        const compCount = workflows.filter((w) => w.category === '组件流程').length
        const created = await api.createWorkflow({
          name: suggestedName?.trim() || `组件 ${compCount + 1}`,
          description: `从「${cur.name}」创建的可复用子流程组件`,
          category: '组件流程',
          tags: ['组件'],
          mode: 'steps',
          steps: [],
          script_code: '',
        })
        await onRefresh()
        const nextSteps = updateStepInTree(cur.steps, stepId, (s) => ({
          ...s,
          name: `调用组件：${created.name}`,
          params: { ...s.params, workflow_id: created.id },
        }))
        commitSteps(nextSteps, { immediateCode: true })
        onNotify(`已新建组件「${created.name}」并绑定到当前步骤，点击「进入」即可编排其内部步骤`, 'success')
      } catch (e: any) {
        onNotify(`创建组件失败: ${e.message}`, 'error')
      }
    },
    [workflows, onRefresh, commitSteps, onNotify]
  )

  /** Extract selected steps in Multi-Select mode into a reusable Component Sub-Workflow! */
  const handleExtractSelectedAsComponent = async () => {
    if (!draft || packIds.length === 0) return
    const common = findCommonSelectionList(draft.steps, new Set(packIds))
    if (!common) {
      onNotify('所选步骤跨层级，无法抽离为组件；请只选择同一层级的步骤', 'warn')
      return
    }
    const firstIdx = common.indices[0]
    const lastIdx = common.indices[common.indices.length - 1]
    const block = common.list.slice(firstIdx, lastIdx + 1)
    const before = common.list.slice(0, firstIdx)
    const after = common.list.slice(lastIdx + 1)

    const compCount = workflows.filter((w) => w.category === '组件流程').length
    const defaultName = `组件 ${compCount + 1} · ${block.find((s) => s.type !== 'wait')?.name.slice(0, 12) || '子流程'}`
    try {
      const created = await api.createWorkflow({
        name: defaultName,
        description: `从「${draft.name}」抽离的可复用组件（含 ${countAllSteps(block)} 步）`,
        category: '组件流程',
        tags: ['组件'],
        mode: 'steps',
        steps: block,
        script_code: '',
        settings: draft.settings,
      })
      const callStep = createNewStep('call_workflow')
      callStep.name = `调用组件：${created.name}`
      callStep.params = { workflow_id: created.id, variables: '{}' }
      const nextList = [...before, callStep, ...after]
      const nextSteps = common.parentId
        ? updateStepInTree(draft.steps, common.parentId, (s) => ({
            ...s,
            [common.branch as BranchKey]: nextList,
          }))
        : nextList
      commitSteps(nextSteps, { immediateCode: true })
      await onRefresh()
      setPackMode(false)
      setPackIds([])
      setSelectedStepId(callStep.id)
      onNotify(`已将 ${block.length} 个步骤抽离为可复用组件「${created.name}」并原地替换`, 'success')
    } catch (e: any) {
      onNotify(`抽离组件失败: ${e.message}`, 'error')
    }
  }

  const handleDuplicate = async (id: string) => {
    try {
      const dup = await api.duplicateWorkflow(id)
      // Keep the copy in the same folder as the source
      const folder = wfFolderMap[id]
      if (folder) setWfFolderMap((prev) => ({ ...prev, [dup.id]: folder }))
      await onRefresh()
      onSelect(dup.id)
      onNotify(`已复制为「${dup.name}」`, 'success')
    } catch (e: any) {
      onNotify(e.message, 'error')
    }
  }

  const handleDelete = async (id: string) => {
    if (!confirm('确定要永久删除此工作流及其关联的定时计划吗？')) return
    try {
      await api.deleteWorkflow(id)
      // Drop any stale grouping entry for the deleted workflow
      setWfFolderMap((prev) => {
        if (!(id in prev)) return prev
        const next = { ...prev }
        delete next[id]
        return next
      })
      await onRefresh()
      setDraft(null)
      onNotify('工作流已删除', 'info')
    } catch (e: any) {
      onNotify(e.message, 'error')
    }
  }

  const handleExportJson = () => {
    if (!draft) return
    const blob = new Blob([JSON.stringify(draft, null, 2)], { type: 'application/json' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `${draft.name.replace(/[^\w\u4e00-\u9fa5-]+/g, '_')}.autoforge.json`
    a.click()
    URL.revokeObjectURL(url)
  }

  const handleImportJson = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file) return
    try {
      const parsed = JSON.parse(await file.text())
      const created = await api.createWorkflow({
        name: (parsed.name || file.name) + ' (导入)',
        description: parsed.description || '',
        category: parsed.category || '导入',
        tags: parsed.tags || [],
        mode: parsed.mode || 'steps',
        steps: parsed.steps || [],
        script_code: parsed.script_code || '',
        variables: parsed.variables || {},
        settings: parsed.settings,
      })
      await onRefresh()
      onSelect(created.id)
      onNotify(`已导入「${created.name}」`, 'success')
    } catch (err: any) {
      onNotify(`导入失败: ${err.message}`, 'error')
    } finally {
      if (fileInputRef.current) fileInputRef.current.value = ''
    }
  }

  const toggleRecording = async (discard = false) => {
    if (!draft) return
    if (!recording) {
      const saved = dirty || codeDirty ? await handleSave() : draft
      if (!saved) return
      try {
        await api.recorderStart({
          ...recOpts,
          ignore_studio: true,
          show_pill: true,
          target_workflow_id: saved.id,
          insert_after_step_id: null,
        })
        setRecording(true)
        setRecCount(0)
        setRecLastStep('')
        onNotify('录制已开启，切到目标窗口操作。点「步骤」可检查最近动作，按 Esc 完成。', 'info')
      } catch (e: any) {
        onNotify(e.message, 'error')
      }
    } else {
      try {
        const res = await api.recorderStop(discard)
        setRecording(false)
        setRecSaveFailed(false)
        setRecPaused(false)
        if (discard) {
          onNotify('已放弃本次录制', 'info')
          return
        }
        if (res.workflow) {
          setDraft(res.workflow)
          setDirty(false)
          setCodeDirty(false)
          setCodeSyncError(null)
          if (res.workflow.steps?.length) {
            setSelectedStepId(res.workflow.steps[res.workflow.steps.length - 1].id)
          }
          if (viewMode === 'code' || viewMode === 'split') {
            await renderCodeForSteps(res.workflow.steps || [])
          } else {
            setCodeText(res.workflow.script_code || '')
          }
          await onRefresh()
        } else if (res.steps?.length) {
          const nextSteps = [...draft.steps, ...res.steps]
          commitSteps(nextSteps, { immediateCode: true })
        }
        if (res.step_count > 0) {
          onNotify(`录制完成，已自动生成并保存 ${res.step_count} 个步骤`, 'success')
        } else {
          onNotify('本次未捕获到桌面点击或按键操作', 'warn')
        }
      } catch (e: any) {
        onNotify(e.message, 'error')
      }
    }
  }

  /** Batch wrap selected steps into a Loop List / Generic Loop / IF Condition container (works inside any nesting level) */
  const handlePackSelectedIntoContainer = (containerType: 'loop_list' | 'loop' | 'condition_if' | 'random_choice' | 'step_group') => {
    if (!draft || packIds.length === 0) return
    // 支持嵌套层级：只要所选步骤同属一个父级/分支即可在原地打包
    const common = findCommonSelectionList(draft.steps, new Set(packIds))
    if (!common) {
      onNotify('所选步骤跨层级，无法打包；请只选择同一层级的步骤', 'warn')
      return
    }
    const firstIdx = common.indices[0]
    const lastIdx = common.indices[common.indices.length - 1]
    const block = common.list.slice(firstIdx, lastIdx + 1)
    if (block.some(s => !packIdSet.has(s.id) && (s.type !== 'wait' || containerType === 'random_choice'))) {
      onNotify('请选择同一分支内连续的步骤，避免带入未选中的操作', 'warn')
      return
    }
    const carriedWaits = block.filter((s) => s.type === 'wait').length
    const opCount = block.filter((s) => s.type !== 'wait').length

    const container = createNewStep(containerType)
    if (containerType === 'random_choice') {
      container.name = '随机入口'
    } else if (containerType === 'step_group') {
      container.name = '步骤组'
    } else if (containerType === 'loop_list') {
      container.name = `遍历列表卡片（含 ${opCount} 个操作${carriedWaits ? ` · ${carriedWaits} 个等待` : ''}）`
    } else if (containerType === 'loop') {
      container.name = `循环执行（含 ${opCount} 个操作）`
    } else {
      container.name = `条件分支（含 ${opCount} 个操作）`
    }
    container.children = block
    const nextList = [...common.list.slice(0, firstIdx), container, ...common.list.slice(lastIdx + 1)]
    const nextSteps = common.parentId
      ? updateStepInTree(draft.steps, common.parentId, (s) => ({
          ...s,
          [common.branch as BranchKey]: nextList,
        }))
      : nextList
    commitSteps(nextSteps, { immediateCode: true })
    setPackMode(false)
    setPackIds([])
    setSelectedStepId(container.id)
    setShowInspector(true)
    onNotify(`已打包 ${block.length} 个步骤进「${container.name}」`, 'success')
  }

  const handleBatchToggleEnabled = () => {
    if (!draft || packIds.length === 0) return
    const idSet = new Set(packIds)
    let shouldEnable = false
    mapStepsInTree(draft.steps, (s) => {
      if (idSet.has(s.id) && !s.enabled) shouldEnable = true
      return s
    })
    const nextSteps = mapStepsInTree(draft.steps, (s) =>
      idSet.has(s.id) ? { ...s, enabled: shouldEnable } : s
    )
    commitSteps(nextSteps, { immediateCode: true })
    onNotify(`已批量${shouldEnable ? '启用' : '禁用'} ${packIds.length} 个步骤`, 'info')
  }

  const handleBatchDelete = () => {
    if (!draft || packIds.length === 0) return
    const idSet = new Set(packIds)
    const nextSteps = deleteManyStepsInTree(draft.steps, idSet)
    commitSteps(nextSteps, { immediateCode: true })
    if (selectedStepId && idSet.has(selectedStepId)) setSelectedStepId(null)
    setPackMode(false)
    setPackIds([])
    onNotify(`已删除 ${idSet.size} 个选中步骤`, 'info')
  }

  // Draggable split pane divider handler
  const startSplitResize = (e: React.MouseEvent) => {
    e.preventDefault()
    const container = splitContainerRef.current
    if (!container) return
    const rect = container.getBoundingClientRect()
    const onMove = (ev: MouseEvent) => {
      const pct = ((ev.clientX - rect.left) / rect.width) * 100
      setSplitRatio(Math.min(72, Math.max(28, pct)))
    }
    const onUp = () => {
      window.removeEventListener('mousemove', onMove)
      window.removeEventListener('mouseup', onUp)
      document.body.style.cursor = ''
      document.body.style.userSelect = ''
    }
    document.body.style.cursor = 'col-resize'
    document.body.style.userSelect = 'none'
    window.addEventListener('mousemove', onMove)
    window.addEventListener('mouseup', onUp)
  }

  // Unified StepFlowCanvas callbacks
  const flowCallbacks = useMemo(
    () => ({
      onSelectStep: (stepId: string) => {
        setSelectedStepId(stepId)
        if (viewModeRef.current === 'steps') {
          setShowInspector(true)
        } else {
          setCodeFocusTick((t) => t + 1)
        }
      },
      onHoverStep: (stepId: string | null) => {
        if (viewModeRef.current === 'split') {
          setHoveredFlowStepId(stepId)
        }
      },
      onOpenCodeForStep: handleOpenCodeForStep,
      onOpenSubWorkflow: handleOpenSubWorkflow,
      onToggleBreakpoint: (stepId: string) => {
        const cur = draftRef.current
        if (!cur) return
        const nextSteps = updateStepInTree(cur.steps, stepId, (s) => ({ ...s, breakpoint: !s.breakpoint }))
        commitSteps(nextSteps, { immediateCode: true })
      },
      onToggleEnabled: (stepId: string) => {
        const cur = draftRef.current
        if (!cur) return
        const nextSteps = updateStepInTree(cur.steps, stepId, (s) => ({ ...s, enabled: !s.enabled }))
        commitSteps(nextSteps, { immediateCode: true })
      },
      onDuplicateStep: (stepId: string) => {
        const cur = draftRef.current
        if (!cur) return
        const res = duplicateStepInTree(cur.steps, stepId)
        if (!res) return
        commitSteps(res.steps, { immediateCode: true })
        setSelectedStepId(res.newId)
      },
      onDeleteStep: (stepId: string) => {
        const cur = draftRef.current
        if (!cur) return
        const nextSteps = deleteStepInTree(cur.steps, stepId)
        commitSteps(nextSteps, { immediateCode: true })
        setSelectedStepId((prev) => (prev === stepId ? null : prev))
      },
      onMoveStep: (stepId: string, dir: -1 | 1) => {
        const cur = draftRef.current
        if (!cur) return
        const nextSteps = moveStepRelative(cur.steps, stepId, dir)
        commitSteps(nextSteps, { immediateCode: true })
      },
      onRenameStep: (stepId: string, newName: string) => {
        const cur = draftRef.current
        if (!cur) return
        const nextSteps = updateStepInTree(cur.steps, stepId, (s) => ({ ...s, name: newName }))
        commitSteps(nextSteps)
      },
      onToggleSmartWait: (stepId: string) => {
        const cur = draftRef.current
        if (!cur) return
        const nextSteps = updateStepInTree(cur.steps, stepId, (s) => {
          if (s.type !== 'wait') return s
          const nextSmart = !s.params?.smart_wait
          const raw = Number(s.params?.ms ?? 1000)
          return {
            ...s,
            params: {
              ...s.params,
              smart_wait: nextSmart,
              ...(nextSmart
                ? {
                    min_ms: s.params?.min_ms || 240,
                    idle_cap_ms: s.params?.idle_cap_ms || 1400,
                    max_wait_ms: Math.max(raw, Number(s.params?.max_wait_ms || 10000)),
                  }
                : { min_ms: '', max_ms: '' }),
            },
          }
        })
        commitSteps(nextSteps, { immediateCode: true })
      },
      onInsertAt: (parentId: string | null, branch: BranchKey | null, actionType: string, index?: number) => {
        const cur = draftRef.current
        if (!cur) return
        const ns = createNewStep(actionType)
        const nextSteps = insertStepAtLocation(cur.steps, parentId, branch, ns, index)
        commitSteps(nextSteps, { immediateCode: true })
        setSelectedStepId(ns.id)
        if (viewModeRef.current === 'steps') {
          setShowInspector(true)
        } else {
          setTimeout(() => setCodeFocusTick((t) => t + 1), 220)
        }
      },
      onTogglePackId: (stepId: string) => {
        setPackIds((prev) => (prev.includes(stepId) ? prev.filter((x) => x !== stepId) : [...prev, stepId]))
      },
      onAddPackId: (stepId: string) => {
        setPackIds((prev) => (prev.includes(stepId) ? prev : [...prev, stepId]))
      },
      onSetPackIds: (ids: string[]) => setPackIds(ids),
      onDropStep: (draggedId: string, targetParentId: string | null, targetBranch: BranchKey | null, targetIndex: number) => {
        const cur = draftRef.current
        if (!cur) return
        const nextSteps = moveStepToLocation(cur.steps, draggedId, targetParentId, targetBranch, targetIndex)
        if (nextSteps !== cur.steps) {
          commitSteps(nextSteps, { immediateCode: true })
        }
      },
      onDropSteps: (draggedIds: string[], targetParentId: string | null, targetBranch: BranchKey | null, targetIndex: number) => {
        const cur = draftRef.current
        if (!cur || draggedIds.length === 0) return
        if (draggedIds.length === 1) {
          const nextSteps = moveStepToLocation(cur.steps, draggedIds[0], targetParentId, targetBranch, targetIndex)
          if (nextSteps !== cur.steps) commitSteps(nextSteps, { immediateCode: true })
          return
        }
        const nextSteps = moveStepsToLocation(cur.steps, draggedIds, targetParentId, targetBranch, targetIndex)
        if (nextSteps !== cur.steps) commitSteps(nextSteps, { immediateCode: true })
      },
    }),
    [commitSteps, handleOpenCodeForStep, handleOpenSubWorkflow]
  )

  const selectedStep = draft && selectedStepId ? findStepInTree(draft.steps, selectedStepId) : null
  const isCurrentWfRunning = !!(activeRun && draft && activeRun.workflow_id === draft.id)
  const activeRunningStepId = isCurrentWfRunning ? activeRun?.current_step_id || null : null
  const wfRefCounts = useMemo(() => countWorkflowReferences(workflows), [workflows])

  const filteredWorkflows = workflows.filter((w) => {
    if (!wfSearch) return true
    const q = wfSearch.toLowerCase()
    return w.name.toLowerCase().includes(q) || w.category.toLowerCase().includes(q)
  })

  // ---- Folder grouping (client-side only, persisted to localStorage) ----
  useEffect(() => {
    try {
      localStorage.setItem(FOLDERS_KEY, JSON.stringify(folders))
    } catch {
      /* ignore quota errors */
    }
  }, [folders])
  useEffect(() => {
    try {
      localStorage.setItem(FOLDER_MAP_KEY, JSON.stringify(wfFolderMap))
    } catch {
      /* ignore quota errors */
    }
  }, [wfFolderMap])

  useEffect(() => {
    if (!folderPickerWfId && !createMenuOpen) return
    const close = () => {
      setFolderPickerWfId(null)
      setCreateMenuOpen(false)
    }
    window.addEventListener('click', close)
    return () => window.removeEventListener('click', close)
  }, [folderPickerWfId, createMenuOpen])

  const UNGROUPED = '__ungrouped__'
  const groupedWorkflows = useMemo(() => {
    const groups = new Map<string, Workflow[]>()
    folders.forEach((f) => groups.set(f, []))
    filteredWorkflows.forEach((w) => {
      const f = wfFolderMap[w.id]
      const key = f && folders.includes(f) ? f : UNGROUPED
      const arr = groups.get(key)
      if (arr) arr.push(w)
      else groups.set(key, [w])
    })
    return Array.from(groups.entries())
  }, [filteredWorkflows, folders, wfFolderMap])

  const assignWorkflowToFolder = (wfId: string, folder: string) => {
    setWfFolderMap((prev) => {
      const next = { ...prev }
      if (!folder) delete next[wfId]
      else next[wfId] = folder
      return next
    })
    // Expand the target group so the moved workflow stays visible
    if (folder) {
      setCollapsedFolders((prev) => {
        if (!prev.has(folder)) return prev
        const next = new Set(prev)
        next.delete(folder)
        return next
      })
    }
    setFolderPickerWfId(null)
  }

  /** Create a new workflow and place it directly into the chosen folder */
  const createInFolder = async (folder: string) => {
    setCreateMenuOpen(false)
    const created = await handleCreateWorkflow(false)
    if (created && folder) assignWorkflowToFolder(created.id, folder)
  }

  const nextFolderName = () => {
    let i = folders.length + 1
    while (folders.includes(`分组 ${i}`)) i += 1
    return `分组 ${i}`
  }

  const createFolder = (opts?: { name?: string; silent?: boolean }) => {
    const name = opts?.name?.trim() || nextFolderName()
    if (folders.includes(name)) return name
    setFolders((prev) => [...prev, name])
    if (!opts?.silent) setRenamingFolder(name)
    return name
  }

  /** Drop a workflow row onto a group header */
  const handleDropOnFolder = (e: React.DragEvent, folder: string) => {
    e.preventDefault()
    setDragOverFolder(null)
    const wfId = e.dataTransfer.getData('text/plain')
    if (wfId) assignWorkflowToFolder(wfId, folder === UNGROUPED ? '' : folder)
  }

  const renameFolder = (from: string, to: string) => {
    const name = to.trim()
    setRenamingFolder(null)
    if (!name || name === from || folders.includes(name)) return
    setFolders((prev) => prev.map((f) => (f === from ? name : f)))
    setWfFolderMap((prev) => {
      const next: Record<string, string> = {}
      Object.entries(prev).forEach(([id, f]) => {
        next[id] = f === from ? name : f
      })
      return next
    })
    setCollapsedFolders((prev) => {
      if (!prev.has(from)) return prev
      const next = new Set(prev)
      next.delete(from)
      next.add(name)
      return next
    })
  }

  const deleteFolder = (name: string) => {
    setFolders((prev) => prev.filter((f) => f !== name))
    setWfFolderMap((prev) => {
      const next: Record<string, string> = {}
      Object.entries(prev).forEach(([id, f]) => {
        if (f !== name) next[id] = f
      })
      return next
    })
    setCollapsedFolders((prev) => {
      if (!prev.has(name)) return prev
      const next = new Set(prev)
      next.delete(name)
      return next
    })
    if (renamingFolder === name) setRenamingFolder(null)
  }

  /** Drag the left sidebar or the right inspector edge to resize */
  const startPanelResize = (side: 'left' | 'right') => (e: React.MouseEvent) => {
    e.preventDefault()
    const startX = e.clientX
    const startW = side === 'left' ? leftWidth : inspectorWidth
    const [min, max] = side === 'left' ? [180, 420] : [300, 640]
    const onMove = (ev: MouseEvent) => {
      const delta = side === 'left' ? ev.clientX - startX : startX - ev.clientX
      const next = Math.min(max, Math.max(min, startW + delta))
      if (side === 'left') setLeftWidth(next)
      else setInspectorWidth(next)
    }
    const onUp = () => {
      window.removeEventListener('mousemove', onMove)
      window.removeEventListener('mouseup', onUp)
    }
    window.addEventListener('mousemove', onMove)
    window.addEventListener('mouseup', onUp)
  }

  const webhookUrl = draft ? `${window.location.origin}/api/webhooks/${draft.id}?token=${draft.webhook_token}` : ''
  const totalStepCount = useMemo(() => draft ? countAllSteps(draft.steps) : 0, [draft?.steps])
  const [waitMenu, setWaitMenu] = useState(false)
  const waitPlans = useMemo(() => waitMenu && draft ? [
    { label: tr('合并固定等待', 'Merge fixed waits'), hint: tr('合入下一动作，保留总时长', 'Keep total delay before the next action'),
      ...optimizeWaitSteps(draft.steps, draft.settings.default_delay_ms, 'merge') },
    { label: tr('改用智能等待', 'Use smart waits'), hint: tr('将至少 800 ms 的停顿改为就绪后继续', 'Optimize pauses of at least 800 ms'),
      ...optimizeWaitSteps(draft.steps, draft.settings.default_delay_ms, 'smart') },
  ] : [], [waitMenu, draft?.steps, draft?.settings.default_delay_ms, tr])

  // Shared Diagnostics Bottom Drawer (works identically across Steps, Split, and Code!)
  const diagnosticsDrawer = diagOpen && diag && (
    <div className="border-t border-[#e5e7ef] bg-white max-h-48 flex flex-col shrink-0 z-20">
      <div className="px-4 py-2 border-b border-[#f0f1f4] flex items-center justify-between gap-2 text-xs bg-[#fafbfd]">
        <div className="flex items-center gap-2 min-w-0">
          <span className="font-semibold text-[#18181b]">运行前静态体检</span>
          <Badge variant="blue" className="font-mono">
            {diag.lane_label}
          </Badge>
          <span className="font-mono text-[11px] text-[#64748b]">
            健康分 {diag.score} · {diag.summary.errors} 错 / {diag.summary.warnings} 警
          </span>
        </div>
        <button onClick={() => setDiagOpen(false)} className="p-1 rounded-lg hover:bg-[#f4f5f8] text-[#71717a]">
          <X className="w-3.5 h-3.5" />
        </button>
      </div>
      <div className="flex-1 overflow-y-auto p-2.5 space-y-1.5">
        {diag.issues.length === 0 ? (
          <div className="py-3 text-center text-xs text-[#16a34a] flex items-center justify-center gap-1.5">
            <CheckCircle2 className="w-4 h-4" /> 未发现配置或语法问题，可放心运行
          </div>
        ) : (
          diag.issues.map((iss, idx) => (
            <div
              key={idx}
              onClick={() => {
                if (iss.step_id) {
                  setSelectedStepId(iss.step_id)
                  setShowInspector(true)
                  setFlowScrollTick((t) => t + 1)
                  setCodeFocusTick((t) => t + 1)
                }
              }}
              className={cn(
                'px-3 py-2 rounded-xl border text-xs flex items-start gap-2.5 transition',
                iss.step_id && 'cursor-pointer hover:shadow-xs',
                iss.severity === 'error'
                  ? 'bg-[#fef2f2] border-[#fecaca] text-[#991b1b]'
                  : iss.severity === 'warning'
                  ? 'bg-[#fffbeb] border-[#fde68a] text-[#92400e]'
                  : 'bg-[#eff6ff] border-[#bfdbfe] text-[#1e40af]'
              )}
            >
              {iss.severity === 'error' ? (
                <XCircle className="w-3.5 h-3.5 text-[#dc2626] mt-0.5 shrink-0" />
              ) : iss.severity === 'warning' ? (
                <AlertTriangle className="w-3.5 h-3.5 text-[#d97706] mt-0.5 shrink-0" />
              ) : (
                <Info className="w-3.5 h-3.5 text-[#2563eb] mt-0.5 shrink-0" />
              )}
              <div className="min-w-0 flex-1">
                <div className="font-medium">
                  {iss.step_name ? `[${iss.step_name}] ` : ''}
                  {iss.message}
                </div>
                {iss.suggestion && <div className="text-[11px] opacity-80 mt-0.5">{iss.suggestion}</div>}
              </div>
              <ChevronRight className="w-3.5 h-3.5 opacity-40 shrink-0 mt-0.5" />
            </div>
          ))
        )}
      </div>
    </div>
  )

  const renderWorkflowRow = (w: Workflow) => {
    const active = draft?.id === w.id
    const sc = countAllSteps(w.steps)
    const isComp = w.category === '组件流程' || (w.tags || []).includes('组件')
    const refCnt = wfRefCounts[w.id] || 0
    const currentFolder = wfFolderMap[w.id] || ''
    return (
      <div
        key={w.id}
        draggable
        onDragStart={(e) => {
          e.dataTransfer.setData('text/plain', w.id)
          e.dataTransfer.effectAllowed = 'move'
        }}
        onDragEnd={() => setDragOverFolder(null)}
        onClick={() => {
          setParentNavStack([])
          onSelect(w.id)
        }}
        className={cn(
          'group relative px-3 py-2 rounded-xl cursor-pointer transition-all',
          active
            ? 'bg-[#eff6ff] text-[#1d4ed8] shadow-[inset_0_0_0_1px_rgba(37,99,235,0.18)]'
            : 'bg-transparent hover:bg-[#f4f5f8] text-[#27272a]'
        )}
      >
        <div className="flex items-center justify-between gap-1.5">
          <div className="flex items-center gap-2 min-w-0">
            {isComp ? (
              <Blocks className={cn('w-3.5 h-3.5 shrink-0', active ? 'text-[#4338ca]' : 'text-[#6366f1]')} />
            ) : (
              <Layers className={cn('w-3.5 h-3.5 shrink-0', active ? 'text-[#2563eb]' : 'text-[#94a3b8]')} />
            )}
            <span className="text-[12.5px] font-medium truncate">{w.name}</span>
          </div>
          <div className="flex items-center gap-0.5 opacity-0 group-hover:opacity-100 transition-opacity">
            <button
              onClick={(e) => {
                e.stopPropagation()
                setFolderPickerWfId((v) => (v === w.id ? null : w.id))
              }}
              className={cn(
                'p-1 rounded hover:bg-white',
                folderPickerWfId === w.id ? 'text-[#2563eb] bg-white' : 'text-[#64748b] hover:text-[#2563eb]'
              )}
              title={tr('移动到分组', 'Move to folder')}
            >
              <Folder className="w-3 h-3" />
            </button>
            <button
              onClick={(e) => {
                e.stopPropagation()
                handleDuplicate(w.id)
              }}
              className="p-1 rounded hover:bg-white text-[#64748b] hover:text-[#18181b]"
              title={tr('复制', 'Duplicate')}
            >
              <Copy className="w-3 h-3" />
            </button>
            <button
              onClick={(e) => {
                e.stopPropagation()
                handleDelete(w.id)
              }}
              className="p-1 rounded hover:bg-[#fef2f2] text-[#64748b] hover:text-[#dc2626]"
              title={tr('删除', 'Delete')}
            >
              <Trash2 className="w-3 h-3" />
            </button>
          </div>
        </div>
        <div className="flex items-center justify-between mt-1 pl-5 text-[10.5px] text-[#94a3b8] gap-1">
          <span className="font-mono tabular-nums">{sc > 0 ? `${sc} ${tr('步','steps')}` : w.script_code?.trim() ? tr('代码流程', 'Script') : tr('0 步', '0 steps')}</span>
          <div className="flex items-center gap-1">
            {refCnt > 0 && (
              <span className="px-1.5 py-0 rounded bg-[#eef2ff] text-[#4338ca] font-mono text-[9.5px]" title={`被 ${refCnt} 个步骤嵌套引用`}>
                引用×{refCnt}
              </span>
            )}
            {w.hotkey && <span className="font-mono text-[#2563eb]">{w.hotkey}</span>}
          </div>
        </div>

        {/* Inline folder picker — expands inside the row so it can never be clipped by the scroll area */}
        {folderPickerWfId === w.id && (
          <div className="mt-2 ml-5 flex flex-wrap items-center gap-1" onClick={(e) => e.stopPropagation()}>
            <FolderChip active={!currentFolder} onClick={() => assignWorkflowToFolder(w.id, '')} label="未分组" />
            {folders.map((f) => (
              <FolderChip
                key={f}
                active={currentFolder === f}
                onClick={() => assignWorkflowToFolder(w.id, f)}
                label={f}
              />
            ))}
            <button
              onClick={() => {
                const name = createFolder({ silent: true })
                assignWorkflowToFolder(w.id, name)
              }}
              className="px-1.5 h-[22px] rounded-md border border-dashed border-[#cbd5e1] text-[10.5px] text-[#64748b] hover:border-[#2563eb] hover:text-[#2563eb] transition"
            >
              ＋ 新分组
            </button>
          </div>
        )}
      </div>
    )
  }

  return (
    <div className="h-full flex min-h-0 bg-[#f6f7fa]">
      <input ref={fileInputRef} type="file" accept=".json" className="hidden" onChange={handleImportJson} />
      {/* Column 1: Structured Architectural Workflow List */}
      {showLeftList && (
        <aside
          className="hidden lg:flex relative shrink-0 bg-white border-r border-[#e5e7ef] flex-col"
          style={{ width: leftCollapsed ? 52 : leftWidth }}
        >
          {leftCollapsed ? (
            /* Icon rail */
            <div className="flex-1 flex flex-col items-center gap-1 py-2.5 min-h-0">
              <Tooltip>
                <TooltipTrigger asChild>
                  <button
                    onClick={() => setLeftCollapsed(false)}
                    className="p-1.5 rounded-lg text-[#64748b] hover:bg-[#f4f5f8] hover:text-[#18181b] transition"
                  >
                    <PanelLeftOpen className="w-4 h-4" />
                  </button>
                </TooltipTrigger>
                <TooltipContent side="right">{tr('展开流程列表', 'Show workflows')}</TooltipContent>
              </Tooltip>
              <Tooltip>
                <TooltipTrigger asChild>
                  <button
                    onClick={() => handleCreateWorkflow(false)}
                    className="p-1.5 rounded-lg text-[#2563eb] hover:bg-[#eff6ff] transition"
                  >
                    <Plus className="w-4 h-4" />
                  </button>
                </TooltipTrigger>
                <TooltipContent side="right">{tr('新建流程', 'New workflow')}</TooltipContent>
              </Tooltip>
              {onOpenBlueprints && (
                <Tooltip>
                  <TooltipTrigger asChild>
                    <button
                      onClick={onOpenBlueprints}
                      className="p-1.5 rounded-lg text-[#64748b] hover:bg-[#f4f5f8] hover:text-[#2563eb] transition"
                    >
                      <BookOpenCheck className="w-4 h-4" />
                    </button>
                  </TooltipTrigger>
                  <TooltipContent side="right">从标准案例导入</TooltipContent>
                </Tooltip>
              )}
              <Tooltip>
                <TooltipTrigger asChild>
                  <button
                    onClick={() => fileInputRef.current?.click()}
                    className="p-1.5 rounded-lg text-[#64748b] hover:bg-[#f4f5f8] hover:text-[#18181b] transition"
                  >
                    <Upload className="w-4 h-4" />
                  </button>
                </TooltipTrigger>
                <TooltipContent side="right">导入 JSON 流程</TooltipContent>
              </Tooltip>

              <div className="w-6 h-px bg-[#eef0f5] my-1" />

              <div className="flex-1 overflow-y-auto w-full px-1.5 space-y-1">
                {filteredWorkflows.map((w) => {
                  const active = draft?.id === w.id
                  const isComp = w.category === '组件流程' || (w.tags || []).includes('组件')
                  return (
                    <Tooltip key={w.id}>
                      <TooltipTrigger asChild>
                        <button
                          onClick={() => {
                            setParentNavStack([])
                            onSelect(w.id)
                          }}
                          className={cn(
                            'w-full h-8 rounded-lg flex items-center justify-center transition',
                            active ? 'bg-[#eff6ff] text-[#1d4ed8]' : 'text-[#94a3b8] hover:bg-[#f4f5f8] hover:text-[#18181b]'
                          )}
                        >
                          {isComp ? <Blocks className="w-4 h-4" /> : <Layers className="w-4 h-4" />}
                        </button>
                      </TooltipTrigger>
                      <TooltipContent side="right">{w.name}</TooltipContent>
                    </Tooltip>
                  )
                })}
              </div>
            </div>
          ) : (
            <>
              <div className="px-3.5 pt-3.5 pb-3 border-b border-[#f0f1f5] space-y-2.5">
                <div className="flex items-center justify-between">
                  <span className="text-[11px] font-semibold tracking-wider text-[#64748b]">{tr('我的流程','Workflows')} ({workflows.length})</span>
                  <div className="flex items-center gap-0.5">
                    <Tooltip>
                      <TooltipTrigger asChild>
                        <button
                          onClick={() => createFolder()}
                          className="p-1.5 rounded-lg text-[#64748b] hover:bg-[#f4f5f8] hover:text-[#2563eb] transition"
                        >
                          <FolderPlus className="w-3.5 h-3.5" />
                        </button>
                      </TooltipTrigger>
                      <TooltipContent>{tr('新建分组', 'New group')}</TooltipContent>
                    </Tooltip>
                    {onOpenBlueprints && (
                      <Tooltip>
                        <TooltipTrigger asChild>
                          <button onClick={onOpenBlueprints} className="p-1.5 rounded-lg text-[#64748b] hover:bg-[#f4f5f8] hover:text-[#2563eb] transition">
                            <BookOpenCheck className="w-3.5 h-3.5" />
                          </button>
                        </TooltipTrigger>
                        <TooltipContent>从标准案例导入</TooltipContent>
                      </Tooltip>
                    )}
                    <Tooltip>
                      <TooltipTrigger asChild>
                        <button onClick={() => fileInputRef.current?.click()} className="p-1.5 rounded-lg text-[#64748b] hover:bg-[#f4f5f8] hover:text-[#18181b] transition">
                          <Upload className="w-3.5 h-3.5" />
                        </button>
                      </TooltipTrigger>
                      <TooltipContent>导入 JSON 流程</TooltipContent>
                    </Tooltip>
                    <Tooltip>
                      <TooltipTrigger asChild>
                        <button onClick={() => setLeftCollapsed(true)} className="p-1.5 rounded-lg text-[#64748b] hover:bg-[#f4f5f8] hover:text-[#18181b] transition">
                          <PanelLeftClose className="w-3.5 h-3.5" />
                        </button>
                      </TooltipTrigger>
                      <TooltipContent>收缩为图标</TooltipContent>
                    </Tooltip>
                  </div>
                </div>
                <div className="relative">
                  <Search className="w-3.5 h-3.5 text-[#94a3b8] absolute left-2.5 top-1/2 -translate-y-1/2" />
                  <input
                    className="w-full h-8 pl-8 pr-2.5 rounded-xl bg-[#f4f5f8] border border-transparent focus:border-[#2563eb]/40 focus:bg-white text-xs text-[#18181b] placeholder:text-[#94a3b8] focus:outline-none focus:ring-2 focus:ring-[#2563eb]/12 transition"
                    placeholder={tr('搜索流程...', 'Find workflow…')}
                    value={wfSearch}
                    onChange={(e) => setWfSearch(e.target.value)}
                  />
                </div>
                <div className="relative">
                  <Button
                    variant="brand"
                    size="sm"
                    onClick={(e) => {
                      e.stopPropagation()
                      setCreateMenuOpen((v) => !v)
                    }}
                    className="w-full rounded-xl"
                  >
                    <Plus className="w-3.5 h-3.5" /> {tr('新建流程', 'New workflow')}
                  </Button>
                  {createMenuOpen && (
                    <div
                      className="absolute left-0 right-0 z-20 mt-1 rounded-lg border border-[#e5e7ef] bg-white py-1 shadow-lg"
                      onClick={(e) => e.stopPropagation()}
                    >
                      <div className="px-2.5 py-1 text-[10px] text-[#94a3b8]">保存到分组</div>
                      <button
                        onClick={() => createInFolder('')}
                        className="w-full px-2.5 py-1 text-left text-[11.5px] text-[#475569] hover:bg-[#f4f5f8]"
                      >
                        未分组
                      </button>
                      {folders.map((f) => (
                        <button
                          key={f}
                          onClick={() => createInFolder(f)}
                          className="w-full px-2.5 py-1 text-left text-[11.5px] text-[#475569] hover:bg-[#f4f5f8] truncate"
                        >
                          {f}
                        </button>
                      ))}
                      <div className="my-1 h-px bg-[#eef0f5]" />
                      <button
                        onClick={() => {
                          setCreateMenuOpen(false)
                          createFolder()
                        }}
                        className="w-full px-2.5 py-1 text-left text-[11.5px] text-[#2563eb] hover:bg-[#f4f5f8]"
                      >
                        + 新建分组…
                      </button>
                    </div>
                  )}
                </div>
              </div>

              <div className="flex-1 overflow-y-auto px-2.5 py-2 space-y-1.5">
                {groupedWorkflows.map(([folder, items]) => {
                  const isUngrouped = folder === UNGROUPED
                  if (isUngrouped && items.length === 0) return null
                  const collapsed = collapsedFolders.has(folder)
                  const isDropTarget = dragOverFolder === folder
                  return (
                    <div key={folder} className="space-y-1">
                      {(folders.length > 0 || !isUngrouped) && (
                        <div
                          onDragOver={(e) => {
                            e.preventDefault()
                            e.dataTransfer.dropEffect = 'move'
                            if (dragOverFolder !== folder) setDragOverFolder(folder)
                          }}
                          onDragLeave={(e) => {
                            if (!e.currentTarget.contains(e.relatedTarget as Node)) {
                              setDragOverFolder((v) => (v === folder ? null : v))
                            }
                          }}
                          onDrop={(e) => handleDropOnFolder(e, folder)}
                          className={cn(
                            'group/folder flex items-center gap-1 px-1.5 py-1 rounded-lg transition-colors',
                            isDropTarget
                              ? 'bg-[#eff6ff] ring-1 ring-inset ring-[#bfdbfe]'
                              : 'hover:bg-[#f4f5f8]'
                          )}
                        >
                          <button
                            onClick={() =>
                              setCollapsedFolders((prev) => {
                                const next = new Set(prev)
                                if (next.has(folder)) next.delete(folder)
                                else next.add(folder)
                                return next
                              })
                            }
                            className="flex items-center gap-1 min-w-0 flex-1 text-left"
                          >
                            <ChevronDown
                              className={cn('w-3 h-3 text-[#94a3b8] shrink-0 transition-transform', collapsed && '-rotate-90')}
                            />
                            {collapsed ? (
                              <Folder className="w-3.5 h-3.5 text-[#94a3b8] shrink-0" />
                            ) : (
                              <FolderOpen className="w-3.5 h-3.5 text-[#94a3b8] shrink-0" />
                            )}
                            {renamingFolder === folder ? (
                              <input
                                autoFocus
                                defaultValue={folder}
                                onClick={(e) => e.stopPropagation()}
                                onBlur={(e) => renameFolder(folder, e.target.value)}
                                onKeyDown={(e) => {
                                  if (e.key === 'Enter') renameFolder(folder, (e.target as HTMLInputElement).value)
                                  if (e.key === 'Escape') setRenamingFolder(null)
                                }}
                                className="min-w-0 flex-1 h-5 px-1 rounded bg-white border border-[#2563eb]/40 text-[11.5px] text-[#18181b] focus:outline-none"
                              />
                            ) : (
                              <span
                                onDoubleClick={(e) => {
                                  e.stopPropagation()
                                  if (!isUngrouped) setRenamingFolder(folder)
                                }}
                                className="text-[11.5px] font-medium text-[#475569] truncate"
                                title={isUngrouped ? undefined : '双击重命名'}
                              >
                                {isUngrouped ? '未分组' : folder}
                              </span>
                            )}
                            <span className="text-[10px] text-[#94a3b8] font-mono tabular-nums shrink-0">{items.length}</span>
                          </button>
                          {!isUngrouped && (
                            <button
                              onClick={() => deleteFolder(folder)}
                              className="p-1 rounded opacity-0 group-hover/folder:opacity-100 hover:bg-[#fef2f2] text-[#94a3b8] hover:text-[#dc2626] transition"
                              title="删除分组（流程回到未分组）"
                            >
                              <Trash2 className="w-3 h-3" />
                            </button>
                          )}
                        </div>
                      )}
                      {!collapsed && items.length === 0 && (
                        <div className="ml-2 mr-1 px-2 py-1.5 rounded-lg border border-dashed border-[#e5e7ef] text-[10.5px] text-[#a1a1aa]">
                          拖拽流程到这里
                        </div>
                      )}
                      {!collapsed && items.map(renderWorkflowRow)}
                    </div>
                  )
                })}
                {groupedWorkflows.length === 0 && (
                  <div className="px-2 py-6 text-center text-[11px] text-[#94a3b8]">没有匹配的流程</div>
                )}
              </div>
            </>
          )}

          {/* Width drag handle, same look as the split resizer */}
          {!leftCollapsed && (
            <div
              onMouseDown={startPanelResize('left')}
              title="左右拖拽调整列表宽度"
              className="group/resizer absolute top-0 right-0 bottom-0 w-1.5 cursor-col-resize hover:bg-[#3b82f6]/40 transition-colors flex items-center justify-center z-10"
            >
              <span className="w-[3px] h-9 rounded-full bg-transparent group-hover/resizer:bg-[#2563eb] transition-colors" />
            </div>
          )}
        </aside>
      )}

      {/* Main Editor Workspace */}
      {!draft ? (
        <div className="flex-1 flex flex-col items-center justify-center text-[#64748b] gap-3 p-6 af-flow-canvas-bg">
          <Layers className="w-10 h-10 text-[#cbd5e1]" />
          <div className="text-sm font-medium text-[#18181b]">{tr('选择一个流程，或立即新建开始录制', 'Choose a workflow or create one to record')}</div>
          <Button variant="brand" onClick={() => handleCreateWorkflow(false)}>
            <Plus className="w-4 h-4" /> {tr('新建自动化流程', 'Create workflow')}
          </Button>
          <Button variant="outline" onClick={onInspect}><ScanEye size={14}/>{tr("拾取工具","Inspector")}</Button>
          <Button className="lg:hidden" variant="outline" onClick={() => fileInputRef.current?.click()}>{tr('导入流程', 'Import')}</Button>
        </div>
      ) : (
        <div className="flex-1 flex flex-col min-w-0 min-h-0">
          {/* Top Unified Header Bar */}
          <div className="px-2 sm:px-4 py-2 bg-white border-b border-[#e5e7ef] flex items-center justify-between gap-2 flex-wrap">
            <div className="flex flex-wrap items-center gap-2 min-w-0 basis-full xl:basis-[340px] flex-grow">
              <Tooltip>
                <TooltipTrigger asChild>
                  <Button
                    variant="ghost"
                    size="iconSm"
                    onClick={() => setShowLeftList((v) => !v)}
                    className="hidden lg:inline-flex"
                  >
                    <PanelLeft className="w-4 h-4" />
                  </Button>
                </TooltipTrigger>
                <TooltipContent>{showLeftList ? tr('收起流程列表', 'Hide workflows') : tr('展开流程列表', 'Show workflows')}</TooltipContent>
              </Tooltip>

              <div className="lg:hidden w-32 sm:w-40">
                <SimpleSelect
                  className="h-8 text-xs font-medium"
                  value={draft.id}
                  onValueChange={onSelect}
                  options={workflows.map((w) => ({ value: w.id, label: w.name }))}
                />
              </div>

              {parentNavStack.length > 0 && (
                <button
                  type="button"
                  onClick={async () => {
                    if (dirty || codeDirty) {
                      const saved = await handleSave()
                      if (!saved) return
                    }
                    const prev = parentNavStack[parentNavStack.length - 1]
                    setParentNavStack((s) => s.slice(0, -1))
                    onSelect(prev.id)
                  }}
                  className="inline-flex items-center gap-1 h-7 px-2 rounded-lg bg-[#eef2ff] hover:bg-[#e0e7ff] border border-[#c7d2fe] text-[11px] font-medium text-[#4338ca] shrink-0 transition"
                  title={`返回上级流程「${parentNavStack[parentNavStack.length - 1].name}」`}
                >
                  <ArrowLeft className="w-3 h-3" />
                  <span className="max-w-[110px] truncate">{parentNavStack[parentNavStack.length - 1].name}</span>
                </button>
              )}

              <input
                className="bg-transparent text-[14.5px] font-semibold text-[#18181b] focus:outline-none focus:bg-[#f4f5f8] rounded-xl px-2 py-1 min-w-[90px] flex-1 max-w-[260px] transition"
                title={draft.name}
                value={draft.name}
                onChange={(e) => patchDraft({ name: e.target.value })}
              />

              {/* 3-Mode Synchronized View Switcher: Steps <-> Split Linkage <-> Code */}
              <div
                className="inline-flex items-center p-0.5 rounded-xl bg-[#f1f3f7] border border-[#e3e6ee] shrink-0"
                title="步骤流、分屏联动与 Python 代码实时同体同步"
              >
                {[
                  { id: 'steps' as const, label: tr('步骤流', 'Steps'), icon: Layers },
                  { id: 'split' as const, label: tr('分屏联动','Split'), icon: Columns2 },
                  { id: 'code' as const, label: tr('代码', 'Code'), icon: Code2 },
                ].map((m) => {
                  const MIcon = m.icon
                  const active = viewMode === m.id
                  return (
                    <button
                      key={m.id}
                      type="button"
                      onClick={() => handleSwitchView(m.id)}
                      className={cn(
                        'inline-flex items-center gap-1.5 px-2.5 py-1 rounded-[9px] text-[11.5px] font-medium transition-all',
                        active
                          ? 'bg-white text-[#1d4ed8] shadow-[0_1px_3px_rgba(15,23,42,0.1)]'
                          : 'text-[#64748b] hover:text-[#18181b]'
                      )}
                    >
                      <MIcon className="w-3.5 h-3.5" />
                      <span>{m.label}</span>
                    </button>
                  )
                })}
              </div>

              {(saving || dirty || autoSavedAt) && (
                <span className="shrink-0 text-xs text-slate-500" role="status"
                  title={saving || dirty ? '正在自动保存' : `已保存 ${autoSavedAt}`}>
                  {saving || dirty ? <Loader2 size={13} className="animate-spin" /> : <Check size={14} />}
                </span>
              )}
            </div>

            {/* Right Execution & Utility Actions */}
            <div className="flex items-center gap-1.5 flex-wrap">
              <Popover open={mobileActions} onOpenChange={setMobileActions}>
                <PopoverTrigger asChild>
                  <Button variant="outline" size="sm" className="lg:hidden" aria-label="更多流程操作">更多<ChevronDown size={13}/></Button>
                </PopoverTrigger>
                <PopoverContent align="start" className="w-44 grid gap-1">
                  {[
                    {label:tr('新建流程', 'New workflow'), action:() => handleCreateWorkflow(false)},
                    {label:tr('新建组件', 'New component'), action:() => handleCreateWorkflow(true)},
                    {label:tr('导入流程', 'Import'), action:() => fileInputRef.current?.click()},
                    {label:'导出流程', action:handleExportJson},
                    {label:'流程设置', action:() => setShowSettings(true)},
                    {label:'流程体检', action:runDiagnosis},
                  ].map(({label,action}) => <button key={label} className="text-left rounded-lg p-2 text-xs hover:bg-slate-100"
                    onClick={() => {setMobileActions(false); void action()}}>{label}</button>)}
                </PopoverContent>
              </Popover>
              <div className="hidden lg:flex items-center gap-1">
              <Tooltip>
                <TooltipTrigger asChild>
                  <Button variant="ghost" size="iconSm" onClick={handleExportJson}>
                    <Download className="w-3.5 h-3.5" />
                  </Button>
                </TooltipTrigger>
                <TooltipContent>{tr('导出流程 JSON', 'Export JSON')}</TooltipContent>
              </Tooltip>
              <Button variant="ghost" size="sm" onClick={() => setShowSettings(true)}>
                <Settings2 className="w-3.5 h-3.5" /> {tr('设置', 'Settings')}
              </Button>
              <Button variant="ghost" size="sm" onClick={runDiagnosis} disabled={diagBusy}>
                {diagBusy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <ShieldAlert className="w-3.5 h-3.5 text-[#16a34a]" />}
                {tr('体检', 'Check')}
                {diag && (diag.summary.errors > 0 || diag.summary.warnings > 0) && (
                  <Badge variant={diag.summary.errors > 0 ? 'rose' : 'amber'} className="ml-0.5 font-mono">
                    {diag.summary.errors + diag.summary.warnings}
                  </Badge>
                )}
              </Button>

              </div>
              <Button variant="secondary" size="sm" onClick={() => handleSave()} disabled={saving} className="ml-0.5">
                {saving ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Save className="w-3.5 h-3.5" />} {tr('保存','Save')}
              </Button>
              {!isCurrentWfRunning && <>
              <Button
                variant="outline"
                size="sm"
                onClick={() => launchRun({ debug_mode: true, pause_on_error: true })}
                title="调试运行：自动收起主窗变成悬浮调试条，人工动键鼠即刻断点，支持接管续录"
              >
                <Bug className="w-3.5 h-3.5 text-[#b45309]" /> {tr('调试', 'Debug')}
              </Button>
              <Button variant="brand" size="sm" onClick={() => launchRun({})}>
                <Play className="w-3.5 h-3.5 fill-current" /> {tr('运行', 'Run')}
              </Button>
              </>}
              <Tooltip>
                <TooltipTrigger asChild>
                  <Button variant="ghost" size="iconSm" onClick={() => setShowInspector((v) => !v)}>
                    <PanelRight className={cn('w-4 h-4', showInspector && 'text-[#2563eb]')} />
                  </Button>
                </TooltipTrigger>
                <TooltipContent>{showInspector ? '收起右侧属性面板' : '展开右侧属性面板'}</TooltipContent>
              </Tooltip>
            </div>
          </div>

          {/* Live Interactive Debugger Control Ribbon */}
          {isCurrentWfRunning && activeRun && (
            <RunToolbar key={activeRun.run_id} run={activeRun} openApprovals={onOpenApprovals}
              dirty={dirty || codeDirty} save={handleSave} notify={onNotify}
              follow={followRun} setFollow={setFollowRun}
              locate={id => {
                const path = findStepBreadcrumb(draft.steps, id)
                if (viewMode !== 'steps' || window.innerWidth < 1280) setShowInspector(false)
                if (path) setCollapsedIds(prev => {
                  const next = new Set(prev)
                  path.slice(0, -1).forEach(({ step }) => next.delete(step.id))
                  return next
                })
                setSelectedStepId(id)
                setFlowScrollTick(t => t + 1)
                setCodeFocusTick(t => t + 1)
              }}
            />
          )}

          {/* 运行结束后残留状态的手动复位入口（异常/完成想回到干净画布时使用） */}
          {!isCurrentWfRunning && Object.keys(stepStates).length > 0 && (
            <div className="px-4 py-1.5 bg-[#f8fafc] border-b border-[#e5e7ef] flex items-center justify-between gap-2">
              <span className="text-[11px] text-[#64748b] truncate">已保留上次运行的耗时与状态标记</span>
              <Button variant="ghost" size="xs" onClick={onClearRunStates}>
                <RotateCcw className="w-3 h-3" /> 清除运行状态
              </Button>
            </div>
          )}

          {/* Unified Recording & Flow Action Bar */}
          <div className={cn('record-strip px-4 py-2 bg-[#fafbfd] border-b border-[#e5e7ef] space-y-2',
            isCurrentWfRunning && !activeRun?.paused && !recording && !packMode && 'hidden')}>
            <div className="flex items-center gap-2 flex-wrap">
              {(!isCurrentWfRunning || recording) && <Button
                variant={recording ? 'record' : 'recordSoft'}
                size="sm"
                onClick={() => toggleRecording(false)}
              >
                {recording ? <Square className="w-3.5 h-3.5 fill-current" /> : <CircleDot className="w-3.5 h-3.5" />}
                {recording ? (recSaveFailed ? tr('重试保存', 'Retry save') : tr('完成并保存', 'Finish and save')) : tr('开始录制', 'Record')}
              </Button>}

              {recording && (
                <>
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={recSaveFailed}
                    onClick={() => (recPaused ? api.recorderResume() : api.recorderPause()).catch(e => onNotify(e.message, 'error'))}
                  >
                    {recPaused ? <Play className="w-3.5 h-3.5" /> : <Pause className="w-3.5 h-3.5" />}
                    {recPaused ? tr('继续录', 'Resume') : tr('暂停', 'Pause')}
                  </Button>
                  <Button variant="ghost" size="sm" onClick={() => toggleRecording(true)}>
                    {tr('放弃', 'Discard')}
                  </Button>
                </>
              )}

              {!recording && <Button variant="outline" size="sm" onClick={onInspect}><ScanEye size={14}/>{tr("拾取工具","Inspector")}</Button>}
              {!isCurrentWfRunning && !recording && draft.steps.length > 0 && (
                <Button
                  variant="tonalBlue"
                  size="sm"
                  onClick={() =>
                    launchRun({
                      stop_after_step_id: selectedStepId || draft.steps[draft.steps.length - 1]?.id,
                      then_record: true,
                    })
                  }
                  title="自动把前置步骤跑完后，原地无缝接着录后续步骤"
                >
                  <Play className="w-3 h-3 fill-current" />
                  <span>{tr('跑完接录', 'Run & record')}</span>
                </Button>
              )}

              {!isCurrentWfRunning && viewMode !== 'code' && !recording && !packMode && (
                <WorkflowAssistant key={draft.id} target={selectedStep?.name}
                  editor={{
                    steps: draft.steps,
                    selectedId: selectedStep?.id ?? null,
                    apply(change) {
                      if (change.base !== draftRef.current?.steps) throw new Error('流程已更新，请重新发送指令')
                      if (change.history || change.steps !== change.base) {
                        if (codeDirty || codeSyncing || codeSyncError) throw new Error('请先完成代码同步')
                        if (isCurrentWfRunning) throw new Error('运行结束后可应用修改')
                        if (change.history === 'undo') {
                          if (!undoStack.length) throw new Error('暂无可撤销的操作')
                          handleUndo()
                          return
                        }
                        if (change.history === 'redo') {
                          if (!redoStack.length) throw new Error('暂无可重做的操作')
                          handleRedo()
                          return
                        }
                        commitSteps(change.steps, { immediateCode: true })
                      }
                      if (change.folds.size) setCollapsedIds(prev => {
                        const next = new Set(prev)
                        change.folds.forEach((fold, id) => { if (fold) next.add(id); else next.delete(id) })
                        return next
                      })
                      if (change.focus) {
                        setSelectedStepId(change.focus)
                        setFlowScrollTick(t => t + 1)
                        if (viewMode === 'split') setCodeFocusTick(t => t + 1)
                        if (change.inspect && viewMode === 'steps') setShowInspector(true)
                      } else if (selectedStepId && !findStepInTree(change.steps, selectedStepId)) {
                        setSelectedStepId(null)
                      }
                    },
                  }}
                  onApply={(plan, replace) => {
                    if (codeDirty || codeSyncError) throw new Error('请先同步代码修改')
                    const next = applyDraft(draft.steps, plan.steps, selectedStep?.id ?? null, replace)
                    commitSteps(next, { immediateCode: true })
                    setSelectedStepId(plan.steps[0].id)
                    setFlowScrollTick(t => t + 1)
                    onNotify('已应用草稿，可用 Ctrl+Z 撤销', 'success')
                  }} />
              )}
              <ActionPickerPopover
                title="向流程末尾插入步骤"
                onSelect={(t) => flowCallbacks.onInsertAt(null, null, t)}
                trigger={
                  <Button variant="outline" size="sm">
                    <Plus className="w-3.5 h-3.5 text-[#2563eb]" /> {tr('插入步骤', 'Add step')}
                  </Button>
                }
              />

              {viewMode !== 'code' && !recording && draft.steps.length > 0 && (
                <Button
                  variant={packMode ? 'tonalBlue' : 'outline'}
                  size="sm"
                  onClick={() => {
                    if (packMode) {
                      setPackMode(false)
                      setPackIds([])
                    } else {
                      setPackMode(true)
                      setPackIds([])
                      onNotify('多选模式已开启：勾选步骤后可打包成循环/条件分支，或批量启停/删除', 'info')
                    }
                  }}
                  title="多选平铺步骤，一键打包进循环/条件容器或批量操作"
                >
                  <Repeat className="w-3.5 h-3.5 text-[#059669]" />
                  {packMode ? tr('退出多选', 'Exit selection') : tr('多选编排', 'Select')}
                </Button>
              )}

              {viewMode !== 'code' && !recording && !packMode && draft.steps.length > 0 && (
                <Popover open={waitMenu} onOpenChange={setWaitMenu}>
                  <PopoverTrigger asChild>
                    <Button variant="outline" size="sm" disabled={codeDirty || codeSyncing || !!codeSyncError}>
                      <Zap className="w-3.5 h-3.5 text-[#d97706]" /> {tr('精简等待', 'Optimize waits')}
                    </Button>
                  </PopoverTrigger>
                  <PopoverContent align="end" className="w-72 space-y-1">
                    {waitPlans.map(plan => (
                      <button key={plan.label} type="button" disabled={!plan.count}
                        className="block text-left w-full rounded-lg px-3 py-2 hover:bg-blue-50 disabled:opacity-50 disabled:hover:bg-transparent"
                        onClick={() => {
                          commitSteps(plan.steps, { immediateCode: true })
                          if (selectedStepId) setSelectedStepId(plan.focus.get(selectedStepId) ?? selectedStepId)
                          setWaitMenu(false)
                          onNotify(tr(`已更新 ${plan.count} 处等待，可撤销`, `Updated ${plan.count} waits. Undo is available.`), 'success')
                        }}>
                        <span className="flex justify-between text-xs font-semibold">{plan.label}<span>{plan.count}</span></span>
                        <span className="text-[11px] text-slate-500">{plan.hint}</span>
                      </button>
                    ))}
                    <p className="border-t px-3 pt-2 pb-1 text-[11px] text-slate-500">
                      {tr('包含循环和分支。跳过禁用、断点、注释和随机等待。', 'Includes loops and branches. Skips disabled steps, breakpoints, comments and random delays.')}
                    </p>
                  </PopoverContent>
                </Popover>
              )}

              {!isCurrentWfRunning && <Popover>
                <PopoverTrigger asChild>
                  <Button variant="ghost" size="sm" className="ml-auto">
                    <SlidersHorizontal className="w-3.5 h-3.5" />
                    <span className="hidden md:inline">{tr('录制偏好', 'Recorder')}</span>
                  </Button>
                </PopoverTrigger>
                <PopoverContent align="end" className="w-72 p-3.5 space-y-3">
                  <div className="text-xs font-semibold text-[#18181b]">{tr('录制偏好', 'Recorder')}</div>
                  <div className="space-y-2.5 text-xs">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-[#3f3f46]">{tr('保留停顿', 'Keep pauses')}</span>
                      <Switch
                        checked={recOpts.record_delays}
                        onCheckedChange={(v) => setRecOpts({ ...recOpts, record_delays: v })}
                      />
                    </div>
                    {recOpts.record_delays && (
                      <label className="flex items-center justify-between gap-2 text-zinc-600">
                        {tr('停顿方式', 'Pause mode')}
                        <select className="rounded-md border border-zinc-200 bg-white px-2 py-1"
                          value={recOpts.delay_mode}
                          onChange={e => setRecOpts({ ...recOpts, delay_mode: e.target.value === 'inline' ? 'inline' : 'wait_step' })}>
                          <option value="wait_step">{tr('独立等待步骤', 'Separate wait')}</option>
                          <option value="inline">{tr('合入下一步', 'Before next step')}</option>
                        </select>
                      </label>
                    )}
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-[#3f3f46]">{tr('记录窗口切换', 'Track windows')}</span>
                      <Switch
                        checked={recOpts.auto_window_activate}
                        onCheckedChange={(v) => setRecOpts({ ...recOpts, auto_window_activate: v })}
                      />
                    </div>
                    <details className="af-fold">
                      <summary>{tr('截图与定位', 'Screenshots and positioning')}</summary>
                    <div className="flex items-center justify-between gap-2 mt-3 mb-3">
                      <span className="text-[#3f3f46]">{tr('保存点击截图', 'Capture clicks')}</span>
                      <Switch
                        checked={recOpts.capture_thumbnails}
                        onCheckedChange={(v) => setRecOpts({ ...recOpts, capture_thumbnails: v })}
                      />
                    </div>
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-[#3f3f46]">{tr('相对窗口定位', 'Relative to window')}</span>
                      <Switch
                        checked={recOpts.use_relative_coords}
                        onCheckedChange={(v) => setRecOpts({ ...recOpts, use_relative_coords: v })}
                      />
                    </div>
                    </details>
                  </div>
                </PopoverContent>
              </Popover>}

              <span className="text-[11px] font-mono text-[#94a3b8] tabular-nums hidden sm:inline">
                {totalStepCount} {tr('步','steps')}
              </span>
            </div>

            {/* Upgraded Multi-Select Batch Action Banner */}
            {packMode && viewMode !== 'code' && (
              <div className="px-3.5 py-2 rounded-xl bg-[#eff6ff] border border-[#bfdbfe] flex items-center justify-between gap-2 text-xs flex-wrap">
                <span className="text-[#1e3a8a] font-medium">
                  已选 <strong className="font-mono">{packIds.length}</strong> 步 — 空白处拖拽框选 · Shift 点击加选 · Ctrl/⌘+A 全选 · 拖动任意选中项整体移动 · Esc 逐级退出
                </span>
                <div className="flex items-center gap-1.5 flex-wrap">
                  <Button
                    variant="outline"
                    size="xs"
                    onClick={() => setPackIds(collectAllStepIds(draft.steps))}
                    title="全选所有层级步骤 (Ctrl/⌘+A)"
                  >
                    <Check className="w-3 h-3 text-[#2563eb]" /> 全选
                  </Button>
                  <Button
                    variant="ghost"
                    size="xs"
                    disabled={packIds.length === 0}
                    onClick={() => setPackIds([])}
                    title="清空选择 (Esc)"
                  >
                    清空
                  </Button>
                  <Button
                    variant="outline"
                    size="xs"
                    disabled={packIds.length === 0}
                    onClick={handleExtractSelectedAsComponent}
                    title="将选中的连续步骤抽离成一个独立可复用组件流程，并在此处替换为「调用子流程」"
                  >
                    <Blocks className="w-3 h-3 text-[#4338ca]" /> 抽离为组件
                  </Button>
                  <Button
                    variant="outline"
                    size="xs"
                    disabled={packIds.length === 0}
                    onClick={() => handlePackSelectedIntoContainer('loop_list')}
                  >
                    <Repeat className="w-3 h-3 text-[#059669]" /> 遍历卡片循环
                  </Button>
                  <Button
                    variant="outline"
                    size="xs"
                    disabled={packIds.length === 0}
                    onClick={() => handlePackSelectedIntoContainer('loop')}
                  >
                    <Repeat className="w-3 h-3 text-[#6d28d9]" /> 通用循环
                  </Button>
                  <Button
                    variant="outline"
                    size="xs"
                    disabled={packIds.length === 0}
                    onClick={() => handlePackSelectedIntoContainer('condition_if')}
                  >
                    <GitBranch className="w-3 h-3 text-[#d97706]" /> 条件 IF
                  </Button>
                  <Button variant="outline" size="xs" disabled={!packIds.length} onClick={() => handlePackSelectedIntoContainer('step_group')}>组成步骤组</Button>
                  <Button variant="outline" size="xs" disabled={!packIds.length} onClick={() => handlePackSelectedIntoContainer('random_choice')}>随机入口</Button>
                  <Button
                    variant="outline"
                    size="xs"
                    disabled={packIds.length === 0}
                    onClick={handleBatchToggleEnabled}
                  >
                    <Power className="w-3 h-3 text-[#16a34a]" /> 启/禁
                  </Button>
                  <Button
                    variant="destructive"
                    size="xs"
                    disabled={packIds.length === 0}
                    onClick={handleBatchDelete}
                  >
                    <Trash2 className="w-3 h-3" /> {tr('删除', 'Delete')}
                  </Button>
                  <Button
                    variant="ghost"
                    size="xs"
                    onClick={() => {
                      setPackMode(false)
                      setPackIds([])
                    }}
                  >
                    取消
                  </Button>
                </div>
              </div>
            )}

            {/* Active Recording Banner */}
            {recording && (
              <div className="flex items-center gap-3 rounded-lg border border-zinc-200 bg-white px-3 py-2 text-xs text-zinc-600 flex-wrap">
                <div className="flex items-center gap-2 shrink-0 font-medium text-zinc-900" role="status">
                  <span className={cn('size-2 rounded-full ring-4', recPaused ? 'bg-amber-500 ring-amber-50' : 'bg-red-500 ring-red-50')} />
                  {recSaveFailed ? tr('保存失败，请重试', 'Retry save') : recPaused ? tr('已暂停', 'Paused') : tr('录制中', 'Recording')} · {recCount} {tr('步','steps')}
                </div>
                {!recSaveFailed && recScope.branch !== 'main' && (
                  <button type="button" className="rounded-md bg-blue-50 px-2 py-1 text-blue-700 hover:bg-blue-100"
                    onClick={() => api.recorderScope('pop').catch(e => onNotify(e.message, 'error'))}>
                    {recScope.branch === 'loop' ? '循环' : recScope.branch === 'else' ? '否则' : '条件满足'} · 返回上层
                  </button>
                )}
                <span className="flex-1 truncate min-w-24" title={recLastStep}>
                  {recLastStep || tr('请在目标窗口操作', 'Interact with the target window')}
                </span>
                {!!Object.keys(recLiveVars).length && <span>{Object.keys(recLiveVars).length} 个变量</span>}
                <button type="button" disabled={!recCount || recSaveFailed} onClick={() => api.recorderUndo().catch(e => onNotify(e.message, 'error'))}
                  className="inline-flex items-center gap-1 rounded-md px-2 py-1 hover:bg-zinc-100 disabled:opacity-40">
                  <RotateCcw className="size-3" /> {tr('撤销录制', 'Undo')}
                </button>
                {!recPaused && <span className="text-zinc-400">{tr('Esc 完成', 'Esc to finish')}</span>}
              </div>
            )}
          </div>

          {/* Main Workspace Area: Steps Flow / Resizable Split Linkage / Code Editor + Inspector */}
          <div className="flex-1 flex min-h-0 relative">
            <div ref={splitContainerRef} className="flex-1 flex flex-col min-w-0 min-h-0">
              <div className="flex-1 flex min-w-0 min-h-0">
                {/* Step Flow Canvas (visible in 'steps' and 'split') */}
                {(viewMode === 'steps' || viewMode === 'split') && (
                  <div
                    className="flex flex-col min-w-0 min-h-0"
                    style={viewMode === 'split' ? { width: `${splitRatio}%` } : { flex: 1 }}
                  >
                    <StepFlowCanvas
                      collapsedIds={collapsedIds}
                      setCollapsedIds={setCollapsedIds}
                      key={draft.id}
                      workflow={draft}
                      allWorkflows={workflows}
                      selectedStepId={selectedStepId}
                      hoveredCodeStepId={viewMode === 'split' ? hoveredCodeStepId : null}
                      activeRunningStepId={activeRunningStepId} followRun={followRun}
                      scrollToStepTick={flowScrollTick}
                      stepStates={stepStates}
                      diagnostics={diag?.issues || []}
                      packMode={packMode}
                      packIds={packIdSet}
                      canUndo={undoStack.length > 0}
                      canRedo={redoStack.length > 0}
                      isSplitView={viewMode === 'split'}
                      onUndo={handleUndo}
                      onRedo={handleRedo}
                      onStartRecording={() => toggleRecording(false)}
                      onOpenBlueprints={onOpenBlueprints}
                      onSwitchToCode={() => handleSwitchView('code')}
                      callbacks={flowCallbacks}
                    />
                  </div>
                )}

                {/* Draggable Resizer Handle in Split View */}
                {viewMode === 'split' && (
                  <div
                    onMouseDown={startSplitResize}
                    title="左右拖拽调整步骤流与代码面板宽度"
                    className="group/resizer relative w-1.5 shrink-0 cursor-col-resize bg-[#e5e7ef] hover:bg-[#3b82f6]/40 transition-colors flex items-center justify-center z-10"
                  >
                    <span className="w-[3px] h-9 rounded-full bg-[#cbd5e1] group-hover/resizer:bg-[#2563eb] transition-colors" />
                  </div>
                )}

                {/* Live Python Code Editor (visible in 'split' and 'code') */}
                {(viewMode === 'split' || viewMode === 'code') && (
                  <div className="flex-1 min-w-0 min-h-0 flex flex-col">
                    <React.Suspense fallback={<div className="p-4 text-xs text-slate-500">载入中…</div>}>
                      <ScriptModeEditor
                        code={codeText}
                        cdpUrl={draft.settings.cdp_url}
                        steps={draft.steps}
                        stepCount={totalStepCount}
                        selectedStepId={selectedStepId}
                        hoveredStepId={viewMode === 'split' ? hoveredFlowStepId : null}
                        activeRunningStepId={activeRunningStepId} followRun={followRun}
                        stepStates={stepStates}
                        focusStepTick={codeFocusTick}
                        compactToolbar={viewMode === 'split'}
                        syncError={codeSyncError}
                        syncing={codeSyncing}
                        onChange={handleCodeChange}
                        onSyncNow={() => {
                          syncCodeIntoDraft(true).then((ok) => {
                            if (ok) onNotify('代码已同步到步骤流并规范格式化', 'success')
                          })
                        }}
                        onToggleBreakpoint={async (sid) => {
                          const cur = draftRef.current
                          if (!cur) return
                          const nextSteps = updateStepInTree(cur.steps, sid, (s) => ({ ...s, breakpoint: !s.breakpoint }))
                          commitSteps(nextSteps, { immediateCode: !codeDirty })
                          setSelectedStepId(sid)
                        }}
                        onCursorStepChange={(sid) => {
                          if (!sid) return
                          setSelectedStepId(sid)
                          if (viewModeRef.current === 'split') {
                            setFlowScrollTick((t) => t + 1)
                          }
                        }}
                        onHoverStepChange={(sid) => {
                          if (viewModeRef.current === 'split') {
                            setHoveredCodeStepId(sid)
                          }
                        }}
                        onInspectStep={(sid) => {
                          setSelectedStepId(sid)
                          setShowInspector(true)
                        }}
                        onNotify={onNotify}
                      />
                    </React.Suspense>
                  </div>
                )}
              </div>

              {diagnosticsDrawer}
            </div>

            {/* Right Step Inspector — Docked in Steps mode on xl+, clean slide-over drawer in Split/Code or narrow screens */}
            {showInspector && (
              <>
                <div
                  className={cn(
                    isCurrentWfRunning ? 'absolute' : 'fixed',
                    'inset-0 z-30 bg-slate-900/15 backdrop-blur-[1px]',
                    viewMode === 'steps' && 'xl:hidden'
                  )}
                  onClick={() => setShowInspector(false)}
                />
                <div
                  className={cn(
                    isCurrentWfRunning ? 'absolute top-0 max-w-[92%]' : 'fixed top-14 max-w-[92vw]',
                    'right-0 bottom-0 z-40 shrink-0 border-l border-[#e5e7ef] bg-white shadow-2xl flex flex-col',
                    // `relative` (not `static`) so the drag handle anchors to the panel itself
                    viewMode === 'steps' && 'xl:relative xl:top-0 xl:right-auto xl:bottom-auto xl:z-auto xl:shadow-none'
                  )}
                  style={{ width: inspectorWidth }}
                >
                  {/* Width drag handle, same look as the other resizers */}
                  <div
                    onMouseDown={startPanelResize('right')}
                    title="左右拖拽调整检查器宽度"
                    className="group/resizer absolute top-0 left-0 bottom-0 w-1.5 cursor-col-resize hover:bg-[#3b82f6]/40 transition-colors flex items-center justify-center z-10"
                  >
                    <span className="w-[3px] h-9 rounded-full bg-transparent group-hover/resizer:bg-[#2563eb] transition-colors" />
                  </div>
                  <React.Suspense fallback={<div className="p-4 text-xs text-slate-500">载入中…</div>}>
                    <StepInspector
                      step={selectedStep}
                      onLink={(steps, id) => {
                        commitSteps(steps)
                        setSelectedStepId(id)
                        setFlowScrollTick(t => t + 1)
                      }}
                      stepState={selectedStep ? stepStates[selectedStep.id] : undefined}
                      workflow={draft}
                      allWorkflows={workflows}
                      onClose={() => setShowInspector(false)}
                      onSelectStep={(sid) => {
                        setSelectedStepId(sid)
                        setFlowScrollTick((t) => t + 1)
                        setCodeFocusTick((t) => t + 1)
                      }}
                      onOpenCode={handleOpenCodeForStep}
                      onOpenSubWorkflow={handleOpenSubWorkflow}
                      onCreateSubWorkflow={handleCreateAndBindComponent}
                      onChange={(updated) => {
                        const nextSteps = updateStepInTree(draft.steps, updated.id, () => updated)
                        commitSteps(nextSteps, { pushHistory: false })
                      }}
                      onRunFromHere={(sid) => launchRun({ debug_mode: true, pause_on_error: true, start_from_step_id: sid })}
                      onRunToHere={(sid) => launchRun({ debug_mode: true, pause_on_error: true, stop_after_step_id: sid })}
                      onReplayThenRecordAfter={(sid) => launchRun({ stop_after_step_id: sid, then_record: true })}
                      onInsertBefore={(sid, stepType, customParams) => {
                        const ns = createNewStep(stepType)
                        if (customParams) ns.params = { ...ns.params, ...customParams }
                        // 必须插到目标步骤真正所在的位置：嵌套在循环/条件里的输入框，
                        // 若插到主流程末尾，取数步骤会在循环之后才执行，变量永远取不到。
                        const loc = findStepLocation(draft.steps, sid)
                        const next = loc
                          ? insertStepAtLocation(draft.steps, loc.parentId, loc.branch, ns, loc.index)
                          : [...draft.steps, ns]
                        commitSteps(next, { immediateCode: true })
                        setSelectedStepId(ns.id)
                        onNotify(`已在当前步骤前插入「${ns.name}」`, 'success')
                      }}
                      onNotify={onNotify}
                    />
                  </React.Suspense>
                </div>
              </>
            )}
          </div>
        </div>
      )}

      {/* Workflow Settings Modal */}
      {showSettings && draft && (
        <div
          className="fixed inset-0 z-50 bg-slate-900/35 backdrop-blur-sm flex items-center justify-center p-4"
          onClick={() => setShowSettings(false)}
        >
          <div className="af-modal w-full max-w-2xl max-h-[88vh] flex flex-col overflow-hidden" onClick={(e) => e.stopPropagation()}>
            <div className="px-5 py-3.5 border-b border-[#f0f1f5] flex items-center justify-between">
              <h3 className="text-[15px] font-semibold text-[#18181b]">流程运行参数与触发配置</h3>
              <button onClick={() => setShowSettings(false)} className="p-1.5 rounded-lg hover:bg-[#f4f5f8] text-[#71717a]">
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="p-5 overflow-y-auto space-y-5 text-sm">
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="af-label">分类</label>
                  <input className="af-input" value={draft.category} onChange={(e) => patchDraft({ category: e.target.value })} />
                </div>
                <div>
                  <label className="af-label">全局启动快捷键（如 ctrl+alt+1）</label>
                  <input className="af-input font-mono" value={draft.hotkey || ''} onChange={(e) => patchDraft({ hotkey: e.target.value })} />
                </div>
              </div>
              <div>
                <label className="af-label">流程说明</label>
                <input className="af-input" value={draft.description} onChange={(e) => patchDraft({ description: e.target.value })} />
              </div>

              <div className="p-4 rounded-xl bg-[#fafafa] border border-[#e4e4e7] space-y-3.5">
                <div className="text-xs font-semibold text-[#18181b]">拟真操控与稳定性保护</div>
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="af-label">鼠标移动速度 ({draft.settings.mouse_speed}x)</label>
                    <input
                      type="range"
                      min={0}
                      max={3}
                      step={0.1}
                      className="w-full accent-[#1a73e8]"
                      value={draft.settings.mouse_speed}
                      onChange={(e) => patchDraft({ settings: { ...draft.settings, mouse_speed: Number(e.target.value) } })}
                    />
                  </div>
                  <div>
                    <label className="af-label">步间默认延迟 (ms)</label>
                    <input
                      type="number"
                      className="af-input font-mono"
                      value={draft.settings.default_delay_ms}
                      onChange={(e) => patchDraft({ settings: { ...draft.settings, default_delay_ms: Number(e.target.value) } })}
                    />
                  </div>
                </div>
                <div className="grid grid-cols-2 sm:grid-cols-3 gap-3 pt-1 text-xs">
                  <label className="flex items-center justify-between gap-2 p-2 rounded-lg bg-white border border-[#e4e4e7]">
                    <span>贝塞尔拟真轨迹</span>
                    <Switch
                      checked={draft.settings.human_like}
                      onCheckedChange={(v) => patchDraft({ settings: { ...draft.settings, human_like: v } })}
                    />
                  </label>
                  <label className="flex items-center justify-between gap-2 p-2 rounded-lg bg-white border border-[#e4e4e7]">
                    <span>{tr('录制目标检查与自动等待', 'Recorded targets and auto waits')}</span>
                    <Switch
                      checked={draft.settings.smart_pacing !== false}
                      onCheckedChange={(v) => patchDraft({ settings: { ...draft.settings, smart_pacing: v } })}
                    />
                  </label>
                  <label className="flex items-center justify-between gap-2 p-2 rounded-lg bg-white border border-[#e4e4e7]">
                    <span>运行监控浮窗</span>
                    <Switch
                      checked={draft.settings.show_hud}
                      onCheckedChange={(v) => patchDraft({ settings: { ...draft.settings, show_hud: v } })}
                    />
                  </label>
                  <label className="flex items-center justify-between gap-2 p-2 rounded-lg bg-white border border-[#e4e4e7]">
                    <span>失败自动截屏</span>
                    <Switch
                      checked={draft.settings.screenshot_on_error}
                      onCheckedChange={(v) => patchDraft({ settings: { ...draft.settings, screenshot_on_error: v } })}
                    />
                  </label>
                  <label className="flex items-center justify-between gap-2 p-2 rounded-lg bg-white border border-[#e4e4e7]">
                    <span>左上角急停</span>
                    <Switch
                      checked={draft.settings.failsafe_corner}
                      onCheckedChange={(v) => patchDraft({ settings: { ...draft.settings, failsafe_corner: v } })}
                    />
                  </label>
                </div>

                <div className="grid grid-cols-2 gap-3 pt-1">
                  <div>
                    <label className="af-label">默认浏览器模式</label>
                    <SimpleSelect
                      className="text-xs"
                      value={draft.settings.browser_mode}
                      onValueChange={(v) => patchDraft({ settings: { ...draft.settings, browser_mode: v as any } })}
                      options={[
                        { value: 'cdp', label: 'CDP 智能接管本机浏览器' },
                        { value: 'persistent', label: '独立持久化浏览器' },
                      ]}
                    />
                  </div>
                  <div>
                    <label className="af-label">CDP 调试地址</label>
                    <input
                      className="af-input font-mono text-xs"
                      value={draft.settings.cdp_url}
                      onChange={(e) => patchDraft({ settings: { ...draft.settings, cdp_url: e.target.value } })}
                    />
                  </div>
                </div>

                <div className="grid grid-cols-3 gap-3 pt-3">
                  <div>
                    <label className="af-label">并发通道（防撞车）</label>
                    <SimpleSelect
                      className="text-xs"
                      value={draft.settings.concurrency_mode || 'auto'}
                      onValueChange={(v) => patchDraft({ settings: { ...draft.settings, concurrency_mode: v as any } })}
                      options={[
                        { value: 'auto', label: '智能识别（推荐）' },
                        { value: 'exclusive_desktop', label: '独占桌面键鼠' },
                        { value: 'parallel_background', label: '后台安全并发' },
                      ]}
                    />
                  </div>
                  <div>
                    <label className="af-label">排队优先级</label>
                    <SimpleSelect
                      className="text-xs"
                      value={String(draft.settings.priority ?? 5)}
                      onValueChange={(v) => patchDraft({ settings: { ...draft.settings, priority: Number(v) } })}
                      options={[
                        { value: '1', label: 'P1 紧急最高优' },
                        { value: '3', label: 'P3 高优先级' },
                        { value: '5', label: 'P5 普通（默认）' },
                        { value: '8', label: 'P8 低优后台' },
                      ]}
                    />
                  </div>
                  <div>
                    <label className="af-label">桌面繁忙策略</label>
                    <SimpleSelect
                      className="text-xs"
                      value={draft.settings.on_conflict || 'queue'}
                      onValueChange={(v) => patchDraft({ settings: { ...draft.settings, on_conflict: v as any } })}
                      options={[
                        { value: 'queue', label: '自动排队等待接力' },
                        { value: 'skip', label: '冲突直接跳过' },
                      ]}
                    />
                  </div>
                </div>
              </div>

              <div className="p-4 rounded-xl bg-[#fafafa] border border-[#e4e4e7] space-y-3">
                <div className="flex items-center justify-between">
                  <div className="text-xs font-semibold text-[#18181b]">网页交互与访问保护</div>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    className="text-[11px] h-7"
                    disabled={detectBusy}
                    onClick={async () => {
                      setDetectBusy(true)
                      try {
                        const r = await api.detectionReport(draft.settings.cdp_url || 'http://127.0.0.1:9222')
                        if (!r.risks.length) {
                          onNotify(`环境体检通过（得分 ${r.score}）：此结果不能保证平台允许自动化访问`, 'success')
                        } else {
                          onNotify(`环境体检得分 ${r.score}：${r.risks.slice(0, 2).join('；')}${r.risks.length > 2 ? ` 等 ${r.risks.length} 项` : ''}`, 'warn')
                        }
                      } catch (e: any) {
                        onNotify(`体检失败: ${e.message}`, 'error')
                      } finally {
                        setDetectBusy(false)
                      }
                    }}
                  >
                    {detectBusy ? <Loader2 className="w-3 h-3 animate-spin" /> : <ShieldCheck className="w-3 h-3" />} 环境体检
                  </Button>
                </div>
                <div>
                  <WorkflowChecks settings={draft.settings} change={settings=>patchDraft({settings})}/>
                  <label className="af-label mt-3" htmlFor="web-action-interval">网页动作最小间隔 (ms)</label>
                  <input id="web-action-interval" type="number" min={0} step={1} className="af-input font-mono text-xs"
                    value={draft.settings.web_action_interval_ms ?? 0}
                    onChange={e => patchDraft({ settings: { ...draft.settings,
                      web_action_interval_ms: Math.max(0, Math.round(Number(e.target.value))) } })}/>
                  <p className="mt-1 text-[11px] text-slate-500">按平台允许的频率设置，0 表示不额外等待。按相邻动作开始时间计算，包含加载耗时。</p>
                </div>
                <div>
                  <label className="af-label" htmlFor="web-action-limit">单次运行网页动作上限</label>
                  <input id="web-action-limit" type="number" min={0} step={1} className="af-input font-mono text-xs"
                    value={draft.settings.web_action_limit ?? 0}
                    onChange={e => patchDraft({ settings: { ...draft.settings,
                      web_action_limit: Math.max(0, Math.round(Number(e.target.value))) } })}/>
                  <p className="mt-1 text-[11px] text-slate-500">0 表示不限。网页操作和 HTTP 请求步骤共用次数，含循环、重试与子流程。单个动作可能发出多个请求。</p>
                </div>
                <div>
                  <label className="af-label" htmlFor="web-stop-text">网页停止提示词</label>
                  <textarea id="web-stop-text" rows={3} className="af-input text-xs"
                    placeholder={'请完成安全验证\n访问过于频繁'} value={draft.settings.web_stop_text || ''}
                    onChange={e => patchDraft({ settings: { ...draft.settings, web_stop_text: e.target.value } })}/>
                  <p className="mt-1 text-[11px] text-slate-500">每行一条，留空关闭。步骤间检查当前网页正文，命中任一条即停止本次运行，不自动重试。请使用完整提示，避免误匹配。图片和内嵌页面可能无法识别。</p>
                </div>
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="af-label">拟人感档位（行为判定）</label>
                    <SimpleSelect
                      className="text-xs"
                      value={draft.settings.human_level || (draft.settings.human_like ? 'medium' : 'off')}
                      onValueChange={(v) =>
                        patchDraft({
                          settings: { ...draft.settings, human_level: v as any, human_like: v !== 'off' },
                        })
                      }
                      options={[
                        { value: 'off', label: '关闭 · 内网/自建系统' },
                        { value: 'low', label: '低 · 有轨迹有停留' },
                        { value: 'medium', label: '中 · 默认（普通站点）' },
                        { value: 'high', label: '高 · 较慢' },
                      ]}
                    />
                  </div>
                  <div>
                    <label className="af-label">反检测档位（环境判定）</label>
                    <SimpleSelect
                      className="text-xs"
                      value={draft.settings.stealth_level || 'balanced'}
                      onValueChange={(v) => patchDraft({ settings: { ...draft.settings, stealth_level: v as any } })}
                      options={[
                        { value: 'off', label: '关闭 · 不加固' },
                        { value: 'balanced', label: '普通站点 · 指纹加固' },
                        { value: 'strict', label: '严格 · 禁用未受信事件' },
                      ]}
                    />
                  </div>
                </div>
                <div className="text-[11px] text-[#71717a] leading-relaxed">
                  请只操作获授权的页面，优先使用平台开放接口。环境体检无法预测账号限制。
                  当前页面或同源接口返回 HTTP 403 / 429 时，本次运行会停止。遇到验证请暂停并人工处理。
                </div>
              </div>

              <div>
                <label className="af-label">默认流程变量 JSON</label>
                <textarea
                  rows={3}
                  className="af-input font-mono text-xs"
                  value={varsJsonText}
                  onChange={(e) => {
                    setVarsJsonText(e.target.value)
                    setEditTick(t => t + 1)
                    setDirty(true)
                  }}
                />
              </div>

              <div className="space-y-2">
                <div className="flex items-center justify-between">
                  <label className="af-label">输入契约（被其他流程调用时只接收这些参数）</label>
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => {
                      const next: WorkflowInput[] = [
                        ...(draft.inputs || []),
                        { key: '', type: 'string', required: false, default: null, desc: '' },
                      ]
                      patchDraft({ inputs: next })
                    }}
                  >
                    <Plus className="w-3.5 h-3.5" /> 添加参数
                  </Button>
                </div>
                <div className="text-[11px] text-[#64748b] leading-relaxed">
                  声明后，本流程被调用时<b>只接收这里声明的参数</b>（不再继承父流程变量），在步骤里用{' '}
                  <code className="font-mono">{'{{in.参数名}}'}</code> 读取；必填缺失会在运行时直接报错，未声明的传参会被忽略并告警。
                </div>
                {(draft.inputs || []).map((inp, idx) => (
                  <div key={idx} className="p-2 rounded-lg border border-[#e4e6ed] space-y-1.5">
                    <div className="grid grid-cols-12 gap-1.5 items-center">
                      <input
                        className="af-input col-span-4 font-mono text-xs"
                        placeholder="参数名"
                        value={inp.key}
                        onChange={(e) => {
                          const next = [...(draft.inputs || [])]
                          next[idx] = { ...next[idx], key: e.target.value }
                          patchDraft({ inputs: next })
                        }}
                      />
                      <SimpleSelect
                        className="col-span-3 text-xs"
                        value={inp.type || 'string'}
                        onValueChange={(v) => {
                          const next = [...(draft.inputs || [])]
                          next[idx] = { ...next[idx], type: v as WorkflowInput['type'] }
                          patchDraft({ inputs: next })
                        }}
                        options={[
                          { value: 'string', label: '文本' },
                          { value: 'number', label: '数字' },
                          { value: 'boolean', label: '布尔' },
                          { value: 'json', label: 'JSON' },
                          { value: 'any', label: '任意' },
                        ]}
                      />
                      <label className="col-span-3 flex items-center gap-1 text-[11px] text-[#64748b]">
                        <input
                          type="checkbox"
                          checked={!!inp.required}
                          onChange={(e) => {
                            const next = [...(draft.inputs || [])]
                            next[idx] = { ...next[idx], required: e.target.checked }
                            patchDraft({ inputs: next })
                          }}
                        />
                        必填
                      </label>
                      <button
                        type="button"
                        className="col-span-2 flex justify-end"
                        onClick={() => patchDraft({ inputs: (draft.inputs || []).filter((_, i) => i !== idx) })}
                      >
                        <Trash2 className="w-3.5 h-3.5 text-rose-500" />
                      </button>
                    </div>
                    <div className="grid grid-cols-12 gap-1.5">
                      <input
                        className="af-input col-span-5 font-mono text-xs"
                        placeholder="默认值（可留空）"
                        value={
                          inp.default === null || inp.default === undefined
                            ? ''
                            : typeof inp.default === 'object'
                              ? JSON.stringify(inp.default)
                              : String(inp.default)
                        }
                        onChange={(e) => {
                          const next = [...(draft.inputs || [])]
                          next[idx] = { ...next[idx], default: e.target.value === '' ? null : e.target.value }
                          patchDraft({ inputs: next })
                        }}
                      />
                      <input
                        className="af-input col-span-7 text-xs"
                        placeholder="说明（给调用方看）"
                        value={inp.desc || ''}
                        onChange={(e) => {
                          const next = [...(draft.inputs || [])]
                          next[idx] = { ...next[idx], desc: e.target.value }
                          patchDraft({ inputs: next })
                        }}
                      />
                    </div>
                  </div>
                ))}
              </div>

              <div className="space-y-2">
                <div className="flex items-center justify-between">
                  <label className="af-label">输出契约（只有声明的变量会回传调用方）</label>
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => {
                      const next: WorkflowOutput[] = [...(draft.outputs || []), { key: '', desc: '' }]
                      patchDraft({ outputs: next })
                    }}
                  >
                    <Plus className="w-3.5 h-3.5" /> 添加输出
                  </Button>
                </div>
                <div className="text-[11px] text-[#64748b] leading-relaxed">
                  声明输入或输出契约后，本流程的内部变量<b>不会</b>再全量回写父流程，只有这里列出的变量会回传（也可用{' '}
                  <code className="font-mono">out.变量名</code> 写入）。
                </div>
                {(draft.outputs || []).map((out, idx) => (
                  <div key={idx} className="grid grid-cols-12 gap-1.5 items-center">
                    <input
                      className="af-input col-span-4 font-mono text-xs"
                      placeholder="变量名"
                      value={out.key}
                      onChange={(e) => {
                        const next = [...(draft.outputs || [])]
                        next[idx] = { ...next[idx], key: e.target.value }
                        patchDraft({ outputs: next })
                      }}
                    />
                    <input
                      className="af-input col-span-7 text-xs"
                      placeholder="说明"
                      value={out.desc || ''}
                      onChange={(e) => {
                        const next = [...(draft.outputs || [])]
                        next[idx] = { ...next[idx], desc: e.target.value }
                        patchDraft({ outputs: next })
                      }}
                    />
                    <button
                      type="button"
                      className="col-span-1 flex justify-end"
                      onClick={() => patchDraft({ outputs: (draft.outputs || []).filter((_, i) => i !== idx) })}
                    >
                      <Trash2 className="w-3.5 h-3.5 text-rose-500" />
                    </button>
                  </div>
                ))}
              </div>

              <div className="p-4 rounded-xl bg-[#f5f3ff] border border-[#ddd6fe] space-y-2">
                <div className="flex items-center gap-1.5 text-xs font-semibold text-[#6d28d9]">
                  <Webhook className="w-4 h-4" /> 外部 Webhook 唤醒地址
                </div>
                <div className="flex items-center gap-2">
                  <input readOnly className="af-input font-mono text-xs" value={webhookUrl} />
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => {
                      navigator.clipboard.writeText(webhookUrl)
                      setCopiedWebhook(true)
                      setTimeout(() => setCopiedWebhook(false), 1800)
                    }}
                  >
                    {copiedWebhook ? <Check className="w-3.5 h-3.5 text-[#16a34a]" /> : <Copy className="w-3.5 h-3.5" />} 复制
                  </Button>
                </div>
              </div>
            </div>
            <div className="px-5 py-3 border-t border-[#f0f1f5] flex justify-end gap-2 bg-[#fafbfd]">
              <Button variant="outline" size="sm" onClick={() => setShowSettings(false)}>
                关闭
              </Button>
              <Button
                variant="brand"
                size="sm"
                onClick={async () => {
                  await handleSave()
                  setShowSettings(false)
                }}
              >
                保存配置
              </Button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
