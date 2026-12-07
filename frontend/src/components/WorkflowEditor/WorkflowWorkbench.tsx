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
  Crosshair,
  Crop,
  Settings2,
  Search,
  ArrowUp,
  ArrowDown,
  Power,
  Download,
  Upload,
  FileCode2,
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
} from 'lucide-react'
import { api } from '../../api/client'
import { ACTION_CATEGORIES, ACTION_DEFS, ACTION_MAP, createNewStep, getCategoryMeta } from '../../constants/actions'
import type { ActiveRunInfo, StepExecState, Workflow, WorkflowDiagnosis, WorkflowStep } from '../../types'
import { StepInspector } from './StepInspector'
import { ScriptModeEditor } from './ScriptModeEditor'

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
  newStep: WorkflowStep
): WorkflowStep[] {
  return steps.map((s) => {
    if (s.id === parentId) {
      return { ...s, [branch]: [...(s[branch] || []), newStep] }
    }
    return {
      ...s,
      children: s.children?.length ? addChildStepInTree(s.children, parentId, branch, newStep) : [],
      else_children: s.else_children?.length ? addChildStepInTree(s.else_children, parentId, branch, newStep) : [],
    }
  })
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
  const [insertTarget, setInsertTarget] = useState<{ parentId: string; branch: 'children' | 'else_children' } | null>(null)
  const [paletteQuery, setPaletteQuery] = useState('')
  const [showAllActions, setShowAllActions] = useState(false)
  const [wfSearch, setWfSearch] = useState('')
  const [showSettings, setShowSettings] = useState(false)
  const [showRecConfig, setShowRecConfig] = useState(false)
  const [showLiveVars, setShowLiveVars] = useState(false)
  const [varsJsonText, setVarsJsonText] = useState('{}')
  const [copiedWebhook, setCopiedWebhook] = useState(false)
  const [diag, setDiag] = useState<WorkflowDiagnosis | null>(null)
  const [diagOpen, setDiagOpen] = useState(false)
  const [diagBusy, setDiagBusy] = useState(false)

  // High-fidelity Recorder state & options
  const [recording, setRecording] = useState(false)
  const [recPaused, setRecPaused] = useState(false)
  const [recCount, setRecCount] = useState(0)
  const [recLastStep, setRecLastStep] = useState('')
  const [recScope, setRecScope] = useState<{ branch: 'main' | 'then' | 'else'; step_id: string; label: string }>({
    branch: 'main',
    step_id: '',
    label: '主流程',
  })
  const [recOpts, setRecOpts] = useState({
    record_delays: true,
    min_delay_ms: 400,
    delay_mode: 'wait_step' as 'wait_step' | 'inline',
    auto_window_activate: true,
    use_relative_coords: false,
    capture_thumbnails: true,
  })
  const [quickBusy, setQuickBusy] = useState('')
  const dragIdxRef = useRef<number | null>(null)
  const fileInputRef = useRef<HTMLInputElement | null>(null)

  const currentWf = workflows.find((w) => w.id === selectedId) || workflows[0] || null

  // Sync draft when switching workflow OR when backend auto-stitches recorded steps!
  useEffect(() => {
    if (currentWf && (!draft || draft.id !== currentWf.id)) {
      const cloned = JSON.parse(JSON.stringify(currentWf))
      setDraft(cloned)
      setVarsJsonText(JSON.stringify(cloned.variables || {}, null, 2))
      setDirty(false)
      setSelectedStepId(cloned.steps?.[0]?.id || null)
      setInsertTarget(null)
      setDiag(null)
      setDiagOpen(false)
    }
  }, [currentWf?.id, workflows.length])

  // Reload fresh workflow directly from server after recorder finishes (via ESC / Pill / Replay-Then-Record)
  useEffect(() => {
    if (recorderTick > 0 && draft?.id) {
      api
        .getWorkflow(draft.id)
        .then((fresh) => {
          setDraft(fresh)
          setDirty(false)
          if (fresh.steps?.length) setSelectedStepId(fresh.steps[fresh.steps.length - 1].id)
        })
        .catch(() => {})
    }
  }, [recorderTick])

  // Poll recorder live status
  useEffect(() => {
    const syncRec = async () => {
      try {
        const st = await api.recorderStatus()
        setRecording(!!st.recording)
        setRecPaused(!!st.paused)
        setRecCount(st.step_count || 0)
        setRecLastStep(st.last_step || '')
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

  // Ctrl+S shortcut to save workflow smoothly
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
        e.preventDefault()
        if (draft) handleSave()
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [draft, dirty, varsJsonText])

  const patchDraft = (patch: Partial<Workflow>) => {
    setDraft((prev) => (prev ? { ...prev, ...patch } : prev))
    setDirty(true)
  }

  const runDiagnosis = async () => {
    if (!draft) return
    setDiagBusy(true)
    try {
      const res = await api.diagnoseDraft(draft, draft.id)
      setDiag(res)
      setDiagOpen(true)
      if (res.summary.errors === 0 && res.summary.warnings === 0) {
        onNotify(`体检通过（${res.score} 分 · ${res.lane_label}）`, 'success')
      } else {
        onNotify(
          `体检发现 ${res.summary.errors} 个错误、${res.summary.warnings} 个警告，点击下方问题可直接定位步骤`,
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
      let parsedVars = draft.variables
      try {
        parsedVars = JSON.parse(varsJsonText || '{}')
      } catch {
        onNotify('流程变量 JSON 格式有误，已保留上次有效变量', 'warn')
      }
      const saved = await api.updateWorkflow(draft.id, {
        name: draft.name,
        description: draft.description,
        category: draft.category,
        tags: draft.tags,
        mode: draft.mode,
        steps: draft.steps,
        script_code: draft.script_code,
        variables: parsedVars,
        settings: draft.settings,
        hotkey: draft.hotkey || null,
      })
      setDraft(saved)
      setDirty(false)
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
    const target = dirty ? await handleSave() : draft
    if (!target) return
    try {
      const res = await api.runWorkflow(target.id, {
        ...opts,
        record_options: opts.then_record ? recOpts : undefined,
      })
      onRunStarted(res.run_id)
      if (opts.then_record) {
        onNotify('正在自动复现前置步骤，完成后将响铃并自动开启衔接追加录制（按 ESC 结束）！', 'info')
      } else if (opts.debug_mode) {
        onNotify('已进入断点调试模式：遇断点或报错将冻结现场，可修改保存后原地重试！', 'info')
      } else {
        onNotify(`已启动执行「${target.name}」(按 F12 急停)`, 'info')
      }
    } catch (e: any) {
      onNotify(`启动失败: ${e.message}`, 'error')
    }
  }

  const handleCreateWorkflow = async (mode: 'steps' | 'script') => {
    try {
      const created = await api.createWorkflow({
        name: mode === 'steps' ? `新建预设流程 ${workflows.length + 1}` : `新建动态脚本 ${workflows.length + 1}`,
        description: mode === 'steps' ? '可视化步骤编排流程' : '自由 Python 动态脚本任务',
        category: '自定义',
        mode,
        steps: [],
        script_code: mode === 'script' ? `# AutoForge 动态 Python 脚本\nctx.log('开始执行...')\n` : '',
      })
      await onRefresh()
      onSelect(created.id)
      setDraft(created)
      setVarsJsonText('{}')
      setDirty(false)
      setSelectedStepId(null)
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
      onNotify(`已成功导入「${created.name}」`, 'success')
    } catch (err: any) {
      onNotify(`导入失败: ${err.message}`, 'error')
    } finally {
      if (fileInputRef.current) fileInputRef.current.value = ''
    }
  }

  const handleConvertToPython = async () => {
    if (!draft) return
    if (dirty) await handleSave()
    try {
      const res = await api.toPython(draft.id)
      patchDraft({ mode: 'script', script_code: res.code })
      onNotify('已将所有可视化步骤无损转换为 Python 动态脚本！', 'success')
    } catch (e: any) {
      onNotify(e.message, 'error')
    }
  }

  const addStep = (type: string) => {
    if (!draft) return
    const ns = createNewStep(type)
    if (insertTarget) {
      patchDraft({ steps: addChildStepInTree(draft.steps, insertTarget.parentId, insertTarget.branch, ns) })
    } else {
      patchDraft({ steps: [...draft.steps, ns] })
    }
    setSelectedStepId(ns.id)
  }

  const handleQuickPickClick = async () => {
    if (!draft) return
    setQuickBusy('pick')
    onNotify('请左键点击屏幕目标位置，将直接生成「鼠标点击」步骤', 'info')
    try {
      const res = await api.pickPoint()
      if (!res.cancelled) {
        const ns = createNewStep('mouse_click')
        const wTitle = res.window?.title || ''
        ns.name = `点击${wTitle ? `「${wTitle.slice(0, 14)}」` : ''} (${res.x}, ${res.y})`
        ns.params = { ...ns.params, x: res.x, y: res.y, window_title: wTitle, rel_x: res.rel_x ?? 0, rel_y: res.rel_y ?? 0 }
        patchDraft({ steps: [...draft.steps, ns] })
        setSelectedStepId(ns.id)
        onNotify(`已添加点击步骤 (${res.x}, ${res.y})`, 'success')
      }
    } catch (e: any) {
      onNotify(e.message, 'error')
    } finally {
      setQuickBusy('')
    }
  }

  const handleQuickCropImageClick = async () => {
    if (!draft) return
    setQuickBusy('crop')
    onNotify('请拖拽框选屏幕图标/按钮，将直接保存模板并生成「找图点击」步骤', 'info')
    try {
      const res = await api.cropRegion(true, '')
      if (!res.cancelled && res.filename) {
        const ns = createNewStep('image_click')
        ns.name = `找图点击「${res.filename.replace('.png', '')}」`
        ns.params = { ...ns.params, template: res.filename }
        patchDraft({ steps: [...draft.steps, ns] })
        setSelectedStepId(ns.id)
        onNotify(`已创建找图点击步骤：${res.filename}`, 'success')
      }
    } catch (e: any) {
      onNotify(e.message, 'error')
    } finally {
      setQuickBusy('')
    }
  }

  const toggleRecording = async (discard = false) => {
    if (!draft) return
    if (!recording) {
      const saved = dirty ? await handleSave() : draft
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
        onNotify('高保真录制已开启！请切到目标软件/网页操作，完成后按 ESC 或点「停止录制」自动生成步骤', 'info')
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
          if (res.workflow.steps?.length) {
            setSelectedStepId(res.workflow.steps[res.workflow.steps.length - 1].id)
          }
          await onRefresh()
        } else if (res.steps?.length) {
          patchDraft({ steps: [...draft.steps, ...res.steps] })
        }
        if (res.step_count > 0) {
          onNotify(`录制完成，已成功生成并保存 ${res.step_count} 个步骤！`, 'success')
        } else {
          onNotify('本次未捕获到桌面点击或按键操作（点击控制台窗口内不会录制）', 'warn')
        }
      } catch (e: any) {
        onNotify(e.message, 'error')
      }
    }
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

  const selectedStep = draft && selectedStepId ? findStepInTree(draft.steps, selectedStepId) : null
  const isCurrentWfRunning = activeRun && draft && activeRun.workflow_id === draft.id

  const renderStepSummary = (step: WorkflowStep) => {
    const p = step.params || {}
    switch (step.type) {
      case 'mouse_click':
        return p.relative_to_window ? `相对「${p.window_title?.slice(0, 12)}」(${p.rel_x},${p.rel_y})` : `(${p.x}, ${p.y}) · ${p.button}${p.clicks > 1 ? `×${p.clicks}` : ''}`
      case 'text_input':
        return `${p.click_first ? `🎯(${p.x},${p.y}) ` : ''}[${p.mode}] "${String(p.text || '').slice(0, 26)}"`
      case 'window_activate':
        return `窗口: ${p.title_pattern || p.process_pattern || '未指定'}`
      case 'uia_click':
      case 'uia_set_text':
        return `UIA: ${p.control_name || p.automation_id || p.control_type || '未配置'}`
      case 'image_click':
      case 'image_wait':
        return `模板: ${p.template || '未选择'} (${Math.round((p.confidence || 0.82) * 100)}%)`
      case 'ocr_click':
        return `找字: "${p.query || ''}"`
      case 'web_goto':
        return p.url || ''
      case 'web_click':
      case 'web_input':
      case 'web_wait':
      case 'web_extract':
        return `${p.selector || '未拾取选择器'}${step.type === 'web_input' ? ` ← "${String(p.text || '').slice(0, 16)}"` : ''}`
      case 'human_approval':
        return `📱 ${p.approval_type === 'text_input' ? '文本反写' : p.approval_type === 'click_point' ? '点图回传' : p.approval_type}${p.target_x != null && p.target_y != null ? ` 🎯(${p.target_x},${p.target_y})` : ''} → {{${p.save_to || 'client_feedback'}}}`
      case 'pool_pop':
        return `📦 池「${p.pool_name || '未选'}」→ {{${p.save_to || 'pool_item'}}}`
      case 'pool_push':
        return `📦 写入「${p.pool_name || '未选'}」`
      case 'hotkey':
        return String(p.keys || '').toUpperCase()
      case 'wait':
        return p.smart_wait
          ? `⚡ 智能等待（就绪即走 · 封顶 ${p.idle_cap_ms || 1400}ms / 加载上限 ${Math.round((p.max_wait_ms || 10000) / 1000)}s）`
          : p.min_ms && p.max_ms
          ? `随机 ${p.min_ms}~${p.max_ms}ms`
          : `${p.ms || 1000}ms`
      case 'loop':
        return p.loop_mode === 'times' ? `重复 ${p.times} 次` : p.loop_mode === 'for_each' ? `遍历 ${p.items}` : `while ${p.expression}`
      case 'condition_if':
        return `if ${p.expression}`
      case 'python_script':
        return `${String(p.code || '').split('\n').length} 行 Python 代码`
      default:
        return ''
    }
  }

  const renderStepCard = (step: WorkflowStep, idx: number, depth = 0) => {
    const def = ACTION_MAP[step.type]
    const cat = getCategoryMeta(def?.category || 'control')
    const isSelected = selectedStepId === step.id
    const st = stepStates[step.id]
    const stName = st?.status

    return (
      <div key={step.id} className={depth > 0 ? 'ml-6 mt-1.5 border-l border-slate-700/80 pl-3' : ''}>
        <div
          draggable={depth === 0}
          onDragStart={() => (dragIdxRef.current = idx)}
          onDragOver={(e) => depth === 0 && e.preventDefault()}
          onDrop={() => {
            if (depth === 0 && dragIdxRef.current !== null) {
              reorderTopLevel(dragIdxRef.current, idx)
              dragIdxRef.current = null
            }
          }}
          onClick={(e) => {
            e.stopPropagation()
            setSelectedStepId(step.id)
          }}
          className={`group flex items-center gap-2.5 px-3 py-2.5 rounded-2xl border cursor-pointer transition duration-150 ${
            stName === 'running'
              ? 'bg-[#e8f0fe] border-[#1a73e8] shadow-sm'
              : stName === 'error' || stName === 'error_paused'
              ? 'bg-[#fce8e6] border-[#d93025]'
              : stName === 'paused'
              ? 'bg-[#fef7e0] border-[#f9ab00]'
              : stName === 'waiting_approval'
              ? 'bg-[#f3e8fd] border-[#9334e6]'
              : isSelected
              ? 'bg-[#e8f0fe]/70 border-[#1a73e8]/60 shadow-[0_2px_10px_rgba(26,115,232,0.12)]'
              : 'bg-white border-slate-200/90 hover:border-slate-300 hover:shadow-sm'
          } ${!step.enabled ? 'opacity-45' : ''}`}
        >
          {/* Breakpoint Gutter Dot */}
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation()
              if (!draft) return
              patchDraft({
                steps: updateStepInTree(draft.steps, step.id, (s) => ({ ...s, breakpoint: !s.breakpoint })),
              })
            }}
            className="w-4 h-4 flex items-center justify-center shrink-0"
            title={step.breakpoint ? '点击取消断点' : '点击设置断点（调试运行至此步前暂停）'}
          >
            <span
              className={`w-2.5 h-2.5 rounded-full transition ${
                step.breakpoint ? 'bg-rose-500 ring-2 ring-rose-500/40' : 'bg-slate-800 group-hover:bg-slate-600'
              }`}
            />
          </button>

          {/* Step Index / Status Icon */}
          <span className="w-6 h-6 rounded-lg bg-[#f1f3f4] text-[11px] font-mono text-[#5f6368] flex items-center justify-center shrink-0">
            {stName === 'ok' ? (
              <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400" />
            ) : stName === 'error' || stName === 'error_paused' ? (
              <XCircle className="w-3.5 h-3.5 text-rose-400" />
            ) : stName === 'running' ? (
              <Loader2 className="w-3.5 h-3.5 text-cyan-300 animate-spin" />
            ) : stName === 'waiting_approval' ? (
              <Smartphone className="w-3.5 h-3.5 text-fuchsia-300" />
            ) : (
              idx + 1
            )}
          </span>

          {/* Click Visual Thumbnail Preview */}
          {step.thumbnail && (
            <img
              src={`/media/thumbnails/${step.thumbnail}`}
              alt="thumb"
              className="w-11 h-7 rounded object-cover border border-slate-700/80 shrink-0"
            />
          )}

          <div className="flex-1 min-w-0">
            <div className="flex items-center gap-1.5">
              <span className="text-xs font-medium text-slate-100 truncate">{step.name}</span>
              <span className={`text-[10px] px-1.5 py-0.5 rounded border font-mono shrink-0 ${cat.badgeClass}`}>
                {def?.label || step.type}
              </span>
              {step.delay_before_ms > 0 && (
                <span className="text-[10px] font-mono text-amber-400/80 shrink-0">+{step.delay_before_ms}ms</span>
              )}
              {st?.duration_ms !== undefined && stName === 'ok' && (
                <span className="text-[10px] font-mono text-emerald-400/80 shrink-0">{st.duration_ms}ms</span>
              )}
            </div>
            <div className="text-[11px] font-mono text-slate-400 truncate mt-0.5">{renderStepSummary(step)}</div>
            {step.comment && (
              <div className="text-[11px] text-slate-500 truncate mt-0.5">{step.comment}</div>
            )}
            {st?.error && (
              <div className="text-[11px] font-mono text-rose-300 truncate mt-0.5">✗ {st.error}</div>
            )}
          </div>

          {/* Per-Step Quick Debug & Edit Actions */}
          <div className="flex items-center gap-0.5 opacity-0 group-hover:opacity-100 transition shrink-0">
            {depth === 0 && (
              <>
                <button
                  onClick={(e) => {
                    e.stopPropagation()
                    launchRun({ debug_mode: true, pause_on_error: true, stop_after_step_id: step.id })
                  }}
                  className="p-1 rounded hover:bg-cyan-500/20 text-slate-400 hover:text-cyan-300"
                  title="运行到此步停下"
                >
                  <StepForward className="w-3.5 h-3.5" />
                </button>
                <button
                  onClick={(e) => {
                    e.stopPropagation()
                    launchRun({ debug_mode: true, pause_on_error: true, start_from_step_id: step.id })
                  }}
                  className="p-1 rounded hover:bg-blue-500/20 text-slate-400 hover:text-blue-300"
                  title="从此步往后运行"
                >
                  <FastForward className="w-3.5 h-3.5" />
                </button>
                <button
                  onClick={(e) => {
                    e.stopPropagation()
                    launchRun({ stop_after_step_id: step.id, then_record: true })
                  }}
                  className="p-1 rounded hover:bg-violet-500/25 text-slate-400 hover:text-violet-300"
                  title="先运行到此步，完成后立即衔接追加录制！"
                >
                  <CircleDot className="w-3.5 h-3.5 text-rose-400" />
                </button>
                <button
                  onClick={(e) => {
                    e.stopPropagation()
                    moveTopLevelStep(idx, -1)
                  }}
                  className="p-1 rounded hover:bg-slate-700 text-slate-400 hover:text-white"
                  title="上移"
                >
                  <ArrowUp className="w-3.5 h-3.5" />
                </button>
                <button
                  onClick={(e) => {
                    e.stopPropagation()
                    moveTopLevelStep(idx, 1)
                  }}
                  className="p-1 rounded hover:bg-slate-700 text-slate-400 hover:text-white"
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
                if (depth === 0) {
                  const arr = [...draft.steps]
                  arr.splice(idx + 1, 0, cloned)
                  patchDraft({ steps: arr })
                  setSelectedStepId(cloned.id)
                }
              }}
              className="p-1 rounded hover:bg-slate-700 text-slate-400 hover:text-cyan-300"
              title="复制此步骤"
            >
              <Copy className="w-3.5 h-3.5" />
            </button>
            <button
              onClick={(e) => {
                e.stopPropagation()
                if (!draft) return
                patchDraft({ steps: updateStepInTree(draft.steps, step.id, (s) => ({ ...s, enabled: !s.enabled })) })
              }}
              className={`p-1 rounded hover:bg-slate-700 ${step.enabled ? 'text-emerald-400' : 'text-slate-500'}`}
              title={step.enabled ? '禁用此步骤' : '启用此步骤'}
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
              className="p-1 rounded hover:bg-rose-900/60 text-slate-400 hover:text-rose-300"
              title="删除步骤"
            >
              <Trash2 className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>

        {/* Nested Children for Loop / Condition_IF */}
        {(def?.hasChildren || def?.hasElse) && (
          <div className="mt-1 space-y-1.5">
            {def?.hasChildren && (
              <div className="ml-4 pl-2 border-l-2 border-cyan-500/30">
                <div className="flex items-center justify-between py-1">
                  <span className="text-[11px] font-medium text-cyan-400">
                    {step.type === 'condition_if' ? '↳ 满足条件执行 (THEN)' : '↳ 循环体内步骤'}
                  </span>
                  <button
                    onClick={() =>
                      setInsertTarget(
                        insertTarget?.parentId === step.id && insertTarget.branch === 'children'
                          ? null
                          : { parentId: step.id, branch: 'children' }
                      )
                    }
                    className={`text-[11px] px-2 py-0.5 rounded ${
                      insertTarget?.parentId === step.id && insertTarget.branch === 'children'
                        ? 'bg-cyan-500 text-white'
                        : 'bg-slate-800 text-cyan-300 hover:bg-slate-700'
                    }`}
                  >
                    {insertTarget?.parentId === step.id && insertTarget.branch === 'children' ? '正在向此处添加(点击左侧动作)' : '+ 添加子步骤'}
                  </button>
                </div>
                {(step.children || []).map((ch, ci) => renderStepCard(ch, ci, depth + 1))}
              </div>
            )}
            {def?.hasElse && (
              <div className="ml-4 pl-2 border-l-2 border-amber-500/30">
                <div className="flex items-center justify-between py-1">
                  <span className="text-[11px] font-medium text-amber-400">↳ 否则执行 (ELSE)</span>
                  <button
                    onClick={() =>
                      setInsertTarget(
                        insertTarget?.parentId === step.id && insertTarget.branch === 'else_children'
                          ? null
                          : { parentId: step.id, branch: 'else_children' }
                      )
                    }
                    className={`text-[11px] px-2 py-0.5 rounded ${
                      insertTarget?.parentId === step.id && insertTarget.branch === 'else_children'
                        ? 'bg-amber-500 text-obsidian-950'
                        : 'bg-slate-800 text-amber-300 hover:bg-slate-700'
                    }`}
                  >
                    + 添加 Else 步骤
                  </button>
                </div>
                {(step.else_children || []).map((ch, ci) => renderStepCard(ch, ci, depth + 1))}
              </div>
            )}
          </div>
        )}
      </div>
    )
  }

  const filteredWorkflows = workflows.filter(
    (w) => !wfSearch || w.name.toLowerCase().includes(wfSearch.toLowerCase()) || w.category.toLowerCase().includes(wfSearch.toLowerCase())
  )

  const webhookUrl = draft ? `${window.location.origin}/api/webhooks/${draft.id}?token=${draft.webhook_token}` : ''

  return (
    <div className="h-full flex min-h-0">
      {/* Column 1: Workflow Preset Library */}
      <div className="w-56 shrink-0 border-r border-slate-200/80 bg-white flex flex-col">
        <div className="p-3 border-b border-slate-100 space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-semibold uppercase tracking-wider text-[#5f6368]">我的流程库</span>
            <div className="flex items-center gap-0.5">
              {onOpenBlueprints && (
                <button onClick={onOpenBlueprints} className="af-btn-ghost p-1" title="从标准案例库一键导入">
                  <BookOpenCheck className="w-3.5 h-3.5 text-sky-400" />
                </button>
              )}
              <button onClick={() => fileInputRef.current?.click()} className="af-btn-ghost p-1" title="导入 JSON 流程">
                <Upload className="w-3.5 h-3.5" />
              </button>
            </div>
            <input ref={fileInputRef} type="file" accept=".json" className="hidden" onChange={handleImportJson} />
          </div>
          <div className="relative">
            <Search className="w-3.5 h-3.5 text-slate-500 absolute left-2.5 top-2.5" />
            <input className="af-input pl-8 text-xs py-1.5" placeholder="搜索流程..." value={wfSearch} onChange={(e) => setWfSearch(e.target.value)} />
          </div>
          <div className="grid grid-cols-2 gap-1.5">
            <button onClick={() => handleCreateWorkflow('steps')} className="af-btn-primary text-xs py-1.5 px-2"><Plus className="w-3.5 h-3.5" /> 步骤流</button>
            <button onClick={() => handleCreateWorkflow('script')} className="af-btn-secondary text-xs py-1.5 px-2"><Code2 className="w-3.5 h-3.5 text-violet-400" /> 脚本</button>
          </div>
        </div>

        <div className="flex-1 overflow-y-auto p-2 space-y-1">
          {filteredWorkflows.map((w) => {
            const active = draft?.id === w.id
            return (
              <div
                key={w.id}
                onClick={() => onSelect(w.id)}
                className={`group p-2.5 rounded-xl border cursor-pointer transition duration-150 ${
                  active
                    ? 'bg-[#e8f0fe] border-[#c2e7ff] text-[#1967d2]'
                    : 'bg-transparent border-transparent hover:bg-[#f1f3f4] text-[#3c4043]'
                }`}
              >
                <div className="flex items-center justify-between gap-1">
                  <div className="flex items-center gap-1.5 min-w-0">
                    {w.mode === 'script' ? <Code2 className="w-3.5 h-3.5 text-violet-400 shrink-0" /> : <Layers className="w-3.5 h-3.5 text-sky-400 shrink-0" />}
                    <span className="text-xs font-medium truncate">{w.name}</span>
                  </div>
                  <div className="flex items-center gap-0.5 opacity-0 group-hover:opacity-100">
                    <button onClick={(e) => { e.stopPropagation(); handleDuplicate(w.id) }} className="p-0.5 hover:text-sky-300"><Copy className="w-3 h-3" /></button>
                    <button onClick={(e) => { e.stopPropagation(); handleDelete(w.id) }} className="p-0.5 hover:text-rose-400"><Trash2 className="w-3 h-3" /></button>
                  </div>
                </div>
                <div className="flex items-center justify-between mt-1 text-[10.5px] text-slate-500">
                  <span className="font-mono tabular-nums">{w.mode === 'script' ? 'Python' : `${w.steps.length} 步`}</span>
                  {w.hotkey && <span className="font-mono text-sky-400/80">{w.hotkey}</span>}
                </div>
              </div>
            )
          })}
        </div>
      </div>

      {/* Main Editor Workspace */}
      {!draft ? (
        <div className="flex-1 flex items-center justify-center text-slate-500">请选择或创建一个工作流</div>
      ) : (
        <div className="flex-1 flex flex-col min-w-0 min-h-0">
          {/* Workflow Header Bar */}
          <div className="px-4 py-2 border-b border-slate-200/80 bg-white flex items-center justify-between gap-2 flex-wrap">
            <div className="flex items-center gap-2.5 min-w-0 flex-1">
              <input
                className="bg-transparent text-[14px] font-semibold text-[#202124] focus:outline-none focus:bg-[#f8fafd] rounded-xl px-2.5 py-1 min-w-[160px] max-w-xs border border-transparent focus:border-[#1a73e8] transition"
                value={draft.name}
                onChange={(e) => patchDraft({ name: e.target.value })}
              />
              <div className="af-segmented shrink-0">
                <button
                  onClick={() => patchDraft({ mode: 'steps' })}
                  className={`af-segmented-item py-1 px-2.5 ${draft.mode === 'steps' ? 'af-segmented-item-active' : ''}`}
                >
                  <Layers className="w-3.5 h-3.5 text-sky-400" /> 步骤流
                </button>
                <button
                  onClick={() => patchDraft({ mode: 'script' })}
                  className={`af-segmented-item py-1 px-2.5 ${draft.mode === 'script' ? 'af-segmented-item-active' : ''}`}
                >
                  <Code2 className="w-3.5 h-3.5 text-violet-400" /> Python
                </button>
              </div>
              {dirty && <span className="text-[11px] px-2 py-0.5 rounded-full bg-amber-500/15 text-amber-300 border border-amber-500/25 shrink-0">未保存</span>}
            </div>

            <div className="flex items-center gap-1.5 flex-wrap">
              {draft.mode === 'steps' && (
                <button onClick={handleConvertToPython} className="af-btn-ghost text-xs py-1.5 px-2.5" title="一键无损转换为 Python 动态脚本">
                  <FileCode2 className="w-3.5 h-3.5 text-violet-400" /> 转代码
                </button>
              )}
              <button onClick={handleExportJson} className="af-btn-ghost text-xs py-1.5 px-2" title="导出 JSON">
                <Download className="w-3.5 h-3.5" />
              </button>
              <button onClick={() => setShowSettings(true)} className="af-btn-ghost text-xs py-1.5 px-2.5">
                <Settings2 className="w-3.5 h-3.5 text-slate-300" /> 设置
              </button>
              <button
                onClick={runDiagnosis}
                disabled={diagBusy}
                className="af-btn-ghost text-xs py-1.5 px-2.5"
                title="IDEA 级运行前静态体检：检查选择器、数据池、图像模板、加密凭据、Python 语法与并发资源类型"
              >
                {diagBusy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <ShieldAlert className="w-3.5 h-3.5 text-emerald-400" />}
                体检
                {diag && (diag.summary.errors > 0 || diag.summary.warnings > 0) && (
                  <span
                    className={`px-1.5 py-0.2 rounded-full text-[10px] font-mono ${
                      diag.summary.errors > 0 ? 'bg-rose-500/25 text-rose-300' : 'bg-amber-500/25 text-amber-300'
                    }`}
                  >
                    {diag.summary.errors + diag.summary.warnings}
                  </span>
                )}
              </button>
              <div className="h-4 w-px bg-white/[0.08] mx-0.5" />
              <button onClick={handleSave} disabled={saving} className="af-btn-secondary text-xs py-1.5 px-3">
                {saving ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Save className="w-3.5 h-3.5 text-sky-400" />} 保存
              </button>
              {draft.mode === 'steps' && (
                <button
                  onClick={() => launchRun({ debug_mode: true, pause_on_error: true })}
                  className="af-btn-secondary text-xs py-1.5 px-3"
                  title="断点调试运行：遇断点或报错冻结现场，支持修改后原地重试"
                >
                  <Bug className="w-3.5 h-3.5 text-amber-400" /> 调试
                </button>
              )}
              <button onClick={() => launchRun({})} className="af-btn-primary text-xs py-1.5 px-3.5">
                <Play className="w-3.5 h-3.5 fill-current" /> 运行
              </button>
            </div>
          </div>

          {/* Live Interactive Debugger Control Ribbon (shows when paused/running this workflow!) */}
          {isCurrentWfRunning && activeRun && (
            <div className={`px-4 py-2 border-b flex items-center justify-between gap-3 flex-wrap ${
              activeRun.paused_reason === 'error'
                ? 'bg-[#fce8e6] border-[#f6aea9]'
                : activeRun.paused
                ? 'bg-[#fef7e0] border-[#fdd663]'
                : 'bg-[#e8f0fe] border-[#c2e7ff]'
            }`}>
              <div className="flex items-center gap-2 text-xs min-w-0">
                <span className={`w-2 h-2 rounded-full shrink-0 ${activeRun.paused_reason === 'error' ? 'bg-rose-400' : activeRun.paused ? 'bg-amber-400' : 'bg-cyan-400 animate-ping'}`} />
                <span className="font-semibold text-white truncate">
                  {activeRun.paused_reason === 'error'
                    ? `出错冻结于「${activeRun.current_step_name}」— 可在右侧修改步骤并保存后点「重试当前步」`
                    : activeRun.paused_reason === 'approval'
                    ? `挂起等待手机/客户端审批「${activeRun.current_step_name}」...`
                    : activeRun.paused
                    ? `已暂停于「${activeRun.current_step_name}」`
                    : `正在执行「${activeRun.current_step_name}」`}
                </span>
              </div>
              <div className="flex items-center gap-1.5 shrink-0">
                {activeRun.paused ? (
                  <>
                    <button
                      onClick={async () => {
                        if (dirty) await handleSave()
                        await api.retryStepRun(activeRun.run_id)
                      }}
                      className="px-2.5 py-1 rounded-lg bg-amber-500 hover:bg-amber-400 text-obsidian-950 text-xs font-semibold flex items-center gap-1"
                      title="热加载最新保存的参数并原地重试本步！"
                    >
                      <RotateCcw className="w-3.5 h-3.5" /> 保存并重试当前步
                    </button>
                    <button onClick={() => api.stepOverRun(activeRun.run_id)} className="af-btn-secondary text-xs py-1 px-2.5 text-cyan-300">
                      <StepForward className="w-3.5 h-3.5" /> 单步
                    </button>
                    <button onClick={() => api.resumeRun(activeRun.run_id)} className="af-btn-primary text-xs py-1 px-2.5">
                      <Play className="w-3.5 h-3.5 fill-current" /> 继续
                    </button>
                    <button onClick={() => api.skipStepRun(activeRun.run_id)} className="af-btn-secondary text-xs py-1 px-2">
                      <SkipForward className="w-3.5 h-3.5" /> 跳过
                    </button>
                  </>
                ) : (
                  <button onClick={() => api.pauseRun(activeRun.run_id)} className="af-btn-secondary text-xs py-1 px-2.5">
                    <Pause className="w-3.5 h-3.5" /> 暂停
                  </button>
                )}
                <button onClick={() => setShowLiveVars(!showLiveVars)} className="af-btn-secondary text-xs py-1 px-2">
                  变量 ({Object.keys(liveVars).length})
                </button>
                <button onClick={() => api.stopRun(activeRun.run_id)} className="af-btn-danger text-xs py-1 px-2.5">
                  <Square className="w-3 h-3 fill-current" /> 停止
                </button>
              </div>
            </div>
          )}

          {showLiveVars && isCurrentWfRunning && (
            <div className="px-4 py-2 bg-obsidian-950 border-b border-slate-800 max-h-32 overflow-y-auto font-mono text-[11px] text-cyan-200">
              <pre className="whitespace-pre-wrap break-all">{JSON.stringify(liveVars, null, 2)}</pre>
            </div>
          )}

          {/* Body: Steps Mode OR Script Mode */}
          {draft.mode === 'script' ? (
            <div className="flex-1 min-h-0">
              <ScriptModeEditor code={draft.script_code} cdpUrl={draft.settings.cdp_url} onChange={(code) => patchDraft({ script_code: code })} onNotify={onNotify} />
            </div>
          ) : (
            <div className="flex-1 flex min-h-0">
              {/* Action Palette */}
              <div className="w-52 shrink-0 border-r border-slate-200/80 bg-[#f8fafd] flex flex-col">
                <div className="p-2.5 border-b border-slate-200/70">
                  <div className="relative">
                    <Search className="w-3.5 h-3.5 text-slate-500 absolute left-2.5 top-2.5" />
                    <input className="af-input pl-8 text-xs py-1.5" placeholder="搜索动作/协助/数据池" value={paletteQuery} onChange={(e) => setPaletteQuery(e.target.value)} />
                  </div>
                  {insertTarget && (
                    <div className="mt-2 px-2 py-1 rounded-lg bg-sky-500/15 border border-sky-400/30 text-[11px] text-sky-300 flex items-center justify-between">
                      <span>插入目标：子分支</span>
                      <button onClick={() => setInsertTarget(null)} className="hover:text-white"><X className="w-3 h-3" /></button>
                    </div>
                  )}
                </div>

                <div className="flex-1 overflow-y-auto p-2 space-y-3">
                  {ACTION_CATEGORIES.map((cat) => {
                    const items = ACTION_DEFS.filter(
                      (a) =>
                        a.category === cat.id &&
                        (paletteQuery || showAllActions || !a.advanced) &&
                        (!paletteQuery ||
                          a.label.toLowerCase().includes(paletteQuery.toLowerCase()) ||
                          a.type.toLowerCase().includes(paletteQuery.toLowerCase()) ||
                          a.desc.toLowerCase().includes(paletteQuery.toLowerCase()))
                    )
                    if (!items.length) return null
                    return (
                      <div key={cat.id}>
                        <div className="flex items-center gap-1.5 px-1.5 mb-1">
                          <span className={`w-1.5 h-1.5 rounded-full ${cat.dotClass}`} />
                          <span className="text-[10.5px] font-medium text-slate-400">{cat.label}</span>
                        </div>
                        <div className="space-y-0.5">
                          {items.map((a) => (
                            <button
                              key={a.type}
                              onClick={() => addStep(a.type)}
                              title={a.desc}
                              className="w-full text-left px-2.5 py-1.5 rounded-lg text-xs text-slate-300 hover:text-white hover:bg-white/[0.06] border border-transparent hover:border-white/[0.08] transition flex items-center justify-between group"
                            >
                              <span className="truncate">{a.label}</span>
                              <Plus className="w-3 h-3 text-slate-600 group-hover:text-sky-400 shrink-0" />
                            </button>
                          ))}
                        </div>
                      </div>
                    )
                  })}
                  {!paletteQuery && (
                    <button
                      type="button"
                      onClick={() => setShowAllActions(!showAllActions)}
                      className="w-full py-1.5 rounded-lg text-[11px] text-slate-500 hover:text-slate-200 hover:bg-white/[0.04] border border-dashed border-white/[0.07] transition"
                    >
                      {showAllActions
                        ? '收起低频底层动作'
                        : `展开更多底层动作 (+${ACTION_DEFS.filter((a) => a.advanced).length})`}
                    </button>
                  )}
                </div>
              </div>

              {/* Center Step Canvas */}
              <div className="flex-1 flex flex-col min-w-0 bg-[#f6f8fc]">
                {/* Enhanced Recorder & Replay-Then-Record Bar */}
                <div className="px-3.5 py-2.5 border-b border-slate-200/80 bg-white space-y-2">
                  <div className="flex items-center gap-1.5 flex-wrap">
                    <button
                      onClick={() => toggleRecording(false)}
                      className={`inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-full text-xs font-semibold transition ${
                        recording
                          ? 'bg-[#d93025] text-white af-on-color animate-pulse shadow-md'
                          : 'bg-[#fce8e6] text-[#c5221f] border border-[#f6aea9] hover:bg-[#fad2cf]'
                      }`}
                    >
                      {recording ? <Square className="w-3.5 h-3.5 fill-current" /> : <CircleDot className="w-3.5 h-3.5" />}
                      {recording ? `完成并保存 (${recCount}步 · ESC)` : '高保真录制'}
                    </button>

                    {recording && (
                      <>
                        <button
                          onClick={() => (recPaused ? api.recorderResume() : api.recorderPause())}
                          className="af-btn-secondary text-xs py-1.5 px-2.5"
                        >
                          {recPaused ? <Play className="w-3.5 h-3.5" /> : <Pause className="w-3.5 h-3.5" />}
                          {recPaused ? '继续录' : '暂停录'}
                        </button>
                        <button
                          onClick={() => toggleRecording(true)}
                          className="af-btn-secondary text-xs py-1.5 px-2.5 text-slate-400 hover:text-rose-300"
                        >
                          放弃录制
                        </button>
                      </>
                    )}

                    {!recording && draft.steps.length > 0 && (
                      <button
                        onClick={() =>
                          launchRun({
                            stop_after_step_id: selectedStepId || draft.steps[draft.steps.length - 1]?.id,
                            then_record: true,
                          })
                        }
                        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold bg-violet-500/20 hover:bg-violet-500/30 text-violet-200 border border-violet-500/40 transition"
                        title="先自动把前置步骤跑完，到达状态后响铃并无缝进入后续录制，新步骤自动衔接插在后面！"
                      >
                        <Play className="w-3 h-3 fill-current" />+<CircleDot className="w-3 h-3 text-rose-400" />
                        先跑完前面，再衔接录
                      </button>
                    )}

                    <button onClick={() => setShowRecConfig(!showRecConfig)} className={`af-btn-secondary text-xs py-1.5 px-2 ${showRecConfig ? 'border-cyan-500 text-cyan-300' : ''}`} title="高保真录制选项（停顿间隙/缩略图/窗口切换）">
                      <SlidersHorizontal className="w-3.5 h-3.5" /> 录制选项
                    </button>

                    <button onClick={handleQuickPickClick} disabled={!!quickBusy} className="af-btn-secondary text-xs py-1.5 px-2.5">
                      {quickBusy === 'pick' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Crosshair className="w-3.5 h-3.5 text-cyan-400" />} 取点
                    </button>
                    <button onClick={handleQuickCropImageClick} disabled={!!quickBusy} className="af-btn-secondary text-xs py-1.5 px-2.5">
                      {quickBusy === 'crop' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Crop className="w-3.5 h-3.5 text-amber-400" />} 找图
                    </button>
                    {draft.steps.some((s) => s.type === 'wait') && (
                      <button
                        onClick={() => {
                          patchDraft({
                            steps: draft.steps.map((s) => {
                              if (s.type !== 'wait') return s
                              const raw = Number(s.params?.ms || 1000)
                              if (raw < 800) return s
                              return {
                                ...s,
                                name: `⚡ 智能等待（原录 ${(raw / 1000).toFixed(1)}s · 就绪即走）`,
                                comment: '自动去除发呆冗余时长；若画面/窗口仍在加载则耐心等待就绪',
                                params: {
                                  ...s.params,
                                  ms: raw,
                                  smart_wait: true,
                                  min_ms: 240,
                                  idle_cap_ms: 1400,
                                  max_wait_ms: Math.max(raw, 10000),
                                },
                              }
                            }),
                          })
                          onNotify('已将所有长停顿升级为「智能自适应等待」（发呆秒过、加载慢自动耐心等）', 'success')
                        }}
                        className="af-btn-secondary text-[11px] py-1 px-2.5 text-sky-300"
                        title="把录制时产生的长停顿全部升级为智能自适应等待，去除发呆冗余且不误伤慢加载"
                      >
                        ⚡ 智能浓缩停顿
                      </button>
                    )}
                    <span className="ml-auto text-[11px] text-slate-500">点左侧圆点设断点 · Ctrl+S 保存 · 共 {draft.steps.length} 步</span>
                  </div>

                  {recording && (
                    <div className="px-3.5 py-2 rounded-xl bg-[#fce8e6] border border-[#f6aea9] flex items-center justify-between gap-2 text-xs flex-wrap">
                      <div className="flex items-center gap-2 min-w-0 flex-wrap">
                        <span className={`w-2 h-2 rounded-full shrink-0 ${recPaused ? 'bg-[#f9ab00]' : 'bg-[#d93025] animate-ping'}`} />
                        <span className="font-semibold text-[#c5221f] shrink-0">
                          {recPaused ? '录制已暂停' : `正在实时录制 · 已录 ${recCount} 步`}
                        </span>
                        {recScope.branch !== 'main' && (
                          <button
                            type="button"
                            onClick={async () => {
                              try {
                                await api.recorderScope('main')
                                setRecScope({ branch: 'main', step_id: '', label: '主流程' })
                                onNotify('已退出分支，后续操作将录回主流程', 'info')
                              } catch {}
                            }}
                            className={`px-2.5 py-0.5 rounded-full text-[11px] font-semibold border transition ${
                              recScope.branch === 'else'
                                ? 'bg-[#e6f4ea] border-[#a8dab5] text-[#137333] hover:bg-[#ceead6]'
                                : 'bg-[#fef7e0] border-[#fdd663] text-[#b06000] hover:bg-[#feefc3]'
                            }`}
                            title="点击退出当前条件分支，回到主流程继续录"
                          >
                            {recScope.branch === 'else' ? '🟢 正在录正常分支' : '🟠 正在录异常分支'} · 点此退回主流程
                          </button>
                        )}
                        {recLastStep && <span className="font-mono text-[#3c4043] truncate">最新：{recLastStep}</span>}
                      </div>
                      <span className="text-[11px] text-[#5f6368] shrink-0">按键盘 ESC 键或点「完成并保存」</span>
                    </div>
                  )}

                  {showRecConfig && (
                    <div className="p-2.5 rounded-xl bg-[#f8fafd] border border-slate-200 flex flex-wrap items-center gap-4 text-xs text-[#3c4043]">
                      <label className="flex items-center gap-1.5">
                        <input type="checkbox" checked={recOpts.record_delays} onChange={(e) => setRecOpts({ ...recOpts, record_delays: e.target.checked })} />
                        录制真实停顿间隙 (&ge;
                        <input
                          type="number"
                          className="w-16 bg-obsidian-900 border border-slate-700 rounded px-1.5 py-0.5 font-mono text-[11px]"
                          value={recOpts.min_delay_ms}
                          onChange={(e) => setRecOpts({ ...recOpts, min_delay_ms: Number(e.target.value) })}
                        />
                        ms)
                      </label>
                      <select
                        className="bg-obsidian-900 border border-slate-700 rounded px-2 py-0.5 text-xs"
                        value={recOpts.delay_mode}
                        onChange={(e) => setRecOpts({ ...recOpts, delay_mode: e.target.value as any })}
                      >
                        <option value="wait_step">插入显式「停顿等待」步骤</option>
                        <option value="inline">内嵌为下一步「步前停顿」</option>
                      </select>
                      <label className="flex items-center gap-1.5">
                        <input type="checkbox" checked={recOpts.auto_window_activate} onChange={(e) => setRecOpts({ ...recOpts, auto_window_activate: e.target.checked })} />
                        自动记录窗口切换
                      </label>
                      <label className="flex items-center gap-1.5">
                        <input type="checkbox" checked={recOpts.capture_thumbnails} onChange={(e) => setRecOpts({ ...recOpts, capture_thumbnails: e.target.checked })} />
                        抓拍点击缩略图
                      </label>
                      <label className="flex items-center gap-1.5">
                        <input type="checkbox" checked={recOpts.use_relative_coords} onChange={(e) => setRecOpts({ ...recOpts, use_relative_coords: e.target.checked })} />
                        记录相对窗口坐标
                      </label>
                    </div>
                  )}
                </div>

                {/* Step List */}
                <div className="flex-1 overflow-y-auto p-4 space-y-2">
                  {draft.steps.length === 0 ? (
                    <div className="h-full flex flex-col items-center justify-center text-slate-500 border border-dashed border-white/[0.1] rounded-2xl p-8 text-center bg-white/[0.015] backdrop-blur-sm space-y-3">
                      <Layers className="w-9 h-9 opacity-30" />
                      <div className="space-y-1">
                        <p className="text-sm font-medium text-slate-200">流程画布为空</p>
                        <p className="text-xs text-slate-500 max-w-md">
                          点击上方「高保真录制」捕获操作，或从左侧动作栏添加步骤，也可以一键导入标准案例范本快速上手。
                        </p>
                      </div>
                      {onOpenBlueprints && (
                        <button onClick={onOpenBlueprints} className="af-btn-secondary text-xs">
                          <BookOpenCheck className="w-3.5 h-3.5 text-sky-400" /> 浏览并导入标准案例
                        </button>
                      )}
                    </div>
                  ) : (
                    draft.steps.map((s, i) => renderStepCard(s, i, 0))
                  )}
                </div>

                {/* IDEA-Style Collapsible Pre-Flight Problems Panel */}
                {diagOpen && diag && (
                  <div className="border-t border-slate-200 bg-white max-h-52 flex flex-col shadow-sm">
                    <div className="px-4 py-2 border-b border-slate-100 flex items-center justify-between gap-2 text-xs bg-[#f8fafd]">
                      <div className="flex items-center gap-2.5 min-w-0">
                        <span className="font-semibold text-[#202124]">运行前静态诊断</span>
                        <span className="font-mono text-[11px] px-2 py-0.5 rounded-full bg-[#e8f0fe] text-[#1967d2]">
                          {diag.lane_label}
                        </span>
                        <span className="font-mono text-[11px] text-[#5f6368]">
                          健康分 {diag.score} · {diag.summary.errors} 错 / {diag.summary.warnings} 警 / {diag.summary.infos} 提示
                        </span>
                      </div>
                      <button onClick={() => setDiagOpen(false)} className="af-btn-ghost p-1">
                        <X className="w-3.5 h-3.5" />
                      </button>
                    </div>
                    <div className="flex-1 overflow-y-auto p-2.5 space-y-1.5">
                      {diag.issues.length === 0 ? (
                        <div className="py-4 text-center text-xs text-emerald-400 flex items-center justify-center gap-1.5">
                          <CheckCircle2 className="w-4 h-4" /> 未发现配置或语法问题，可放心运行！
                        </div>
                      ) : (
                        diag.issues.map((iss, idx) => (
                          <div
                            key={idx}
                            onClick={() => iss.step_id && setSelectedStepId(iss.step_id)}
                            className={`px-3 py-2 rounded-xl border text-xs flex items-start gap-2.5 transition ${
                              iss.step_id ? 'cursor-pointer hover:border-white/[0.2]' : ''
                            } ${
                              iss.severity === 'error'
                                ? 'bg-rose-500/10 border-rose-500/30 text-rose-200'
                                : iss.severity === 'warning'
                                ? 'bg-amber-500/10 border-amber-500/30 text-amber-200'
                                : 'bg-sky-500/10 border-sky-500/25 text-sky-200'
                            }`}
                          >
                            {iss.severity === 'error' ? (
                              <XCircle className="w-3.5 h-3.5 text-rose-400 mt-0.5 shrink-0" />
                            ) : iss.severity === 'warning' ? (
                              <AlertTriangle className="w-3.5 h-3.5 text-amber-400 mt-0.5 shrink-0" />
                            ) : (
                              <Info className="w-3.5 h-3.5 text-sky-400 mt-0.5 shrink-0" />
                            )}
                            <div className="min-w-0 flex-1">
                              <div className="font-medium">
                                {iss.step_name ? `[${iss.step_name}] ` : ''}
                                {iss.message}
                              </div>
                              {iss.suggestion && <div className="text-[11px] opacity-80 mt-0.5">{iss.suggestion}</div>}
                            </div>
                            <span className="font-mono text-[10px] opacity-60 shrink-0">{iss.code}</span>
                          </div>
                        ))
                      )}
                    </div>
                  </div>
                )}
              </div>

              {/* Right Step Inspector */}
              <div className="w-[380px] shrink-0 border-l border-slate-200/80">
                <StepInspector
                  step={selectedStep}
                  stepState={selectedStep ? stepStates[selectedStep.id] : undefined}
                  workflow={draft}
                  allWorkflows={workflows}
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
            </div>
          )}
        </div>
      )}

      {/* Workflow Settings Modal */}
      {showSettings && draft && (
        <div className="fixed inset-0 z-50 bg-black/65 backdrop-blur-md flex items-center justify-center p-4" onClick={() => setShowSettings(false)}>
          <div className="af-modal w-full max-w-2xl max-h-[88vh] flex flex-col overflow-hidden" onClick={(e) => e.stopPropagation()}>
            <div className="px-5 py-3.5 border-b border-slate-800 flex items-center justify-between">
              <h3 className="text-base font-semibold text-white">工作流变量、拟真参数与数字员工接口</h3>
              <button onClick={() => setShowSettings(false)} className="text-slate-400 hover:text-white"><X className="w-5 h-5" /></button>
            </div>
            <div className="p-5 overflow-y-auto space-y-5 text-sm">
              <div className="grid grid-cols-2 gap-3">
                <div><label className="af-label">分类</label><input className="af-input" value={draft.category} onChange={(e) => patchDraft({ category: e.target.value })} /></div>
                <div><label className="af-label">全局唤醒快捷键（如 ctrl+alt+1）</label><input className="af-input font-mono" value={draft.hotkey || ''} onChange={(e) => patchDraft({ hotkey: e.target.value })} /></div>
              </div>
              <div><label className="af-label">描述</label><input className="af-input" value={draft.description} onChange={(e) => patchDraft({ description: e.target.value })} /></div>
              <div className="p-4 rounded-xl bg-obsidian-950/70 border border-slate-800 space-y-3">
                <div className="text-xs font-semibold text-cyan-400 uppercase tracking-wider">拟真操控与运行时保护</div>
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="af-label">鼠标移动速度 ({draft.settings.mouse_speed}x)</label>
                    <input type="range" min={0} max={3} step={0.1} className="w-full accent-cyan-400" value={draft.settings.mouse_speed} onChange={(e) => patchDraft({ settings: { ...draft.settings, mouse_speed: Number(e.target.value) } })} />
                  </div>
                  <div><label className="af-label">步间默认延迟 (ms)</label><input type="number" className="af-input font-mono" value={draft.settings.default_delay_ms} onChange={(e) => patchDraft({ settings: { ...draft.settings, default_delay_ms: Number(e.target.value) } })} /></div>
                </div>
                <div className="flex flex-wrap gap-4 text-xs text-slate-300">
                  <label className="flex items-center gap-1.5"><input type="checkbox" checked={draft.settings.human_like} onChange={(e) => patchDraft({ settings: { ...draft.settings, human_like: e.target.checked } })} /> 贝塞尔拟真轨迹</label>
                  <label className="flex items-center gap-1.5"><input type="checkbox" checked={draft.settings.show_hud} onChange={(e) => patchDraft({ settings: { ...draft.settings, show_hud: e.target.checked } })} /> 显示运行监控浮窗</label>
                  <label className="flex items-center gap-1.5"><input type="checkbox" checked={draft.settings.screenshot_on_error} onChange={(e) => patchDraft({ settings: { ...draft.settings, screenshot_on_error: e.target.checked } })} /> 失败自动截屏</label>
                  <label className="flex items-center gap-1.5"><input type="checkbox" checked={draft.settings.failsafe_corner} onChange={(e) => patchDraft({ settings: { ...draft.settings, failsafe_corner: e.target.checked } })} /> 左上角急停</label>
                  <label className="flex items-center gap-1.5"><input type="checkbox" checked={draft.settings.smart_pacing !== false} onChange={(e) => patchDraft({ settings: { ...draft.settings, smart_pacing: e.target.checked } })} /> 智能浓缩冗余停顿</label>
                </div>
                <div className="grid grid-cols-2 gap-3 pt-1">
                  <div>
                    <label className="af-label">默认浏览器模式</label>
                    <select className="af-input text-xs" value={draft.settings.browser_mode} onChange={(e) => patchDraft({ settings: { ...draft.settings, browser_mode: e.target.value as any } })}>
                      <option value="cdp">CDP 接管本机浏览器</option><option value="persistent">独立持久化浏览器</option>
                    </select>
                  </div>
                  <div><label className="af-label">CDP 地址</label><input className="af-input font-mono text-xs" value={draft.settings.cdp_url} onChange={(e) => patchDraft({ settings: { ...draft.settings, cdp_url: e.target.value } })} /></div>
                </div>
                <div className="grid grid-cols-3 gap-3 pt-2 border-t border-white/[0.06]">
                  <div>
                    <label className="af-label">并发通道（防撞车）</label>
                    <select
                      className="af-input text-xs"
                      value={draft.settings.concurrency_mode || 'auto'}
                      onChange={(e) => patchDraft({ settings: { ...draft.settings, concurrency_mode: e.target.value as any } })}
                    >
                      <option value="auto">智能识别（推荐）</option>
                      <option value="exclusive_desktop">独占桌面键鼠</option>
                      <option value="parallel_background">后台安全并发</option>
                    </select>
                  </div>
                  <div>
                    <label className="af-label">排队优先级</label>
                    <select
                      className="af-input text-xs"
                      value={draft.settings.priority ?? 5}
                      onChange={(e) => patchDraft({ settings: { ...draft.settings, priority: Number(e.target.value) } })}
                    >
                      <option value={1}>P1 紧急最高优</option>
                      <option value={3}>P3 高优先级</option>
                      <option value={5}>P5 普通（默认）</option>
                      <option value={8}>P8 低优后台</option>
                    </select>
                  </div>
                  <div>
                    <label className="af-label">桌面繁忙时策略</label>
                    <select
                      className="af-input text-xs"
                      value={draft.settings.on_conflict || 'queue'}
                      onChange={(e) => patchDraft({ settings: { ...draft.settings, on_conflict: e.target.value as any } })}
                    >
                      <option value="queue">自动排队等待接力</option>
                      <option value="skip">冲突直接跳过</option>
                    </select>
                  </div>
                </div>
              </div>
              <div>
                <label className="af-label">默认流程变量 JSON</label>
                <textarea rows={4} className="af-input font-mono text-xs" value={varsJsonText} onChange={(e) => { setVarsJsonText(e.target.value); setDirty(true) }} />
              </div>
              <div className="p-4 rounded-xl bg-violet-950/25 border border-violet-500/30 space-y-2">
                <div className="flex items-center gap-1.5 text-xs font-semibold text-violet-300"><Webhook className="w-4 h-4" /> 数字员工外部唤醒 Webhook</div>
                <div className="flex items-center gap-2">
                  <input readOnly className="af-input font-mono text-xs text-violet-200" value={webhookUrl} />
                  <button onClick={() => { navigator.clipboard.writeText(webhookUrl); setCopiedWebhook(true); setTimeout(() => setCopiedWebhook(false), 1800) }} className="af-btn-secondary text-xs shrink-0">
                    {copiedWebhook ? <Check className="w-3.5 h-3.5 text-emerald-400" /> : <Copy className="w-3.5 h-3.5" />} 复制
                  </button>
                </div>
              </div>
            </div>
            <div className="px-5 py-3 border-t border-slate-800 flex justify-end gap-2">
              <button onClick={() => setShowSettings(false)} className="af-btn-secondary text-xs">关闭</button>
              <button onClick={async () => { await handleSave(); setShowSettings(false) }} className="af-btn-primary text-xs">保存配置</button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
