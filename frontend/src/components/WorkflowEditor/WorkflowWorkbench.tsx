import React, { useEffect, useRef, useState } from 'react'
import {
  Play,
  Bug,
  Save,
  Plus,
  Trash2,
  Copy,
  Code2,
  Layers,
  CircleDot,
  Square,
  Pause,
  Settings2,
  Search,
  ArrowUp,
  ArrowDown,
  Power,
  Download,
  Upload,
  Webhook,
  Check,
  Loader2,
  X,
  StepForward,
  FastForward,
  RotateCcw,
  SkipForward,
  CheckCircle2,
  XCircle,
  Smartphone,
  SlidersHorizontal,
  BookOpenCheck,
  ShieldAlert,
  AlertTriangle,
  Info,
  PanelLeft,
  PanelRight,
  Zap,
  GitBranch,
  Repeat,
  ChevronRight,
  Clock,
} from 'lucide-react'
import { api } from '../../api/client'
import { ACTION_MAP, createNewStep, getStepPresentation } from '../../constants/actions'
import type { ActiveRunInfo, StepExecState, Workflow, WorkflowDiagnosis, WorkflowStep } from '../../types'
import { StepInspector } from './StepInspector'
import { ScriptModeEditor } from './ScriptModeEditor'
import { ActionPickerPopover } from './ActionPickerPopover'
import { Button } from '../ui/button'
import { Badge } from '../ui/badge'
import { Popover, PopoverContent, PopoverTrigger } from '../ui/popover'
import { Switch } from '../ui/switch'
import { SimpleSelect } from '../ui/select'
import { Tooltip, TooltipContent, TooltipTrigger } from '../ui/tooltip'
import { getStepVisualMeta } from '../ui/BrandIcons'
import { cn } from '../../lib/utils'

interface Props {
  workflows: Workflow[]
  selectedId: string | null
  activeRun: ActiveRunInfo | null
  stepStates: Record<string, StepExecState>
  liveVars: Record<string, any>
  recorderTick: number
  onSelect: (id: string) => void
  onRefresh: () => Promise<void>
  onOpenBlueprints?: () => void
  onRunStarted: (runId: string) => void
  onNotify: (msg: string, level?: 'info' | 'success' | 'warn' | 'error') => void
}

function updateStepInTree(steps: WorkflowStep[], targetId: string, updater: (s: WorkflowStep) => WorkflowStep): WorkflowStep[] {
  return steps.map((s) => {
    if (s.id === targetId) return updater(s)
    return {
      ...s,
      children: s.children?.length ? updateStepInTree(s.children, targetId, updater) : [],
      else_children: s.else_children?.length ? updateStepInTree(s.else_children, targetId, updater) : [],
    }
  })
}

function deleteStepInTree(steps: WorkflowStep[], targetId: string): WorkflowStep[] {
  return steps
    .filter((s) => s.id !== targetId)
    .map((s) => ({
      ...s,
      children: s.children?.length ? deleteStepInTree(s.children, targetId) : [],
      else_children: s.else_children?.length ? deleteStepInTree(s.else_children, targetId) : [],
    }))
}

function findStepInTree(steps: WorkflowStep[], targetId: string): WorkflowStep | null {
  for (const s of steps) {
    if (s.id === targetId) return s
    const c1 = findStepInTree(s.children || [], targetId)
    if (c1) return c1
    const c2 = findStepInTree(s.else_children || [], targetId)
    if (c2) return c2
  }
  return null
}

function addChildStepInTree(
  steps: WorkflowStep[],
  parentId: string,
  branch: 'children' | 'else_children',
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

function countAllSteps(steps: WorkflowStep[]): number {
  let total = 0
  for (const s of steps) {
    total += 1
    if (s.children?.length) total += countAllSteps(s.children)
    if (s.else_children?.length) total += countAllSteps(s.else_children)
  }
  return total
}

/** 控制容器（判断/循环）的框架色调：一眼区分逻辑结构与普通操作 */
const CONTAINER_TONES: Record<
  string,
  { border: string; bg: string; header: string; headerBorder: string; text: string; rail: string }
> = {
  condition_if: {
    border: 'border-[#fde68a]',
    bg: 'bg-[#fffbeb]/40',
    header: 'bg-[#fffbeb]/80',
    headerBorder: 'border-[#fde68a]/80',
    text: 'text-[#b45309]',
    rail: 'bg-[#fcd34d]',
  },
  loop: {
    border: 'border-[#ddd6fe]',
    bg: 'bg-[#f5f3ff]/45',
    header: 'bg-[#f5f3ff]/85',
    headerBorder: 'border-[#ddd6fe]/80',
    text: 'text-[#6d28d9]',
    rail: 'bg-[#c4b5fd]',
  },
  loop_list: {
    border: 'border-[#bbf7d0]',
    bg: 'bg-[#f0fdf4]/45',
    header: 'bg-[#f0fdf4]/85',
    headerBorder: 'border-[#bbf7d0]/80',
    text: 'text-[#15803d]',
    rail: 'bg-[#86efac]',
  },
}

export const WorkflowWorkbench: React.FC<Props> = ({
  workflows,
  selectedId,
  activeRun,
  stepStates,
  liveVars,
  recorderTick,
  onSelect,
  onRefresh,
  onOpenBlueprints,
  onRunStarted,
  onNotify,
}) => {
  const [draft, setDraft] = useState<Workflow | null>(null)
  const [dirty, setDirty] = useState(false)
  const [saving, setSaving] = useState(false)
  const [selectedStepId, setSelectedStepId] = useState<string | null>(null)
  const [wfSearch, setWfSearch] = useState('')
  const [showLeftList, setShowLeftList] = useState(true)
  const [showInspector, setShowInspector] = useState(true)
  const [showSettings, setShowSettings] = useState(false)
  const [showLiveVars, setShowLiveVars] = useState(false)
  const [varsJsonText, setVarsJsonText] = useState('{}')
  const [copiedWebhook, setCopiedWebhook] = useState(false)
  const [diag, setDiag] = useState<WorkflowDiagnosis | null>(null)
  const [diagOpen, setDiagOpen] = useState(false)
  const [diagBusy, setDiagBusy] = useState(false)

  // Unified Steps <-> Code single-entity view state (same workflow, two synchronized forms!)
  const [viewMode, setViewMode] = useState<'steps' | 'code'>('steps')
  const [codeText, setCodeText] = useState('')
  const [codeDirty, setCodeDirty] = useState(false)
  const [codeSyncError, setCodeSyncError] = useState<string | null>(null)
  const [codeSyncing, setCodeSyncing] = useState(false)
  const codeSyncTimerRef = useRef<any>(null)
  const draftRef = useRef<Workflow | null>(null)
  draftRef.current = draft

  // Multi-select "Wrap into Loop List" mode for already-recorded flat steps
  const [packMode, setPackMode] = useState(false)
  const [packIds, setPackIds] = useState<string[]>([])

  // High-fidelity Recorder state & options
  const [recording, setRecording] = useState(false)
  const [recPaused, setRecPaused] = useState(false)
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
    delay_mode: 'wait_step' as 'wait_step' | 'inline',
    auto_window_activate: true,
    use_relative_coords: false,
    capture_thumbnails: true,
  })
  const dragIdxRef = useRef<{ idx: number; parentId?: string; branch?: 'children' | 'else_children' } | null>(null)
  const fileInputRef = useRef<HTMLInputElement | null>(null)

  const currentWf = workflows.find((w) => w.id === selectedId) || workflows[0] || null

  const renderCodeForSteps = async (steps: WorkflowStep[]) => {
    try {
      setCodeSyncing(true)
      const res = await api.renderCode(steps)
      setCodeText(res.code)
      setCodeDirty(false)
      setCodeSyncError(null)
      return res.code
    } catch {
      return ''
    } finally {
      setCodeSyncing(false)
    }
  }

  // Sync draft when switching workflow (auto-hydrating legacy script-only workflows into unified steps!)
  useEffect(() => {
    if (currentWf && (!draft || draft.id !== currentWf.id)) {
      const cloned: Workflow = JSON.parse(JSON.stringify(currentWf))
      setDraft(cloned)
      setVarsJsonText(JSON.stringify(cloned.variables || {}, null, 2))
      setDirty(false)
      setCodeDirty(false)
      setCodeSyncError(null)
      setSelectedStepId(cloned.steps?.[0]?.id || null)
      setDiag(null)
      setDiagOpen(false)

      if ((!cloned.steps || cloned.steps.length === 0) && cloned.script_code?.trim()) {
        setCodeText(cloned.script_code)
        api
          .syncCode(cloned.script_code, [])
          .then((res) => {
            if (res.ok && res.steps.length) {
              setDraft((prev) => (prev && prev.id === cloned.id ? { ...prev, steps: res.steps } : prev))
              setSelectedStepId(res.steps[0]?.id || null)
            }
          })
          .catch(() => {})
      } else if (viewMode === 'code') {
        renderCodeForSteps(cloned.steps || [])
      } else {
        setCodeText(cloned.script_code || '')
      }
    }
  }, [currentWf?.id, workflows.length])

  // Reload fresh workflow directly from server after recorder finishes (works in BOTH Steps & Code views!)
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
          if (viewMode === 'code') {
            await renderCodeForSteps(fresh.steps || [])
          } else {
            setCodeText(fresh.script_code || '')
          }
        })
        .catch(() => {})
    }
  }, [recorderTick])

  useEffect(() => {
    return () => {
      if (codeSyncTimerRef.current) clearTimeout(codeSyncTimerRef.current)
    }
  }, [])

  // Poll recorder live status
  useEffect(() => {
    const syncRec = async () => {
      try {
        const st = await api.recorderStatus()
        setRecording(!!st.recording)
        setRecPaused(!!st.paused)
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
        // ignore
      }
    }
    syncRec()
    if (!recording) return
    const timer = setInterval(syncRec, 450)
    return () => clearInterval(timer)
  }, [recording, recorderTick])

  // Ctrl+S shortcut
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
        e.preventDefault()
        if (draft) handleSave()
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [draft, dirty, varsJsonText, viewMode, codeText, codeDirty, codeSyncError])

  const patchDraft = (patch: Partial<Workflow>) => {
    setDraft((prev) => (prev ? { ...prev, ...patch } : prev))
    setDirty(true)
  }

  /** Synchronize edits in Code view back into `draft.steps` cleanly before view switch / save / run / diagnose. */
  const syncCodeIntoDraft = async (formatCode = false): Promise<Workflow | null> => {
    const cur = draftRef.current
    if (!cur) return null
    if (viewMode !== 'code') return cur
    if (!codeDirty && !codeSyncError && !formatCode) return cur
    setCodeSyncing(true)
    try {
      const res = await api.syncCode(codeText, cur.steps)
      if (!res.ok) {
        setCodeSyncError(res.error || 'Python 语法错误')
        onNotify(res.error || '代码存在语法错误，请修正后再继续', 'error')
        return null
      }
      const nextDraft: Workflow = { ...cur, mode: 'steps', steps: res.steps, script_code: codeText }
      if (formatCode) {
        const rendered = await api.renderCode(res.steps)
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

  const handleSwitchView = async (target: 'steps' | 'code') => {
    if (!draft || target === viewMode) return
    if (codeSyncTimerRef.current) {
      clearTimeout(codeSyncTimerRef.current)
      codeSyncTimerRef.current = null
    }
    if (target === 'code') {
      await renderCodeForSteps(draft.steps)
      setViewMode('code')
    } else {
      const synced = await syncCodeIntoDraft(false)
      if (!synced) return
      setViewMode('steps')
      if (!selectedStepId && synced.steps.length) {
        setSelectedStepId(synced.steps[0].id)
      }
    }
  }

  const handleCodeChange = (nextCode: string) => {
    setCodeText(nextCode)
    setCodeDirty(true)
    setDirty(true)
    if (codeSyncTimerRef.current) clearTimeout(codeSyncTimerRef.current)
    codeSyncTimerRef.current = setTimeout(async () => {
      const cur = draftRef.current
      if (!cur) return
      setCodeSyncing(true)
      try {
        const res = await api.syncCode(nextCode, cur.steps)
        if (res.ok) {
          setDraft((prev) => (prev && prev.id === cur.id ? { ...prev, steps: res.steps, script_code: nextCode } : prev))
          setCodeDirty(false)
          setCodeSyncError(null)
        } else {
          setCodeSyncError(res.error || 'Python 语法错误')
        }
      } catch {
        // ignore transient errors while editing
      } finally {
        setCodeSyncing(false)
      }
    }, 480)
  }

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

  const handleSave = async (): Promise<Workflow | null> => {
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
      // Keep canonical translated script_code in sync with steps on every save
      let latestCode = codeText
      if (viewMode === 'steps' || !latestCode.trim()) {
        try {
          latestCode = (await api.renderCode(synced.steps)).code
          setCodeText(latestCode)
        } catch {
          latestCode = synced.script_code || ''
        }
      }
      const saved = await api.updateWorkflow(synced.id, {
        name: synced.name,
        description: synced.description,
        category: synced.category,
        tags: synced.tags,
        mode: 'steps',
        steps: synced.steps,
        script_code: latestCode,
        variables: parsedVars,
        settings: synced.settings,
        hotkey: synced.hotkey || null,
      })
      setDraft(saved)
      setDirty(false)
      setCodeDirty(false)
      setCodeSyncError(null)
      await onRefresh()
      onNotify(`已保存「${saved.name}」`, 'success')
      return saved
    } catch (e: any) {
      onNotify(`保存失败: ${e.message}`, 'error')
      return null
    } finally {
      setSaving(false)
    }
  }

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

  const handleCreateWorkflow = async () => {
    try {
      const created = await api.createWorkflow({
        name: `新建流程 ${workflows.length + 1}`,
        description: '支持可视化步骤流与 Python 代码双向同体编排',
        category: '自定义',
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
      if (viewMode === 'code') {
        await renderCodeForSteps([])
      } else {
        setCodeText('')
      }
      onNotify(`已创建「${created.name}」`, 'success')
    } catch (e: any) {
      onNotify(e.message, 'error')
    }
  }

  const handleDuplicate = async (id: string) => {
    try {
      const dup = await api.duplicateWorkflow(id)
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

  const insertStepAt = (type: string, index?: number) => {
    if (!draft) return
    const ns = createNewStep(type)
    const arr = [...draft.steps]
    if (index !== undefined && index >= 0 && index <= arr.length) {
      arr.splice(index, 0, ns)
    } else {
      arr.push(ns)
    }
    patchDraft({ steps: arr })
    setSelectedStepId(ns.id)
    if (viewMode === 'code') {
      renderCodeForSteps(arr)
    } else {
      setShowInspector(true)
    }
  }

  const insertBranchStep = (parentId: string, branch: 'children' | 'else_children', type: string, index?: number) => {
    if (!draft) return
    const ns = createNewStep(type)
    patchDraft({ steps: addChildStepInTree(draft.steps, parentId, branch, ns, index) })
    setSelectedStepId(ns.id)
    setShowInspector(true)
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
        onNotify('录制已开启：切到目标窗口操作，随时点悬浮条「提取结果」取数复用，按 ESC 结束', 'info')
      } catch (e: any) {
        onNotify(e.message, 'error')
      }
    } else {
      try {
        const res = await api.recorderStop(discard)
        setRecording(false)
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
          if (viewMode === 'code') {
            await renderCodeForSteps(res.workflow.steps || [])
          } else {
            setCodeText(res.workflow.script_code || '')
          }
          await onRefresh()
        } else if (res.steps?.length) {
          const nextSteps = [...draft.steps, ...res.steps]
          patchDraft({ steps: nextSteps })
          if (viewMode === 'code') await renderCodeForSteps(nextSteps)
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

  const handlePackSelectedIntoLoop = () => {
    if (!draft || packIds.length === 0) return
    const idSet = new Set(packIds)
    const firstIdx = draft.steps.findIndex((s) => idSet.has(s.id))
    if (firstIdx < 0) return
    const lastIdx = draft.steps.reduce((acc, s, i) => (idSet.has(s.id) ? i : acc), firstIdx)

    // 整段搬迁：首尾之间未勾选的步骤（尤其是智能等待这类间隙）一并进循环体，
    // 否则循环里会丢掉录制时的等待节奏，操作之间贴太近导致点空。
    const block = draft.steps.slice(firstIdx, lastIdx + 1)
    const before = draft.steps.slice(0, firstIdx)
    const after = draft.steps.slice(lastIdx + 1)
    const carriedWaits = block.filter((s) => s.type === 'wait').length

    const loopStep = createNewStep('loop_list')
    const opCount = block.filter((s) => s.type !== 'wait').length
    loopStep.name = `遍历列表卡片（含 ${opCount} 个操作${carriedWaits ? ` · ${carriedWaits} 个等待` : ''}）`
    loopStep.children = block
    patchDraft({ steps: [...before, loopStep, ...after] })
    setPackMode(false)
    setPackIds([])
    setSelectedStepId(loopStep.id)
    setShowInspector(true)
    onNotify(
      `已将第 ${firstIdx + 1}–${lastIdx + 1} 步打包进「遍历列表卡片」循环（含 ${carriedWaits} 个等待），请在右侧拾取卡片目标`,
      'success'
    )
  }

  const moveTopLevelStep = (idx: number, dir: -1 | 1) => {
    if (!draft) return
    const next = idx + dir
    if (next < 0 || next >= draft.steps.length) return
    const arr = [...draft.steps]
    const [item] = arr.splice(idx, 1)
    arr.splice(next, 0, item)
    patchDraft({ steps: arr })
  }

  const reorderTopLevel = (fromIdx: number, toIdx: number) => {
    if (!draft || fromIdx === toIdx) return
    const arr = [...draft.steps]
    const [item] = arr.splice(fromIdx, 1)
    arr.splice(toIdx, 0, item)
    patchDraft({ steps: arr })
  }

  /** 分支内排序：与顶层拖拽保持同一套交互 */
  const reorderBranch = (parentId: string, branch: 'children' | 'else_children', fromIdx: number, toIdx: number) => {
    if (!draft || fromIdx === toIdx) return
    patchDraft({
      steps: updateStepInTree(draft.steps, parentId, (s) => {
        const list = [...(s[branch] || [])]
        const [item] = list.splice(fromIdx, 1)
        list.splice(toIdx, 0, item)
        return { ...s, [branch]: list }
      }),
    })
  }

  const selectedStep = draft && selectedStepId ? findStepInTree(draft.steps, selectedStepId) : null
  const isCurrentWfRunning = activeRun && draft && activeRun.workflow_id === draft.id

  const renderStepSummary = (step: WorkflowStep) => {
    const p = step.params || {}
    switch (step.type) {
      case 'mouse_click':
        if (p.relative_to_card) {
          return `卡片内偏移 Δ(${Number(p.card_offset_x || 0) >= 0 ? '+' : ''}${p.card_offset_x || 0}, ${Number(p.card_offset_y || 0) >= 0 ? '+' : ''}${p.card_offset_y || 0}) · 跟随当前卡片`
        }
        if (p.tab_name) return `切换页签「${p.tab_name}」`
        return p.relative_to_window
          ? `相对「${p.window_title?.slice(0, 14)}」(${p.rel_x}, ${p.rel_y})`
          : `坐标 (${p.x}, ${p.y}) · ${p.button === 'right' ? '右键' : '左键'}${p.clicks > 1 ? ` ×${p.clicks}` : ''}`
      case 'text_input':
        return `${p.click_first ? `定位(${p.x},${p.y}) → ` : ''}${String(p.text || '').slice(0, 38)}`
      case 'window_activate':
        return `窗口「${p.title_pattern || p.process_pattern || '未指定'}」`
      case 'uia_click':
      case 'uia_set_text':
      case 'uia_get_text':
        return `控件 ${p.control_name || p.automation_id || p.control_type || '未配置'}${p.save_to ? ` → {{${p.save_to}}}` : ''}`
      case 'image_click':
      case 'image_wait':
        return `模板 ${p.template || '未选'} · 相似度 ${Math.round((p.confidence || 0.82) * 100)}%`
      case 'ocr_click':
        return `点击屏幕文字「${p.query || ''}」`
      case 'ocr_read':
        return `${p.region ? `框选区域 (${p.region.width}×${p.region.height})` : p.window_title ? `窗口「${p.window_title}」` : '当前屏幕'} → 存入 {{${p.save_to || 'screen_text'}}}`
      case 'clipboard_get':
        return `读取剪贴板 → 存入 {{${p.save_to || 'clip_text'}}}`
      case 'clipboard_set':
        return `写入剪贴板「${String(p.text || '').slice(0, 30)}」`
      case 'web_goto':
        return p.url || ''
      case 'web_click':
      case 'web_input':
      case 'web_wait':
      case 'web_extract':
        return `${p.selector || '未拾取元素'}${step.type === 'web_input' ? ` ← "${String(p.text || '').slice(0, 20)}"` : ''}${step.type === 'web_extract' ? ` → {{${p.save_to || 'web_data'}}}` : ''}`
      case 'human_approval':
        return `${p.approval_type === 'text_input' ? '手机回复反写' : p.approval_type === 'click_point' ? '手机点图回传' : '手机确认'} → {{${p.save_to || 'client_feedback'}}}`
      case 'pool_pop':
        return `从「${p.pool_name || '未选数据池'}」取一条 → {{${p.save_to || 'pool_item'}}}`
      case 'pool_push':
        return `写入「${p.pool_name || '未选数据池'}」← ${String(p.value || '').slice(0, 24)}`
      case 'hotkey':
        return String(p.keys || '').toUpperCase()
      case 'wait':
        return p.smart_wait
          ? `智能加速（就绪即走 · 封顶 ${p.idle_cap_ms || 1400}ms / 上限 ${Math.round((p.max_wait_ms || 10000) / 1000)}s）`
          : `${p.ms || 1000} ms`
      case 'loop_list': {
        const sm = p.source_mode || 'web_cards'
        const targetDesc =
          sm === 'web_cards'
            ? `网页卡片 ${p.selector || '待拾取'}`
            : sm === 'ocr_items'
            ? `找字「${p.query || '待填'}」`
            : sm === 'image_items'
            ? `找图 ${p.template || '待框选'}`
            : `自适应卡片 Δ(${p.step_x || 0},${p.step_y || 90})`
        const flags = [
          p.click_before_children === false ? '卡片内操作' : '点开卡片',
          p.max_items ? `限${p.max_items}次` : '',
          p.dedupe !== false ? '防重' : '',
          p.auto_scroll !== false ? '对齐滚屏' : '',
        ]
          .filter(Boolean)
          .join(' · ')
        return `${targetDesc}${flags ? ` · ${flags}` : ''} → {{${p.item_var || 'card_text'}}}`
      }
      case 'loop': {
        const lm = p.loop_mode || 'times'
        const lim = p.max_items ? ` · 限${p.max_items}轮` : ''
        if (lm === 'data_pool') return `遍历数据池「${p.pool_name || '未选'}」→ {{${p.item_var || 'row'}}}${lim}`
        if (lm === 'text_lines') {
          const cnt = String(p.items_text || '')
            .split('\n')
            .filter((x) => x.trim()).length
          return `遍历文本清单 (${cnt} 项) → {{${p.item_var || 'kw'}}}${lim}`
        }
        if (lm === 'for_each') return `遍历 {{${p.items || 'items'}}} → {{${p.item_var || 'item'}}}${lim}`
        if (lm === 'while') return `满足条件循环 (最多 ${p.max_items || p.max_iterations || 50} 轮)`
        return `重复执行 ${p.times ?? 3} 次`
      }
      case 'loop_control':
        return (p.action || 'continue') === 'break' ? '⏹ 提前跳出当前循环 (break)' : '⏭ 跳过本轮剩余步骤，继续下一项 (continue)'
      case 'condition_if': {
        const ct = p.cond_type || 'expr'
        const neg = p.negate ? '非 ' : ''
        if (ct === 'var_check') {
          const opMap: Record<string, string> = {
            contains: '包含',
            not_contains: '不包含',
            contains_any: '包含任一词',
            not_contains_any: '均不包含',
            equals: '等于',
            not_equals: '不等于',
            not_empty: '非空',
            is_empty: '为空',
            gt: '>',
            gte: '≥',
            lt: '<',
            lte: '≤',
            regex: '匹配正则',
          }
          const opTxt = opMap[p.op || 'contains'] || p.op || '包含'
          const needsTgt = !['not_empty', 'is_empty'].includes(p.op || 'contains')
          return `${neg}若 {{${p.var_name || 'card_text'}}} ${opTxt}${needsTgt ? `「${p.target || ''}」` : ''}`
        }
        if (ct === 'screen_text') {
          const scope = p.use_current_card_region ? '当前卡片内' : p.region ? '指定区域' : '屏幕'
          return `${neg}若${scope}${p.match_mode === 'not_exists' ? '未出现' : '出现'}文字「${p.query || ''}」`
        }
        if (ct === 'screen_image') {
          const scope = p.use_current_card_region ? '当前卡片内' : '屏幕'
          return `${neg}若${scope}${p.match_mode === 'not_exists' ? '未出现' : '出现'}图片「${p.template || ''}」`
        }
        if (ct === 'web_element') {
          return `${neg}若${p.within_current_card ? '卡片内' : ''}网页元素 ${p.selector || ''} (${p.match_mode || 'exists'})`
        }
        const expr = String(p.expression || '')
        const mAny = expr.match(/any\(k\s+in\s+str\(vars\.get\(['"]([^'"]+)['"],\s*''\)\)\s+for\s+k\s+in\s+\[([^\]]*)\]\)/)
        if (mAny) {
          const kws = mAny[2].replace(/['"]/g, '')
          return `若 {{${mAny[1]}}} 包含任一词：[${kws}]`
        }
        return `条件：${expr}`
      }
      case 'set_var':
        return `{{${p.key || 'var'}}} = ${String(p.value || '').slice(0, 28)}`
      case 'python_script':
        return `${String(p.code || '').split('\n').length} 行 Python 代码`
      default:
        return ''
    }
  }

  /** Renders text with crisp highlighted {{variable}} pills */
  const renderHighlightedSummary = (text: string) => {
    if (!text) return null
    const parts = text.split(/(\{\{[^}]+\}\})/g)
    return parts.map((part, i) =>
      part.startsWith('{{') && part.endsWith('}}') ? (
        <span
          key={i}
          className="inline-flex items-center px-1.5 py-0.5 mx-0.5 rounded-md bg-[#eff6ff] text-[#1d4ed8] font-mono text-[10.5px] font-medium"
        >
          {part}
        </span>
      ) : (
        <span key={i}>{part}</span>
      )
    )
  }

  const toggleBreakpoint = (step: WorkflowStep) => {
    if (!draft) return
    patchDraft({ steps: updateStepInTree(draft.steps, step.id, (s) => ({ ...s, breakpoint: !s.breakpoint })) })
  }

  /**
   * 步骤节点渲染：按「呈现层级」分流 —— 核心操作 / 间隙连接 / 控制容器 / 辅助数据，
   * 让用户一眼看出哪些是真正执行的动作，哪些只是动作之间的过渡与逻辑骨架。
   */
  const renderStepCard = (
    step: WorkflowStep,
    idx: number,
    depth = 0,
    isLast = false,
    displayNo?: number,
    parentCtx?: { parentId: string; branch: 'children' | 'else_children' }
  ) => {
    const def = ACTION_MAP[step.type]
    const vis = getStepVisualMeta(step.type)
    const Icon = vis.icon
    const isSelected = selectedStepId === step.id
    const st = stepStates[step.id]
    const stName = st?.status
    const tier = getStepPresentation(step.type)
    const p = step.params || {}

    const selectStep = (e: React.MouseEvent) => {
      e.stopPropagation()
      if (packMode && depth === 0) {
        setPackIds((prev) => (prev.includes(step.id) ? prev.filter((x) => x !== step.id) : [...prev, step.id]))
        return
      }
      setSelectedStepId(step.id)
      setShowInspector(true)
    }

    const stateIcon = (cls: string) =>
      stName === 'running' ? (
        <Loader2 className={cn(cls, 'text-[#1a73e8] animate-spin')} />
      ) : stName === 'ok' ? (
        <CheckCircle2 className={cn(cls, 'text-[#16a34a]')} />
      ) : stName === 'error' || stName === 'error_paused' ? (
        <XCircle className={cn(cls, 'text-[#dc2626]')} />
      ) : stName === 'waiting_approval' ? (
        <Smartphone className={cn(cls, 'text-[#9333ea]')} />
      ) : (
        <Icon className={cls} />
      )

    /** 运行态 / 选中态统一皮肤 */
    const stateSkin = (base: string, idle: string) =>
      cn(
        base,
        stName === 'running'
          ? 'bg-[#eff6ff]/70 border-[#2563eb]/50 ring-2 ring-[#2563eb]/20 shadow-[0_4px_16px_-4px_rgba(37,99,235,0.2)]'
          : stName === 'error' || stName === 'error_paused'
          ? 'bg-[#fef2f2] border-[#f87171]'
          : stName === 'paused'
          ? 'bg-[#fffbeb] border-[#fbbf24]'
          : stName === 'waiting_approval'
          ? 'bg-[#faf5ff] border-[#c084fc]'
          : isSelected
          ? 'border-[#2563eb]/55 ring-2 ring-[#2563eb]/15 shadow-[0_6px_18px_-6px_rgba(37,99,235,0.16)]'
          : idle,
        !step.enabled && 'opacity-45'
      )

    const packCheckbox = packMode && depth === 0 && (
      <input
        type="checkbox"
        checked={packIds.includes(step.id)}
        onChange={(e) => {
          e.stopPropagation()
          setPackIds((prev) => (prev.includes(step.id) ? prev.filter((x) => x !== step.id) : [...prev, step.id]))
        }}
        onClick={(e) => e.stopPropagation()}
        className="w-4 h-4 shrink-0 cursor-pointer accent-[#16a34a]"
      />
    )

    /** 分支内子步骤没有独立轨道，断点圆点内联在节点最左 */
    const inlineBreakpoint = depth > 0 && (
      <Tooltip>
        <TooltipTrigger asChild>
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation()
              toggleBreakpoint(step)
            }}
            className="w-3.5 h-3.5 flex items-center justify-center shrink-0"
          >
            <span
              className={cn(
                'w-2 h-2 rounded-full transition-all',
                step.breakpoint ? 'bg-[#dc2626] ring-2 ring-[#fecaca]' : 'bg-[#d4d4d8] ring-2 ring-white group-hover:bg-[#dc2626]/45'
              )}
            />
          </button>
        </TooltipTrigger>
        <TooltipContent>{step.breakpoint ? '点击取消断点' : '点击设置断点'}</TooltipContent>
      </Tooltip>
    )

    /** Per-Step Quick Debug & Edit Actions (常驻显示，克制灰阶，hover 才点亮) */
    const hoverActions = (
      <div className="flex items-center gap-0.5 shrink-0 pl-1 ml-0.5 border-l border-[#f0f0f2]">
        {depth === 0 && (
          <>
            <Tooltip>
              <TooltipTrigger asChild>
                <button
                  onClick={(e) => {
                    e.stopPropagation()
                    launchRun({ debug_mode: true, pause_on_error: true, stop_after_step_id: step.id })
                  }}
                  className="p-1.5 rounded-md hover:bg-[#f4f4f5] text-[#71717a] hover:text-[#1a73e8]"
                >
                  <StepForward className="w-3.5 h-3.5" />
                </button>
              </TooltipTrigger>
              <TooltipContent>运行到此步停下</TooltipContent>
            </Tooltip>
            <Tooltip>
              <TooltipTrigger asChild>
                <button
                  onClick={(e) => {
                    e.stopPropagation()
                    launchRun({ debug_mode: true, pause_on_error: true, start_from_step_id: step.id })
                  }}
                  className="p-1.5 rounded-md hover:bg-[#f4f4f5] text-[#71717a] hover:text-[#1a73e8]"
                >
                  <FastForward className="w-3.5 h-3.5" />
                </button>
              </TooltipTrigger>
              <TooltipContent>从此步往后运行</TooltipContent>
            </Tooltip>
            <Tooltip>
              <TooltipTrigger asChild>
                <button
                  onClick={(e) => {
                    e.stopPropagation()
                    launchRun({ stop_after_step_id: step.id, then_record: true })
                  }}
                  className="p-1.5 rounded-md hover:bg-[#fef2f2] text-[#71717a] hover:text-[#dc2626]"
                >
                  <CircleDot className="w-3.5 h-3.5" />
                </button>
              </TooltipTrigger>
              <TooltipContent>跑完此步无缝接录</TooltipContent>
            </Tooltip>
            <button
              onClick={(e) => {
                e.stopPropagation()
                if (parentCtx) reorderBranch(parentCtx.parentId, parentCtx.branch, idx, idx - 1)
                else moveTopLevelStep(idx, -1)
              }}
              className="p-1.5 rounded-md hover:bg-[#f4f4f5] text-[#71717a] hover:text-[#18181b]"
              title="上移"
            >
              <ArrowUp className="w-3.5 h-3.5" />
            </button>
            <button
              onClick={(e) => {
                e.stopPropagation()
                if (parentCtx) reorderBranch(parentCtx.parentId, parentCtx.branch, idx, idx + 1)
                else moveTopLevelStep(idx, 1)
              }}
              className="p-1.5 rounded-md hover:bg-[#f4f4f5] text-[#71717a] hover:text-[#18181b]"
              title="下移"
            >
              <ArrowDown className="w-3.5 h-3.5" />
            </button>
          </>
        )}
        {depth > 0 && (
          <>
            <button
              onClick={(e) => {
                e.stopPropagation()
                if (parentCtx) reorderBranch(parentCtx.parentId, parentCtx.branch, idx, idx - 1)
              }}
              className="p-1.5 rounded-md hover:bg-[#f4f4f5] text-[#71717a] hover:text-[#18181b]"
              title="上移"
            >
              <ArrowUp className="w-3.5 h-3.5" />
            </button>
            <button
              onClick={(e) => {
                e.stopPropagation()
                if (parentCtx) reorderBranch(parentCtx.parentId, parentCtx.branch, idx, idx + 1)
              }}
              className="p-1.5 rounded-md hover:bg-[#f4f4f5] text-[#71717a] hover:text-[#18181b]"
              title="下移"
            >
              <ArrowDown className="w-3.5 h-3.5" />
            </button>
          </>
        )}
        <button
          onClick={(e) => {
            e.stopPropagation()
            if (!draft) return
            const cloned: WorkflowStep = JSON.parse(JSON.stringify(step))
            cloned.id = `step_${Math.random().toString(36).slice(2, 10)}`
            cloned.name = `${step.name} (副本)`
            if (parentCtx) {
              patchDraft({ steps: addChildStepInTree(draft.steps, parentCtx.parentId, parentCtx.branch, cloned, idx + 1) })
            } else {
              const arr = [...draft.steps]
              arr.splice(idx + 1, 0, cloned)
              patchDraft({ steps: arr })
            }
            setSelectedStepId(cloned.id)
          }}
          className="p-1.5 rounded-md hover:bg-[#f4f4f5] text-[#71717a] hover:text-[#18181b]"
          title="复制"
        >
          <Copy className="w-3.5 h-3.5" />
        </button>
        <button
          onClick={(e) => {
            e.stopPropagation()
            if (!draft) return
            patchDraft({ steps: updateStepInTree(draft.steps, step.id, (s) => ({ ...s, enabled: !s.enabled })) })
          }}
          className={cn('p-1.5 rounded-md hover:bg-[#f4f4f5]', step.enabled ? 'text-[#16a34a]' : 'text-[#a1a1aa]')}
          title={step.enabled ? '禁用此步' : '启用此步'}
        >
          <Power className="w-3.5 h-3.5" />
        </button>
        <button
          onClick={(e) => {
            e.stopPropagation()
            if (!draft) return
            patchDraft({ steps: deleteStepInTree(draft.steps, step.id) })
            if (selectedStepId === step.id) setSelectedStepId(null)
          }}
          className="p-1.5 rounded-md hover:bg-[#fef2f2] text-[#71717a] hover:text-[#dc2626]"
          title="删除"
        >
          <Trash2 className="w-3.5 h-3.5" />
        </button>
      </div>
    )

    // 类型标签：贴在卡片内容右侧，卡片自适应宽度后不再悬在大片空白里
    const tagBadge = (
      <Badge variant="outline" className="shrink-0 font-normal text-[10px] px-1.5 py-0 text-[#71717a] border-[#e8e8ec] bg-[#fafafa]">
        {vis.tagLabel}
      </Badge>
    )

    // 耗时：紧跟步骤名，属于左侧信息簇；无数据时整块不渲染，不留空位
    const timeChip =
      step.delay_before_ms > 0 || (st?.duration_ms !== undefined && stName === 'ok') ? (
        <span className="shrink-0 inline-flex items-baseline gap-1.5 font-mono text-[10px] tabular-nums leading-[18px]">
          {step.delay_before_ms > 0 && <span className="text-[#b45309]">+{step.delay_before_ms}ms</span>}
          {st?.duration_ms !== undefined && stName === 'ok' && <span className="text-[#16a34a]">{st.duration_ms}ms</span>}
        </span>
      ) : null

    // ── 核心操作节点：用户真实执行的鼠键 / 界面动作，视觉权重最高 ──
    const actionNode = (
      <div
        onClick={selectStep}
        className={stateSkin(
          'relative flex items-center gap-3 px-3.5 py-2.5 rounded-2xl bg-white border cursor-pointer transition-all duration-150 w-fit max-w-full',
          'border-[#e4e4e7]/90 shadow-[0_1px_2px_rgba(15,23,42,0.03)] hover:border-[#cbd5e1] hover:shadow-[0_6px_16px_-6px_rgba(15,23,42,0.08)]'
        )}
      >
        {inlineBreakpoint}
        {packCheckbox}

        {/* 语义图标砖 + 运行状态覆盖 */}
        <div
          className={cn(
            'relative w-9 h-9 rounded-xl border flex items-center justify-center shrink-0 shadow-[inset_0_1px_0_rgba(255,255,255,0.7)]',
            vis.iconBg,
            vis.iconColor,
            vis.accentBorder
          )}
        >
          {stateIcon('w-4 h-4')}
        </div>

        {/* 点击锚点缩略图 */}
        {step.thumbnail && (
          <img
            src={`/media/thumbnails/${step.thumbnail}`}
            alt="anchor"
            className="w-12 h-8 rounded-md object-cover border border-[#e4e4e7] shrink-0"
          />
        )}

        {/* 正文：两行固定网格 —— 标题行（名称 + 耗时）/ 参数摘要行 */}
        <div className="min-w-0 max-w-[380px]">
          <div className="flex items-baseline gap-1.5 min-w-0">
            {depth > 0 && (
              <span className="text-[10.5px] font-mono text-[#a1a1aa] tabular-nums shrink-0 leading-[18px]">
                {String(displayNo ?? idx + 1).padStart(2, '0')}
              </span>
            )}
            <span className="text-[13px] font-medium leading-[18px] text-[#18181b] truncate">{step.name}</span>
            {timeChip}
          </div>
          <div className="text-[11.5px] leading-[16px] text-[#71717a] truncate">
            {renderHighlightedSummary(renderStepSummary(step))}
          </div>
          {step.comment && <div className="text-[10.5px] leading-[15px] text-[#a1a1aa] truncate">{step.comment}</div>}
          {st?.error && <div className="text-[10.5px] leading-[15px] font-mono text-[#dc2626] truncate">{st.error}</div>}
        </div>

        {tagBadge}
        {hoverActions}
      </div>
    )

    // ── 辅助数据节点：变量 / 接口 / 日志等，单行紧凑，权重低于真实操作 ──
    const auxNode = (
      <div
        onClick={selectStep}
        className={stateSkin(
          'relative flex items-center gap-2.5 px-3 py-2 rounded-xl border cursor-pointer transition-all duration-150 w-fit max-w-full',
          'bg-white/60 border-[#e4e4e7]/80 hover:bg-white hover:border-[#cbd5e1]'
        )}
      >
        {inlineBreakpoint}
        {packCheckbox}
        <div className={cn('w-7 h-7 rounded-lg border flex items-center justify-center shrink-0', vis.iconBg, vis.iconColor, vis.accentBorder)}>
          {stateIcon('w-3.5 h-3.5')}
        </div>
        {depth > 0 && (
          <span className="text-[10.5px] font-mono text-[#a1a1aa] tabular-nums shrink-0">
            {String(displayNo ?? idx + 1).padStart(2, '0')}
          </span>
        )}
        <span className="text-[12.5px] font-medium leading-[18px] text-[#3f3f46] truncate max-w-[180px] shrink-0">{step.name}</span>
        <span className="text-[11.5px] leading-[16px] text-[#71717a] truncate max-w-[260px] min-w-0">
          {renderHighlightedSummary(renderStepSummary(step))}
        </span>
        {timeChip}
        {tagBadge}
        {hoverActions}
      </div>
    )

    // ── 间隙连接：只交代「智能上限 + 原录耗时」，其余全部收进悬浮提示 ──
    const fmtMs = (ms: number) => (ms >= 1000 ? `${+(ms / 1000).toFixed(1)}s` : `${ms}ms`)
    const idleCap = Number(p.idle_cap_ms ?? 1400)
    const recorded = Number(p.ms ?? 0)
    const waitTip = p.smart_wait
      ? `智能等待：画面就绪立刻继续，最多发呆 ${idleCap}ms；原录停顿 ${recorded}ms，最长等 ${+(Number(p.max_wait_ms ?? 10000) / 1000).toFixed(1)}s`
      : `固定等待 ${recorded}ms`
    const connectorNode = (
      <div className="relative flex items-center justify-start py-1">
        {/* 虚线沿卡片图标列垂下，从上一张卡片底边接到下一张卡片顶边；胶囊骑在线上 */}
        <span className="pointer-events-none absolute left-[32px] -top-2.5 -bottom-2.5 border-l border-dashed border-[#d4d4d8]" />
        <div className="relative inline-flex items-center">
          <Tooltip>
            <TooltipTrigger asChild>
              <button
                type="button"
                onClick={selectStep}
                className={cn(
                  'inline-flex items-center gap-1.5 h-6 px-2.5 rounded-full border border-dashed text-[10.5px] leading-none transition-all duration-150',
                  stName === 'running'
                    ? 'border-[#2563eb] bg-[#eff6ff] text-[#1d4ed8]'
                    : stName === 'error' || stName === 'error_paused'
                    ? 'border-[#f87171] bg-[#fef2f2] text-[#dc2626]'
                    : isSelected
                    ? 'border-[#2563eb] bg-[#eff6ff] text-[#1d4ed8] shadow-[0_2px_10px_-3px_rgba(37,99,235,0.3)]'
                    : 'border-[#e4e4e7] bg-white text-[#71717a] hover:border-[#2563eb]/50 hover:text-[#1d4ed8]',
                  !step.enabled && 'opacity-45'
                )}
              >
                {stName === 'running' ? (
                  <Loader2 className="w-3 h-3 animate-spin" />
                ) : p.smart_wait ? (
                  <Zap className="w-3 h-3 text-[#d97706]" />
                ) : (
                  <Clock className="w-3 h-3 text-[#a1a1aa]" />
                )}
                {p.smart_wait && <span className="font-mono tabular-nums text-[#52525b]">≤{fmtMs(idleCap)}</span>}
                <span className="font-mono tabular-nums text-[#a1a1aa]">
                  {p.smart_wait ? `原录 ${fmtMs(recorded)}` : fmtMs(recorded)}
                </span>
              </button>
            </TooltipTrigger>
            <TooltipContent>
              {step.name} · {waitTip} · 点击编辑
            </TooltipContent>
          </Tooltip>
          {/* 操作按钮绝对定位到胶囊右侧，不参与布局，因此胶囊与虚线永远严格居中 */}
          <div className="absolute left-full top-1/2 -translate-y-1/2 ml-1 flex items-center gap-0.5 opacity-0 group-hover:opacity-100 transition-opacity">
            <button
              onClick={(e) => {
                e.stopPropagation()
                if (!draft) return
                patchDraft({ steps: updateStepInTree(draft.steps, step.id, (s) => ({ ...s, enabled: !s.enabled })) })
              }}
              className={cn('p-1 rounded-md hover:bg-[#f4f4f5]', step.enabled ? 'text-[#16a34a]' : 'text-[#a1a1aa]')}
              title={step.enabled ? '禁用此步' : '启用此步'}
            >
              <Power className="w-3 h-3" />
            </button>
            <button
              onClick={(e) => {
                e.stopPropagation()
                if (!draft) return
                patchDraft({ steps: deleteStepInTree(draft.steps, step.id) })
                if (selectedStepId === step.id) setSelectedStepId(null)
              }}
              className="p-1 rounded-md hover:bg-[#fef2f2] text-[#71717a] hover:text-[#dc2626]"
              title="删除"
            >
              <Trash2 className="w-3 h-3" />
            </button>
          </div>
        </div>
        {st?.error && (
          <span className="absolute left-0 top-full mt-0.5 text-[10.5px] font-mono text-[#dc2626] truncate max-w-[260px]">
            {st.error}
          </span>
        )}
      </div>
    )

    // ── 控制容器：判断 / 循环渲染为带分支泳道的框架，而不是一张普通卡片 ──
    const tone = CONTAINER_TONES[step.type] || CONTAINER_TONES.condition_if
    const laneLabel = (branch: 'children' | 'else_children') => {
      if (branch === 'else_children') return '否则执行（ELSE）'
      if (step.type === 'condition_if') return '满足条件执行（THEN）'
      if (step.type === 'loop_list')
        return p.click_before_children === false ? '当前卡片内执行步骤（自动相对定位）' : '每张卡片执行步骤（单卡循环体）'
      if (p.loop_mode === 'data_pool') return '数据池每条执行步骤（外层/嵌套循环体）'
      return '循环体内步骤（支持嵌套循环与条件）'
    }

    const renderLane = (branch: 'children' | 'else_children') => {
      const list = step[branch] || []
      const isElse = branch === 'else_children'
      return (
        <div className="relative pl-3">
          <span
            className={cn('pointer-events-none absolute left-0 top-1 bottom-1 w-[2px] rounded-full', isElse ? 'bg-[#fcd34d]' : tone.rail)}
          />
          <div className="flex items-center justify-between mb-1.5">
            <span className={cn('inline-flex items-center gap-1.5 text-[11px] font-medium', isElse ? 'text-[#b45309]' : tone.text)}>
              {isElse || step.type === 'condition_if' ? <GitBranch className="w-3 h-3" /> : <Repeat className="w-3 h-3" />}
              {laneLabel(branch)}
              <span className="font-mono text-[10.5px] opacity-70">({list.length})</span>
            </span>
            <ActionPickerPopover
              title={isElse ? '向 ELSE 分支插入步骤' : step.type === 'condition_if' ? '向 THEN 分支插入步骤' : '向循环体内插入步骤'}
              onSelect={(t) => insertBranchStep(step.id, branch, t)}
              align="end"
              trigger={
                <button
                  type="button"
                  onClick={(e) => e.stopPropagation()}
                  className={cn(
                    'inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-white border text-[11px] font-medium transition',
                    isElse ? 'border-[#fde68a] text-[#b45309] hover:bg-[#fef3c7]' : cn(tone.border, tone.text, 'hover:bg-white/80')
                  )}
                >
                  <Plus className="w-3 h-3" /> 添加步骤
                </button>
              }
            />
          </div>
          {list.length === 0 ? (
            <div className="py-1.5 text-[11px] text-[#a1a1aa] italic">
              {isElse ? '暂无子步骤，未命中条件时继续主流程' : '暂无子步骤，点击右上角添加或在录制时切入本分支'}
            </div>
          ) : (
            <div>
              {(() => {
                let n = 0
                return list.map((ch, ci) =>
                  renderStepCard(
                    ch,
                    ci,
                    depth + 1,
                    ci === list.length - 1,
                    getStepPresentation(ch.type) === 'connector' ? undefined : ++n,
                    { parentId: step.id, branch }
                  )
                )
              })()}
            </div>
          )}
        </div>
      )
    }

    const containerNode = (
      <div
        className={cn(
          'rounded-2xl border overflow-hidden transition-all duration-150 w-fit max-w-full',
          tone.border,
          tone.bg,
          stName === 'running' && 'border-[#2563eb]/50 ring-2 ring-[#2563eb]/20',
          (stName === 'error' || stName === 'error_paused') && 'border-[#f87171]',
          isSelected && !stName && 'border-[#2563eb]/55 ring-2 ring-[#2563eb]/15',
          !step.enabled && 'opacity-45'
        )}
      >
        <div
          onClick={selectStep}
          className={cn('flex items-center gap-2.5 px-3 py-2.5 border-b cursor-pointer', tone.header, tone.headerBorder)}
        >
          {inlineBreakpoint}
          {packCheckbox}
          <div className={cn('w-8 h-8 rounded-lg border bg-white flex items-center justify-center shrink-0', vis.iconColor, vis.accentBorder)}>
            {stateIcon('w-4 h-4')}
          </div>
          <div className="flex-1 min-w-0">
            <div className="flex items-baseline gap-1.5 min-w-0">
              {depth > 0 && (
                <span className="text-[10.5px] font-mono text-[#a1a1aa] tabular-nums shrink-0 leading-[18px]">
                  {String(displayNo ?? idx + 1).padStart(2, '0')}
                </span>
              )}
              <span className="text-[13px] font-semibold leading-[18px] text-[#18181b] truncate">{step.name}</span>
              {timeChip}
            </div>
            <div className="text-[11.5px] leading-[16px] text-[#52525b] truncate">
              {renderHighlightedSummary(renderStepSummary(step))}
            </div>
            {st?.error && <div className="text-[10.5px] leading-[15px] font-mono text-[#dc2626] truncate">{st.error}</div>}
          </div>
          {tagBadge}
          {hoverActions}
        </div>

        <div className="p-2.5 space-y-2.5">
          {def?.hasChildren && renderLane('children')}
          {def?.hasElse && renderLane('else_children')}
        </div>
      </div>
    )

    const body =
      tier === 'connector' ? connectorNode : tier === 'container' ? containerNode : tier === 'aux' ? auxNode : actionNode

    // 轨道节点标记：行号与断点一律垂直居中于步骤卡片；容器对齐其标题行
    // gutter 宽度分配：断点槽 14px + 序号 23px = 37px，序号中心正好落在「断点中心 ↔ 卡片左边框」的中点
    const gutter = depth === 0 && (
      <div className="relative w-[44px] shrink-0 select-none">
        {/* 连续时间轴：向上下各溢出 padding 宽度，逐行拼接后是一条不断开的线 */}
        <span
          className={cn(
            'pointer-events-none absolute left-[7px] w-px bg-[#e4e4e7]',
            idx === 0 ? 'top-0' : '-top-2.5',
            isLast ? 'bottom-0' : '-bottom-2.5'
          )}
        />
        {tier !== 'connector' && (
          <div
            className={cn(
              'absolute inset-0 flex',
              tier === 'container' ? 'items-start pt-[11px]' : 'items-center'
            )}
          >
            {/* 断点槽：未激活显示浅灰小圆点，hover 转红，激活为实心红点 */}
            <div className="w-[14px] shrink-0 flex justify-center" style={{ height: 16 }}>
              <Tooltip>
                <TooltipTrigger asChild>
                  <button
                    type="button"
                    onClick={(e) => {
                      e.stopPropagation()
                      toggleBreakpoint(step)
                    }}
                    className="group/bp relative z-10 w-4 h-4 flex items-center justify-center"
                  >
                    <span
                      className={cn(
                        'w-2 h-2 rounded-full transition-all',
                        step.breakpoint
                          ? 'bg-[#dc2626] ring-2 ring-[#fecaca]'
                          : 'bg-[#d4d4d8] ring-2 ring-white group-hover/bp:bg-[#dc2626]/45'
                      )}
                    />
                  </button>
                </TooltipTrigger>
                <TooltipContent>{step.breakpoint ? '点击取消断点' : '点击设置断点'}</TooltipContent>
              </Tooltip>
            </div>
            {/* 行号：居中于断点与卡片之间，点击同样切换断点；断点行标红、当前行标蓝 */}
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation()
                toggleBreakpoint(step)
              }}
              className={cn(
                'w-[23px] text-center font-mono text-[11px] leading-4 tabular-nums transition-colors',
                step.breakpoint
                  ? 'text-[#dc2626] font-semibold'
                  : isSelected
                  ? 'text-[#2563eb] font-semibold'
                  : 'text-[#a1a1aa] hover:text-[#71717a]'
              )}
            >
              {String(displayNo ?? idx + 1).padStart(2, '0')}
            </button>
          </div>
        )}
      </div>
    )

    return (
      <div
        key={step.id}
        className={cn('group relative flex', tier === 'connector' ? 'py-0' : 'py-2.5')}
        draggable
        onDragStart={(e) => {
          e.stopPropagation()
          dragIdxRef.current = { idx, parentId: parentCtx?.parentId, branch: parentCtx?.branch }
        }}
        onDragOver={(e) => {
          e.preventDefault()
          e.stopPropagation()
        }}
        onDrop={(e) => {
          e.stopPropagation()
          const src = dragIdxRef.current
          dragIdxRef.current = null
          if (!src || src.idx === idx) return
          if (src.parentId === parentCtx?.parentId && src.branch === parentCtx?.branch) {
            if (parentCtx) reorderBranch(parentCtx.parentId, parentCtx.branch, src.idx, idx)
            else reorderTopLevel(src.idx, idx)
          }
        }}
      >
        {gutter}
        <div className="min-w-0">{body}</div>

        {/*
          上下边界插入点：hover 本步骤时，上下各浮现一枚加号。
          垂直方向骑在「本步与相邻步的边界线」上 —— 上一项的下加号与下一项的上加号坐标完全重合；
          水平方向骑在卡片左边框上 —— 左侧是固定不变的锚点，卡片宽度自适应也不会漂移。
        */}
        {tier !== 'connector' && (
          <>
            <ActionPickerPopover
              title={parentCtx ? `在本分支第 ${idx + 1} 步之前插入` : `在第 ${idx + 1} 步之前插入新步骤`}
              onSelect={(t) => (parentCtx ? insertBranchStep(parentCtx.parentId, parentCtx.branch, t, idx) : insertStepAt(t, idx))}
              align="start"
              trigger={
                <button
                  type="button"
                  aria-label="在此步之前插入"
                  className="absolute -top-2.5 z-20 h-5 w-5 -translate-x-1/2 rounded-full bg-white border border-[#e4e4e7] shadow-[0_1px_3px_rgba(15,23,42,0.08)] text-[#a1a1aa] hover:bg-[#2563eb] hover:border-[#2563eb] hover:text-white hover:shadow-[0_2px_8px_-2px_rgba(37,99,235,0.5)] opacity-0 group-hover:opacity-100 transition-all duration-150 flex items-center justify-center"
                  style={{ left: depth === 0 ? 44 : 0 }}
                >
                  <Plus className="w-3 h-3" />
                </button>
              }
            />
            <ActionPickerPopover
              title={parentCtx ? `在本分支第 ${idx + 1} 步之后插入` : `在第 ${idx + 1} 步之后插入新步骤`}
              onSelect={(t) => (parentCtx ? insertBranchStep(parentCtx.parentId, parentCtx.branch, t, idx + 1) : insertStepAt(t, idx + 1))}
              align="start"
              trigger={
                <button
                  type="button"
                  aria-label="在此步之后插入"
                  className="absolute -bottom-2.5 z-20 h-5 w-5 -translate-x-1/2 rounded-full bg-white border border-[#e4e4e7] shadow-[0_1px_3px_rgba(15,23,42,0.08)] text-[#a1a1aa] hover:bg-[#2563eb] hover:border-[#2563eb] hover:text-white hover:shadow-[0_2px_8px_-2px_rgba(37,99,235,0.5)] opacity-0 group-hover:opacity-100 transition-all duration-150 flex items-center justify-center"
                  style={{ left: depth === 0 ? 44 : 0 }}
                >
                  <Plus className="w-3 h-3" />
                </button>
              }
            />
          </>
        )}
      </div>
    )
  }

  const filteredWorkflows = workflows.filter(
    (w) => !wfSearch || w.name.toLowerCase().includes(wfSearch.toLowerCase()) || w.category.toLowerCase().includes(wfSearch.toLowerCase())
  )

  const webhookUrl = draft ? `${window.location.origin}/api/webhooks/${draft.id}?token=${draft.webhook_token}` : ''
  const totalStepCount = draft ? countAllSteps(draft.steps) : 0
  const hasLongWait = draft?.steps.some((s) => s.type === 'wait' && !s.params?.smart_wait && Number(s.params?.ms || 0) >= 800)

  return (
    <div className="h-full flex min-h-0 bg-[#f5f6f8]">
      {/* Column 1: Structured Architectural Workflow List (responsive: hidden below lg unless toggled) */}
      {showLeftList && (
        <aside className="hidden lg:flex w-64 shrink-0 bg-white border-r border-[#e4e4e7] flex-col">
          <div className="px-4 pt-3.5 pb-3 border-b border-[#f0f1f4] space-y-2.5">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-semibold tracking-wider text-[#71717a]">我的流程 ({workflows.length})</span>
              <div className="flex items-center gap-1">
                {onOpenBlueprints && (
                  <Tooltip>
                    <TooltipTrigger asChild>
                      <button onClick={onOpenBlueprints} className="p-1.5 rounded-lg text-[#71717a] hover:bg-[#f4f5f7] hover:text-[#2563eb] transition">
                        <BookOpenCheck className="w-3.5 h-3.5" />
                      </button>
                    </TooltipTrigger>
                    <TooltipContent>从标准案例导入</TooltipContent>
                  </Tooltip>
                )}
                <Tooltip>
                  <TooltipTrigger asChild>
                    <button onClick={() => fileInputRef.current?.click()} className="p-1.5 rounded-lg text-[#71717a] hover:bg-[#f4f5f7] hover:text-[#18181b] transition">
                      <Upload className="w-3.5 h-3.5" />
                    </button>
                  </TooltipTrigger>
                  <TooltipContent>导入 JSON 流程</TooltipContent>
                </Tooltip>
              </div>
              <input ref={fileInputRef} type="file" accept=".json" className="hidden" onChange={handleImportJson} />
            </div>
            <div className="relative">
              <Search className="w-3.5 h-3.5 text-[#a1a1aa] absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                className="w-full h-9 pl-9 pr-3 rounded-xl bg-[#f4f5f7] border border-transparent focus:border-[#2563eb]/35 focus:bg-white text-xs text-[#18181b] placeholder:text-[#a1a1aa] focus:outline-none focus:ring-2 focus:ring-[#2563eb]/15 transition"
                placeholder="搜索流程..."
                value={wfSearch}
                onChange={(e) => setWfSearch(e.target.value)}
              />
            </div>
            <Button variant="brand" size="sm" onClick={handleCreateWorkflow} className="w-full">
              <Plus className="w-3.5 h-3.5" /> 新建流程
            </Button>
          </div>

          <div className="flex-1 overflow-y-auto px-3 py-2.5 space-y-1">
            {filteredWorkflows.map((w) => {
              const active = draft?.id === w.id
              const sc = countAllSteps(w.steps)
              return (
                <div
                  key={w.id}
                  onClick={() => onSelect(w.id)}
                  className={cn(
                    'group px-3 py-2.5 rounded-xl cursor-pointer transition-all',
                    active
                      ? 'bg-[#eff6ff] text-[#1d4ed8] shadow-[inset_0_0_0_1px_rgba(37,99,235,0.16)]'
                      : 'bg-transparent hover:bg-[#f4f5f7] text-[#27272a]'
                  )}
                >
                  <div className="flex items-center justify-between gap-1.5">
                    <div className="flex items-center gap-2 min-w-0">
                      <Layers className={cn('w-3.5 h-3.5 shrink-0', active ? 'text-[#1d4ed8]' : 'text-[#71717a]')} />
                      <span className="text-[12.5px] font-medium truncate">{w.name}</span>
                    </div>
                    <div className="flex items-center gap-0.5 opacity-0 group-hover:opacity-100">
                      <button
                        onClick={(e) => {
                          e.stopPropagation()
                          handleDuplicate(w.id)
                        }}
                        className="p-1 rounded hover:bg-white text-[#71717a] hover:text-[#18181b]"
                        title="复制"
                      >
                        <Copy className="w-3 h-3" />
                      </button>
                      <button
                        onClick={(e) => {
                          e.stopPropagation()
                          handleDelete(w.id)
                        }}
                        className="p-1 rounded hover:bg-[#fef2f2] text-[#71717a] hover:text-[#dc2626]"
                        title="删除"
                      >
                        <Trash2 className="w-3 h-3" />
                      </button>
                    </div>
                  </div>
                  <div className="flex items-center justify-between mt-1 pl-5 text-[11px] text-[#71717a]">
                    <span className="font-mono tabular-nums">{sc > 0 ? `${sc} 步` : w.script_code?.trim() ? '代码流程' : '0 步'}</span>
                    {w.hotkey && <span className="font-mono text-[#1d4ed8]">{w.hotkey}</span>}
                  </div>
                </div>
              )
            })}
          </div>
        </aside>
      )}

      {/* Main Editor Workspace */}
      {!draft ? (
        <div className="flex-1 flex flex-col items-center justify-center text-[#71717a] gap-3 p-6">
          <Layers className="w-10 h-10 text-[#d4d4d8]" />
          <div className="text-sm font-medium text-[#18181b]">选择一个流程，或立即新建开始录制</div>
          <Button variant="brand" onClick={handleCreateWorkflow}>
            <Plus className="w-4 h-4" /> 新建自动化流程
          </Button>
        </div>
      ) : (
        <div className="flex-1 flex flex-col min-w-0 min-h-0">
          {/* Top Unified Header Bar — Architectural Border + Identical Capabilities across Steps & Code */}
          <div className="px-5 py-2.5 bg-white border-b border-[#e4e4e7] flex items-center justify-between gap-3 flex-wrap">
            <div className="flex items-center gap-2.5 min-w-0 flex-1">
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
                <TooltipContent>{showLeftList ? '收起流程列表' : '展开流程列表'}</TooltipContent>
              </Tooltip>

              {/* Responsive workflow dropdown on screens < lg (shadcn Select!) */}
              <div className="lg:hidden w-40">
                <SimpleSelect
                  className="h-8 text-xs font-medium"
                  value={draft.id}
                  onValueChange={onSelect}
                  options={workflows.map((w) => ({ value: w.id, label: w.name }))}
                />
              </div>

              <input
                className="bg-transparent text-[15px] font-semibold text-[#18181b] focus:outline-none focus:bg-[#f4f5f7] rounded-xl px-2.5 py-1.5 min-w-[140px] max-w-xs transition"
                value={draft.name}
                onChange={(e) => patchDraft({ name: e.target.value })}
              />

              {/* Single-Entity View Switcher: Steps Flow <-> Live Python Translation */}
              <div
                className="inline-flex items-center p-0.5 rounded-xl bg-[#f4f5f7] border border-[#e4e4e7]/80 shrink-0"
                title="步骤流与代码为同一流程的两种实时表达形式，修改自动双向同步"
              >
                <button
                  type="button"
                  onClick={() => handleSwitchView('steps')}
                  className={cn(
                    'inline-flex items-center gap-1.5 px-3 py-1 rounded-lg text-xs font-medium transition',
                    viewMode === 'steps' ? 'bg-white text-[#18181b] shadow-sm' : 'text-[#71717a] hover:text-[#18181b]'
                  )}
                >
                  <Layers className="w-3.5 h-3.5" /> 步骤流
                </button>
                <button
                  type="button"
                  onClick={() => handleSwitchView('code')}
                  className={cn(
                    'inline-flex items-center gap-1.5 px-3 py-1 rounded-lg text-xs font-medium transition',
                    viewMode === 'code' ? 'bg-white text-[#18181b] shadow-sm' : 'text-[#71717a] hover:text-[#18181b]'
                  )}
                >
                  <Code2 className="w-3.5 h-3.5" /> 代码
                </button>
              </div>

              {dirty && <Badge variant="amber">未保存</Badge>}
            </div>

            {/* Right Execution & Utility Actions — Identical Full Capabilities in BOTH Steps & Code Views */}
            <div className="flex items-center gap-2 flex-wrap">
              <Tooltip>
                <TooltipTrigger asChild>
                  <Button variant="ghost" size="iconSm" onClick={handleExportJson}>
                    <Download className="w-3.5 h-3.5" />
                  </Button>
                </TooltipTrigger>
                <TooltipContent>导出流程 JSON</TooltipContent>
              </Tooltip>
              <Button variant="ghost" size="sm" onClick={() => setShowSettings(true)}>
                <Settings2 className="w-3.5 h-3.5" /> 设置
              </Button>
              <Button variant="ghost" size="sm" onClick={runDiagnosis} disabled={diagBusy}>
                {diagBusy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <ShieldAlert className="w-3.5 h-3.5 text-[#16a34a]" />}
                体检
                {diag && (diag.summary.errors > 0 || diag.summary.warnings > 0) && (
                  <Badge variant={diag.summary.errors > 0 ? 'rose' : 'amber'} className="ml-0.5 font-mono">
                    {diag.summary.errors + diag.summary.warnings}
                  </Badge>
                )}
              </Button>

              <Button variant="secondary" size="sm" onClick={handleSave} disabled={saving} className="ml-1">
                {saving ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Save className="w-3.5 h-3.5" />} 保存
              </Button>
              <Button
                variant="outline"
                size="sm"
                onClick={() => launchRun({ debug_mode: true, pause_on_error: true })}
                title="调试运行：自动收起主窗变成悬浮调试条，人工动键鼠即刻断点，支持接管续录"
              >
                <Bug className="w-3.5 h-3.5 text-[#b45309]" /> 调试
              </Button>
              <Button variant="brand" size="sm" onClick={() => launchRun({})}>
                <Play className="w-3.5 h-3.5 fill-current" /> 运行
              </Button>
              {viewMode === 'steps' && (
                <Tooltip>
                  <TooltipTrigger asChild>
                    <Button variant="ghost" size="iconSm" onClick={() => setShowInspector((v) => !v)}>
                      <PanelRight className={cn('w-4 h-4', showInspector && 'text-[#2563eb]')} />
                    </Button>
                  </TooltipTrigger>
                  <TooltipContent>{showInspector ? '收起右侧属性面板' : '展开右侧属性面板'}</TooltipContent>
                </Tooltip>
              )}
            </div>
          </div>

          {/* Live Interactive Debugger Control Ribbon (includes Human-Intervention Pause + Takeover Recording!) */}
          {isCurrentWfRunning && activeRun && (
            <div
              className={cn(
                'px-5 py-2.5 border-b flex items-center justify-between gap-3 flex-wrap',
                activeRun.paused_reason === 'error'
                  ? 'bg-[#fef2f2] border-[#fecaca]'
                  : activeRun.paused
                  ? 'bg-[#fffbeb] border-[#fde68a]'
                  : 'bg-[#eff6ff] border-[#bfdbfe]'
              )}
            >
              <div className="flex items-center gap-2.5 text-xs min-w-0">
                <span
                  className={cn(
                    'w-2 h-2 rounded-full shrink-0',
                    activeRun.paused_reason === 'error'
                      ? 'bg-[#dc2626]'
                      : activeRun.paused
                      ? 'bg-[#f59e0b]'
                      : 'bg-[#2563eb] animate-ping'
                  )}
                />
                <span className="font-semibold text-[#18181b] truncate">
                  {activeRun.paused_reason === 'error'
                    ? `出错冻结于「${activeRun.current_step_name}」— 右侧修改保存后点「重试」或直接「接管续录」`
                    : activeRun.paused_reason === 'human_intervention'
                    ? `✋ 检测到人工操作键鼠，已自动断点在「${activeRun.current_step_name}」`
                    : activeRun.paused_reason === 'approval'
                    ? `挂起等待手机协助「${activeRun.current_step_name}」...`
                    : activeRun.paused
                    ? `已暂停于「${activeRun.current_step_name}」`
                    : `正在执行「${activeRun.current_step_name}」`}
                </span>
              </div>
              <div className="flex items-center gap-2 shrink-0 flex-wrap">
                {activeRun.paused ? (
                  <>
                    <Button
                      variant="brand"
                      size="xs"
                      onClick={async () => {
                        await api.takeoverRecordRun(activeRun.run_id)
                        onNotify('已接管当前步骤并进入续录模式，按 ESC 自动插回流程', 'success')
                      }}
                    >
                      <CircleDot className="w-3 h-3" /> 接管续录
                    </Button>
                    <Button
                      variant="default"
                      size="xs"
                      onClick={async () => {
                        if (dirty) await handleSave()
                        await api.retryStepRun(activeRun.run_id)
                      }}
                    >
                      <RotateCcw className="w-3 h-3" /> 保存并重试
                    </Button>
                    <Button variant="outline" size="xs" onClick={() => api.stepOverRun(activeRun.run_id)}>
                      <StepForward className="w-3 h-3" /> 单步
                    </Button>
                    <Button variant="tonalBlue" size="xs" onClick={() => api.resumeRun(activeRun.run_id)}>
                      <Play className="w-3 h-3 fill-current" /> 继续
                    </Button>
                    <Button variant="outline" size="xs" onClick={() => api.skipStepRun(activeRun.run_id)}>
                      <SkipForward className="w-3 h-3" /> 跳过
                    </Button>
                  </>
                ) : (
                  <Button variant="outline" size="xs" onClick={() => api.pauseRun(activeRun.run_id)}>
                    <Pause className="w-3 h-3" /> 暂停
                  </Button>
                )}
                <Button variant="outline" size="xs" onClick={() => setShowLiveVars(!showLiveVars)}>
                  变量 ({Object.keys(liveVars).length})
                </Button>
                <Button variant="destructive" size="xs" onClick={() => api.stopRun(activeRun.run_id)}>
                  <Square className="w-3 h-3 fill-current" /> 停止
                </Button>
              </div>
            </div>
          )}

          {showLiveVars && isCurrentWfRunning && (
            <div className="px-4 py-2 bg-white border-b border-[#e4e4e7] max-h-32 overflow-y-auto font-mono text-[11px] text-[#1d4ed8]">
              <pre className="whitespace-pre-wrap break-all">{JSON.stringify(liveVars, null, 2)}</pre>
            </div>
          )}

          {/* Unified Primary Recording & Flow Action Bar — Shared identically by BOTH Steps & Code Views! */}
          <div className="px-5 py-2.5 bg-[#fafafa] border-b border-[#e4e4e7] space-y-2.5">
            <div className="flex items-center gap-2.5 flex-wrap">
              <Button
                variant={recording ? 'record' : 'recordSoft'}
                size="sm"
                onClick={() => toggleRecording(false)}
                className={cn(recording && 'animate-pulse')}
              >
                {recording ? <Square className="w-3.5 h-3.5 fill-current" /> : <CircleDot className="w-3.5 h-3.5" />}
                {recording ? `完成并保存 (${recCount}步 · ESC)` : '开始录制'}
              </Button>

              {recording && (
                <>
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => (recPaused ? api.recorderResume() : api.recorderPause())}
                  >
                    {recPaused ? <Play className="w-3.5 h-3.5" /> : <Pause className="w-3.5 h-3.5" />}
                    {recPaused ? '继续录' : '暂停'}
                  </Button>
                  <Button variant="ghost" size="sm" onClick={() => toggleRecording(true)}>
                    放弃
                  </Button>
                </>
              )}

              {!recording && draft.steps.length > 0 && (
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
                  <span>跑完接录</span>
                </Button>
              )}

              {/* On-demand shadcn Action Popover */}
              <ActionPickerPopover
                title="向流程末尾插入步骤"
                onSelect={(t) => insertStepAt(t)}
                trigger={
                  <Button variant="outline" size="sm">
                    <Plus className="w-3.5 h-3.5" /> 插入步骤
                  </Button>
                }
              />

              {/* One-Click Wrap Recorded Steps into Dynamic Card Loop */}
              {viewMode === 'steps' && !recording && draft.steps.length > 0 && (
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
                      onNotify('请勾选要循环执行的单张卡片操作步骤（如：发消息 + 返回列表），再点确认打包', 'info')
                    }
                  }}
                  title="把已经录好的平铺步骤一键打包进「遍历列表卡片」循环容器"
                >
                  <Repeat className="w-3.5 h-3.5 text-[#15803d]" />
                  {packMode ? '退出勾选' : '打包进循环'}
                </Button>
              )}

              {/* Smart wait compressor (appears only when helpful) */}
              {hasLongWait && (
                <Button
                  variant="tonalBlue"
                  size="sm"
                  onClick={() => {
                    const nextSteps = draft.steps.map((s) => {
                      if (s.type !== 'wait') return s
                      const raw = Number(s.params?.ms || 1000)
                      if (raw < 800) return s
                      return {
                        ...s,
                        name: `智能等待（原 ${(raw / 1000).toFixed(1)}s · 就绪即走）`,
                        params: {
                          ...s.params,
                          ms: raw,
                          smart_wait: true,
                          min_ms: 240,
                          idle_cap_ms: 1400,
                          max_wait_ms: Math.max(raw, 10000),
                        },
                      }
                    })
                    patchDraft({ steps: nextSteps })
                    if (viewMode === 'code') renderCodeForSteps(nextSteps)
                    onNotify('已将长停顿升级为智能加速等待（发呆秒过、慢加载自动等待）', 'success')
                  }}
                >
                  <Zap className="w-3.5 h-3.5" /> 智能浓缩停顿
                </Button>
              )}

              {/* Clean shadcn Popover for Recorder Options */}
              <Popover>
                <PopoverTrigger asChild>
                  <Button variant="ghost" size="sm" className="ml-auto">
                    <SlidersHorizontal className="w-3.5 h-3.5" />
                    <span className="hidden md:inline">录制偏好</span>
                  </Button>
                </PopoverTrigger>
                <PopoverContent align="end" className="w-72 p-3.5 space-y-3">
                  <div className="text-xs font-semibold text-[#18181b]">高保真录制选项</div>
                  <div className="space-y-2.5 text-xs">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-[#3f3f46]">录制停顿间隙</span>
                      <Switch
                        checked={recOpts.record_delays}
                        onCheckedChange={(v) => setRecOpts({ ...recOpts, record_delays: v })}
                      />
                    </div>
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-[#3f3f46]">自动记录窗口切换</span>
                      <Switch
                        checked={recOpts.auto_window_activate}
                        onCheckedChange={(v) => setRecOpts({ ...recOpts, auto_window_activate: v })}
                      />
                    </div>
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-[#3f3f46]">抓拍点击锚点缩略图</span>
                      <Switch
                        checked={recOpts.capture_thumbnails}
                        onCheckedChange={(v) => setRecOpts({ ...recOpts, capture_thumbnails: v })}
                      />
                    </div>
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-[#3f3f46]">使用相对窗口坐标</span>
                      <Switch
                        checked={recOpts.use_relative_coords}
                        onCheckedChange={(v) => setRecOpts({ ...recOpts, use_relative_coords: v })}
                      />
                    </div>
                  </div>
                </PopoverContent>
              </Popover>

              <span className="text-[11.5px] font-mono text-[#a1a1aa] tabular-nums hidden sm:inline">
                共 {totalStepCount} 步
              </span>
            </div>

            {/* Pack-Into-Loop Confirmation Banner */}
            {packMode && viewMode === 'steps' && (
              <div className="px-3.5 py-2 rounded-xl bg-[#f0fdf4] border border-[#bbf7d0] flex items-center justify-between gap-2 text-xs flex-wrap">
                <span className="text-[#166534] font-medium">
                  已勾选 <strong className="font-mono">{packIds.length}</strong> 个步骤 — 首尾之间未勾选的步骤（含智能等待）也会一并进循环体，保持原有节奏
                </span>
                <div className="flex items-center gap-2">
                  <Button variant="outline" size="xs" onClick={() => { setPackMode(false); setPackIds([]) }}>
                    取消
                  </Button>
                  <Button variant="brand" size="xs" disabled={packIds.length === 0} onClick={handlePackSelectedIntoLoop}>
                    <Repeat className="w-3 h-3" /> 打包成遍历卡片循环
                  </Button>
                </div>
              </div>
            )}

            {/* Active Recording Banner (with Live Branch/Loop Scope + Captured Results preview!) */}
            {recording && (
              <div className="px-3.5 py-2 rounded-xl bg-[#fef2f2] border border-[#fecaca] flex items-center justify-between gap-2 text-xs flex-wrap">
                <div className="flex items-center gap-2 min-w-0 flex-wrap">
                  <span className={cn('w-2 h-2 rounded-full shrink-0', recPaused ? 'bg-[#f59e0b]' : 'bg-[#dc2626] animate-ping')} />
                  <span className="font-semibold text-[#b91c1c] shrink-0">
                    {recPaused ? '录制已暂停' : `正在录制 · 已捕获 ${recCount} 步`}
                  </span>
                  {recScope.branch !== 'main' && (
                    <button
                      type="button"
                      onClick={async () => {
                        try {
                          await api.recorderScope('main')
                          setRecScope({ branch: 'main', step_id: '', label: '主流程' })
                          onNotify('已退回主流程继续录制', 'info')
                        } catch {}
                      }}
                      className={cn(
                        'px-2.5 py-0.5 rounded-full text-[11px] font-semibold border transition',
                        recScope.branch === 'loop' || recScope.branch === 'else'
                          ? 'bg-[#f0fdf4] border-[#bbf7d0] text-[#15803d] hover:bg-[#dcfce7]'
                          : 'bg-[#fffbeb] border-[#fde68a] text-[#b45309] hover:bg-[#fef3c7]'
                      )}
                    >
                      {recScope.branch === 'loop'
                        ? '当前：循环列表录制中（正在录单张卡片操作）'
                        : recScope.branch === 'else'
                        ? '当前：正常分支 (ELSE)'
                        : '当前：异常分支 (THEN)'}{' '}
                      · 点此退回主流程
                    </button>
                  )}
                  {Object.keys(recLiveVars).length > 0 && (
                    <div className="flex items-center gap-1 flex-wrap">
                      {Object.entries(recLiveVars).slice(0, 3).map(([k, v]) => (
                        <Badge key={k} variant="blue" className="font-mono">
                          {`{{${k}}}`}={String(v).slice(0, 12)}
                        </Badge>
                      ))}
                    </div>
                  )}
                  {recLastStep && <span className="font-mono text-[#52525b] truncate">最新：{recLastStep}</span>}
                </div>
                <span className="text-[11px] text-[#71717a] shrink-0">按 ESC 结束录制</span>
              </div>
            )}
          </div>

          {/* Body: Live Code Representation OR Visual Step-Flow Representation of the EXACT SAME workflow! */}
          {viewMode === 'code' ? (
            <div className="flex-1 flex flex-col min-h-0">
              <div className="flex-1 min-h-0">
                <ScriptModeEditor
                  code={codeText}
                  cdpUrl={draft.settings.cdp_url}
                  stepCount={totalStepCount}
                  syncError={codeSyncError}
                  syncing={codeSyncing}
                  onChange={handleCodeChange}
                  onSyncNow={() => {
                    syncCodeIntoDraft(true).then((ok) => {
                      if (ok) onNotify('代码已同步到步骤流并规范格式化', 'success')
                    })
                  }}
                  onToggleBreakpoint={async (sid) => {
                    if (!draft) return
                    const nextSteps = updateStepInTree(draft.steps, sid, (s) => ({ ...s, breakpoint: !s.breakpoint }))
                    patchDraft({ steps: nextSteps })
                    setSelectedStepId(sid)
                    if (!codeDirty) await renderCodeForSteps(nextSteps)
                  }}
                  onNotify={onNotify}
                />
              </div>
              {/* Shared Diagnostics Panel also available in Code view */}
              {diagOpen && diag && (
                <div className="border-t border-[#e4e4e7] bg-white max-h-48 flex flex-col">
                  <div className="px-4 py-2 border-b border-[#f0f1f4] flex items-center justify-between gap-2 text-xs bg-[#fafafa]">
                    <div className="flex items-center gap-2 min-w-0">
                      <span className="font-semibold text-[#18181b]">运行前静态体检</span>
                      <Badge variant="blue" className="font-mono">{diag.lane_label}</Badge>
                      <span className="font-mono text-[11px] text-[#71717a]">
                        健康分 {diag.score} · {diag.summary.errors} 错 / {diag.summary.warnings} 警
                      </span>
                    </div>
                    <button onClick={() => setDiagOpen(false)} className="p-1 rounded hover:bg-[#f4f4f5] text-[#71717a]">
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
                          onClick={async () => {
                            if (iss.step_id) {
                              await handleSwitchView('steps')
                              setSelectedStepId(iss.step_id)
                              setShowInspector(true)
                            }
                          }}
                          className={cn(
                            'px-3 py-2 rounded-xl border text-xs flex items-start gap-2.5 transition',
                            iss.step_id && 'cursor-pointer hover:shadow-sm',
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
              )}
            </div>
          ) : (
            <div className="flex-1 flex min-h-0 relative">
              {/* Center Spacious Step-Flow Canvas — Clean Airy Whitespace Inside Structured Frame */}
              <div className="flex-1 flex flex-col min-w-0 bg-[#f5f6f8]">
                {/* Centered Spacious Step Timeline */}
                <div className="flex-1 overflow-y-auto px-4 sm:px-6 py-5">
                  <div className="max-w-[780px] mx-auto">
                    {draft.steps.length === 0 ? (
                      <div className="rounded-2xl border border-dashed border-[#d4d4d8] bg-white p-10 text-center space-y-4">
                        <div className="w-12 h-12 rounded-2xl bg-[#eff6ff] border border-[#bfdbfe] text-[#1a73e8] mx-auto flex items-center justify-center">
                          <CircleDot className="w-6 h-6" />
                        </div>
                        <div className="space-y-1">
                          <h3 className="text-[15px] font-semibold text-[#18181b]">直接录制你的操作，一步步自动生成流程</h3>
                          <p className="text-xs text-[#71717a] max-w-md mx-auto leading-relaxed">
                            点击下方「开始录制」，切到任意网页或软件正常操作；途中可随时点悬浮条「提取结果」把屏幕文字/网页数据存成变量供后续粘贴或判断。
                          </p>
                        </div>
                        <div className="flex items-center justify-center gap-2.5 flex-wrap pt-1">
                          <Button variant="brand" onClick={() => toggleRecording(false)}>
                            <CircleDot className="w-4 h-4" /> 开始高保真录制
                          </Button>
                          {onOpenBlueprints && (
                            <Button variant="outline" onClick={onOpenBlueprints}>
                              <BookOpenCheck className="w-4 h-4 text-[#1a73e8]" /> 导入标准案例
                            </Button>
                          )}
                          <ActionPickerPopover
                            title="手动添加第一步"
                            onSelect={(t) => insertStepAt(t)}
                            trigger={
                              <Button variant="ghost">
                                <Plus className="w-4 h-4" /> 手动添加步骤
                              </Button>
                            }
                          />
                        </div>
                      </div>
                    ) : (
                      <div>
                        {/* 图例：一眼看懂四种节点的语义权重 */}
                        <div className="flex items-center gap-4 px-1 pb-2.5 text-[11px] text-[#a1a1aa] select-none">
                          <span className="inline-flex items-center gap-1.5">
                            <span className="w-4 h-2.5 rounded-md bg-white border border-[#e4e4e7]" /> 你的操作
                          </span>
                          <span className="inline-flex items-center gap-1.5">
                            <span className="w-4 h-2 rounded-full border border-dashed border-[#d4d4d8]" /> 等待间隙
                          </span>
                          <span className="inline-flex items-center gap-1.5">
                            <span className="w-4 h-2.5 rounded-md bg-[#fffbeb] border border-[#fde68a]" /> 判断 / 循环
                          </span>
                          <span className="inline-flex items-center gap-1.5">
                            <span className="w-4 h-2.5 rounded-md bg-[#f4f4f5] border border-[#e4e4e7]" /> 数据与辅助
                          </span>
                          <span className="ml-auto inline-flex items-center gap-1.5">
                            <span className="w-2 h-2 rounded-full bg-[#dc2626]" /> 点左侧行号设断点
                          </span>
                        </div>
                        {(() => {
                          let n = 0
                          return draft.steps.map((s, i) =>
                            renderStepCard(
                              s,
                              i,
                              0,
                              i === draft.steps.length - 1,
                              getStepPresentation(s.type) === 'connector' ? undefined : ++n
                            )
                          )
                        })()}

                        {/* Clean end-of-flow add trigger */}
                        <div className="pt-2 flex justify-center">
                          <ActionPickerPopover
                            title="在流程末尾追加步骤"
                            onSelect={(t) => insertStepAt(t)}
                            align="center"
                            trigger={
                              <button
                                type="button"
                                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl border border-dashed border-[#d4d4d8] hover:border-[#1a73e8] bg-white hover:bg-[#eff6ff]/40 text-xs font-medium text-[#71717a] hover:text-[#1a73e8] transition"
                              >
                                <Plus className="w-3.5 h-3.5" /> 追加新步骤
                              </button>
                            }
                          />
                        </div>
                      </div>
                    )}
                  </div>
                </div>

                {/* Collapsible Pre-Flight Problems Panel */}
                {diagOpen && diag && (
                  <div className="border-t border-[#e4e4e7] bg-white max-h-52 flex flex-col">
                    <div className="px-4 py-2 border-b border-[#f4f4f5] flex items-center justify-between gap-2 text-xs bg-[#fafafa]">
                      <div className="flex items-center gap-2 min-w-0">
                        <span className="font-semibold text-[#18181b]">运行前静态体检</span>
                        <Badge variant="blue" className="font-mono">
                          {diag.lane_label}
                        </Badge>
                        <span className="font-mono text-[11px] text-[#71717a]">
                          健康分 {diag.score} · {diag.summary.errors} 错 / {diag.summary.warnings} 警
                        </span>
                      </div>
                      <button onClick={() => setDiagOpen(false)} className="p-1 rounded hover:bg-[#f4f4f5] text-[#71717a]">
                        <X className="w-3.5 h-3.5" />
                      </button>
                    </div>
                    <div className="flex-1 overflow-y-auto p-2.5 space-y-1.5">
                      {diag.issues.length === 0 ? (
                        <div className="py-4 text-center text-xs text-[#16a34a] flex items-center justify-center gap-1.5">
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
                              }
                            }}
                            className={cn(
                              'px-3 py-2 rounded-xl border text-xs flex items-start gap-2.5 transition',
                              iss.step_id && 'cursor-pointer hover:shadow-sm',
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
                )}
              </div>

              {/* Right Step Inspector — Responsive (docked on xl:, crisp slide-over sheet below xl) */}
              {showInspector && (
                <>
                  <div
                    className="xl:hidden fixed inset-0 z-30 bg-black/20 backdrop-blur-[1px]"
                    onClick={() => setShowInspector(false)}
                  />
                  <div className="fixed xl:static right-0 top-14 bottom-7 xl:top-auto xl:bottom-auto z-40 xl:z-auto w-[372px] max-w-[92vw] shrink-0 border-l border-[#e4e4e7] bg-white shadow-xl xl:shadow-none flex flex-col">
                    <StepInspector
                      step={selectedStep}
                      stepState={selectedStep ? stepStates[selectedStep.id] : undefined}
                      workflow={draft}
                      allWorkflows={workflows}
                      onClose={() => setShowInspector(false)}
                      onChange={(updated) => patchDraft({ steps: updateStepInTree(draft.steps, updated.id, () => updated) })}
                      onRunFromHere={(sid) => launchRun({ debug_mode: true, pause_on_error: true, start_from_step_id: sid })}
                      onRunToHere={(sid) => launchRun({ debug_mode: true, pause_on_error: true, stop_after_step_id: sid })}
                      onReplayThenRecordAfter={(sid) => launchRun({ stop_after_step_id: sid, then_record: true })}
                      onInsertBefore={(sid, stepType, customParams) => {
                        const ns = createNewStep(stepType)
                        if (customParams) ns.params = { ...ns.params, ...customParams }
                        const idx = draft.steps.findIndex((s) => s.id === sid)
                        const next = [...draft.steps]
                        if (idx >= 0) next.splice(idx, 0, ns)
                        else next.push(ns)
                        patchDraft({ steps: next })
                        setSelectedStepId(ns.id)
                        onNotify(`已在当前步骤前插入「${ns.name}」`, 'success')
                      }}
                      onNotify={onNotify}
                    />
                  </div>
                </>
              )}
            </div>
          )}
        </div>
      )}

      {/* Workflow Settings Modal */}
      {showSettings && draft && (
        <div
          className="fixed inset-0 z-50 bg-slate-900/35 backdrop-blur-sm flex items-center justify-center p-4"
          onClick={() => setShowSettings(false)}
        >
          <div className="af-modal w-full max-w-2xl max-h-[88vh] flex flex-col overflow-hidden" onClick={(e) => e.stopPropagation()}>
            <div className="px-5 py-3.5 border-b border-[#f4f4f5] flex items-center justify-between">
              <h3 className="text-[15px] font-semibold text-[#18181b]">流程运行参数与触发配置</h3>
              <button onClick={() => setShowSettings(false)} className="p-1.5 rounded-lg hover:bg-[#f4f4f5] text-[#71717a]">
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
                    <span>智能浓缩停顿</span>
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

              <div>
                <label className="af-label">默认流程变量 JSON</label>
                <textarea
                  rows={3}
                  className="af-input font-mono text-xs"
                  value={varsJsonText}
                  onChange={(e) => {
                    setVarsJsonText(e.target.value)
                    setDirty(true)
                  }}
                />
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
            <div className="px-5 py-3 border-t border-[#f4f4f5] flex justify-end gap-2 bg-[#fafafa]">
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
