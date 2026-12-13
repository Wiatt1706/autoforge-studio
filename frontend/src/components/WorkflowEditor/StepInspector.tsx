import { StepCheck } from './ScreenChecks'
import { t as tr } from '../../locale'
import React, { useEffect, useRef, useState } from 'react'
import Editor from '@monaco-editor/react'
import {
  Crosshair,
  Crop,
  Globe,
  Play,
  RefreshCw,
  CheckCircle2,
  XCircle,
  Loader2,
  Sliders,
  FastForward,
  StepForward,
  CircleDot,
  Smartphone,
  Database,
  X,
  Zap,
  Clock,
  Code2,
  ChevronRight,
  ChevronDown,
  Search,
  Plus,
  RotateCcw,
  ArrowUpRight,
} from 'lucide-react'
import { ACTION_MAP, createNewStep } from '../../constants/actions'
import { api } from '../../api/client'
import type { DataPool, ParamPreset, StepExecState, TemplateAsset, WindowInfo, Workflow, WorkflowSettings, WorkflowStep } from '../../types'
import { Switch } from '../ui/switch'
import { Button } from '../ui/button'
import { SimpleSelect } from '../ui/select'
import { getStepVisualMeta } from '../ui/BrandIcons'
import { getStepAccent } from './stepRegistry'
import { findStepBreadcrumb, findStepLocation, insertStepAtLocation, poolBinding, stepLinks, updateStepInTree } from './stepTree'
import { cn } from '../../lib/utils'

/** Dot colour per binding source — adding a source only needs one entry here + one group descriptor */
const BINDING_DOTS = {
  pool: 'bg-[#4285f4]',
  feedback: 'bg-[#a142f4]',
  vars: 'bg-[#34a853]',
  secrets: 'bg-[#f9ab00]',
} as const

/** Filterable fields per loop_list source mode — mirrors backend `list_filter.FIELDS_BY_MODE` */
const LIST_FILTER_FIELDS: Record<string, { value: string; label: string }[]> = {
  web_cards: [
    { value: 'text', label: '卡片文本' },
    { value: 'href', label: '链接 href' },
    { value: 'id', label: '元素标识 (id/data-id)' },
    { value: 'index', label: '序号 (从 1 开始)' },
    { value: 'attr:data-status', label: '自定义属性 attr:data-status' },
  ],
  uia_items: [
    { value: 'text', label: '控件文本' },
    { value: 'name', label: '控件名称 Name' },
    { value: 'automation_id', label: 'AutomationId' },
    { value: 'control_type', label: '控件类型' },
    { value: 'class_name', label: '类名 ClassName' },
    { value: 'index', label: '序号 (从 1 开始)' },
  ],
  ocr_items: [
    { value: 'text', label: '命中文字' },
    { value: 'card_text', label: '卡片摘要文字' },
    { value: 'index', label: '序号 (从 1 开始)' },
  ],
  image_items: [
    { value: 'card_text', label: '卡片摘要文字' },
    { value: 'index', label: '序号 (从 1 开始)' },
  ],
  grid_step: [
    { value: 'card_text', label: '卡片摘要文字' },
    { value: 'index', label: '序号 (从 1 开始)' },
  ],
}

const LIST_FILTER_OPS = [
  { value: 'contains', label: '包含' },
  { value: 'not_contains', label: '不包含' },
  { value: 'equals', label: '等于' },
  { value: 'not_equals', label: '不等于' },
  { value: 'starts_with', label: '开头是' },
  { value: 'ends_with', label: '结尾是' },
  { value: 'contains_any', label: '包含任一词 (逗号分隔)' },
  { value: 'not_contains_any', label: '均不包含 (逗号分隔)' },
  { value: 'regex', label: '匹配正则' },
  { value: 'not_empty', label: '非空' },
  { value: 'is_empty', label: '为空' },
  { value: 'gt', label: '数值 >' },
  { value: 'gte', label: '数值 ≥' },
  { value: 'lt', label: '数值 <' },
  { value: 'lte', label: '数值 ≤' },
]
const LIST_FILTER_NO_VALUE_OPS = ['not_empty', 'is_empty']

/** 子流程输入契约的类型标签 —— 与后端 workflow_contract.INPUT_TYPES 对应 */
const SUB_INPUT_TYPE_LABELS: Record<string, string> = {
  string: '文本',
  number: '数字',
  boolean: '布尔',
  json: 'JSON',
  any: '任意',
}

function parseSubArgs(raw: any): Record<string, any> {
  if (!raw) return {}
  if (typeof raw === 'object') return { ...(raw as Record<string, any>) }
  try {
    const obj = JSON.parse(String(raw))
    return obj && typeof obj === 'object' && !Array.isArray(obj) ? obj : {}
  } catch {
    return {}
  }
}

function omitKeys(obj: Record<string, any>, keys: string[]): Record<string, any> {
  const next = { ...obj }
  for (const k of keys) delete next[k]
  return next
}

interface Props {
  step: WorkflowStep | null
  stepState?: StepExecState
  workflow: Workflow
  allWorkflows: Workflow[]
  onClose?: () => void
  onLink: (steps: WorkflowStep[], focus: string) => void
  onChange: (updated: WorkflowStep) => void
  onSelectStep?: (stepId: string) => void
  onOpenCode?: (stepId: string) => void
  onOpenSubWorkflow?: (workflowId: string) => void
  onCreateSubWorkflow?: (stepId: string, suggestedName?: string) => void | Promise<void>
  onRunFromHere: (stepId: string) => void
  onRunToHere: (stepId: string) => void
  onReplayThenRecordAfter: (stepId: string) => void
  onInsertBefore?: (stepId: string, stepType: string, customParams?: Record<string, any>) => void
  onNotify: (msg: string, level?: 'info' | 'success' | 'warn' | 'error') => void
}

export const StepInspector: React.FC<Props> = ({
  step,
  stepState,
  workflow,
  allWorkflows,
  onClose,
  onChange,
  onLink,
  onSelectStep,
  onOpenCode,
  onOpenSubWorkflow,
  onCreateSubWorkflow,
  onRunFromHere,
  onRunToHere,
  onReplayThenRecordAfter,
  onInsertBefore,
  onNotify,
}) => {
  const [windows, setWindows] = useState<WindowInfo[]>([])
  const [templates, setTemplates] = useState<TemplateAsset[]>([])
  const [pools, setPools] = useState<DataPool[]>([])
  const [ctxData, setCtxData] = useState<{ pools: any[]; variables: any[] }>({ pools: [], variables: [] })
  const [busyTool, setBusyTool] = useState<string>('')
  // loop_list: target tabs / pick result / preview result
  const [listTabs, setListTabs] = useState<Array<{ index: number; title: string; url: string; active: boolean }>>([])
  const [listTabsDetail, setListTabsDetail] = useState('')
  const [listPick, setListPick] = useState<any>(null)
  const [listPreview, setListPreview] = useState<any>(null)
  const [testResult, setTestResult] = useState<{ ok: boolean; duration_ms: number; result?: any; error?: string } | null>(null)
  const [showAdvanced, setShowAdvanced] = useState(false)
  const [showWaitTune, setShowWaitTune] = useState(false)
  // Binding picker: a compact popover (one trigger row) instead of an always-expanded panel
  const [bindingQuery, setBindingQuery] = useState('')
  const [bindingOpen, setBindingOpen] = useState(false)
  const [bindingTab, setBindingTab] = useState<'pool' | 'feedback' | 'vars' | 'secrets'>('pool')
  const [bindingAnchor, setBindingAnchor] = useState<{ top: number; left: number; width: number } | null>(null)
  const bindingPopRef = useRef<HTMLDivElement | null>(null)
  const bindingTriggerRef = useRef<HTMLButtonElement | null>(null)
  const bindingSearchRef = useRef<HTMLInputElement | null>(null)

  // Data-pool dialog: create a pool or edit an existing one's content, right from the inspector
  const [poolDialogOpen, setPoolDialogOpen] = useState(false)
  const [poolDialogId, setPoolDialogId] = useState('')
  const [poolDraftText, setPoolDraftText] = useState('')
  const [poolBusy, setPoolBusy] = useState('')
  const [poolCreating, setPoolCreating] = useState(false)
  const [poolNewName, setPoolNewName] = useState('')
  const [poolNewMode, setPoolNewMode] = useState<'consume_once' | 'cycle' | 'random'>('consume_once')
  // Textareas register here so binding chips can insert at the caret instead of replacing everything
  const fieldRefs = useRef<Record<string, HTMLTextAreaElement | null>>({})
  // call_workflow: 传参预设 / 原始 JSON 开关
  const [subPresets, setSubPresets] = useState<ParamPreset[]>([])
  const [subPresetName, setSubPresetName] = useState('')
  const [subArgsRaw, setSubArgsRaw] = useState(false)

  const subWorkflowId = step?.type === 'call_workflow' ? String((step.params as any)?.workflow_id || '') : ''
  useEffect(() => {
    if (!subWorkflowId) {
      setSubPresets([])
      return
    }
    let cancelled = false
    api
      .listParamPresets(subWorkflowId)
      .then((list) => {
        if (!cancelled) setSubPresets(list)
      })
      .catch(() => {
        if (!cancelled) setSubPresets([])
      })
    return () => {
      cancelled = true
    }
  }, [subWorkflowId])

  useEffect(() => {
    setShowAdvanced(false)
    setShowWaitTune(false)
    setTestResult(null)
    // 切换步骤时必须清掉上一步的拾取/预览结果，否则不同循环步骤会显示「共用」的识别项
    setListPick(null)
    setListPreview(null)
    setListTabs([])
    setListTabsDetail('')
  }, [step?.id])

  const loadAuxData = async () => {
    try {
      const [wins, tpls, pls, cdata] = await Promise.all([
        api.listWindows(),
        api.listTemplates(),
        api.listPools(),
        fetch('/api/tools/recorder/context-data').then((r) => (r.ok ? r.json() : { pools: [], variables: [] })).catch(() => ({ pools: [], variables: [] })),
      ])
      setWindows(wins)
      setTemplates(tpls)
      setPools(pls)
      setCtxData(cdata)
    } catch {
      // ignore
    }
  }

  useEffect(() => {
    loadAuxData()
  }, [])

  // Dismiss the binding picker on outside click / Esc, and focus its search when opened
  useEffect(() => {
    if (!bindingOpen) return
    const onDown = (e: MouseEvent) => {
      const t = e.target as Node
      if (bindingPopRef.current?.contains(t) || bindingTriggerRef.current?.contains(t)) return
      setBindingOpen(false)
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setBindingOpen(false)
    }
    window.addEventListener('mousedown', onDown)
    window.addEventListener('keydown', onKey)
    const focusTimer = window.setTimeout(() => bindingSearchRef.current?.focus(), 30)
    return () => {
      window.removeEventListener('mousedown', onDown)
      window.removeEventListener('keydown', onKey)
      window.clearTimeout(focusTimer)
    }
  }, [bindingOpen])

  if (!step) {
    return (
      <div className="h-full flex flex-col items-center justify-center p-7 text-center bg-[#fafbfd]">
        <div className="w-12 h-12 rounded-2xl bg-white border border-[#e4e6ed] shadow-xs flex items-center justify-center mb-3.5 text-[#94a3b8]">
          <Sliders className="w-5 h-5" />
        </div>
        <p className="text-[13.5px] font-semibold text-[#18181b]">选择左侧步骤以编辑属性</p>
        <p className="text-[11.5px] mt-1.5 text-[#64748b] leading-relaxed max-w-[240px]">
          支持屏幕拾取、单步试跑、断点调试、从此处运行与代码视图双向联动
        </p>
      </div>
    )
  }

  const def = ACTION_MAP[step.type]
  const p = step.params || {}

  const updateParam = (key: string, value: any) => {
    onChange({ ...step, params: { ...p, [key]: value } })
  }

  const updateParams = (patch: Record<string, any>) => {
    onChange({ ...step, params: { ...p, ...patch } })
  }

  // ---- call_workflow：子流程契约 / 传参 / 预设 ----
  const subWorkflow = step.type === 'call_workflow' ? allWorkflows.find((w) => w.id === p.workflow_id) : undefined
  const subInputs = subWorkflow?.inputs || []
  const subOutputs = subWorkflow?.outputs || []
  const subArgs = parseSubArgs(p.variables)
  const declaredInputKeys = new Set(subInputs.map((i) => i.key))
  const extraArgKeys = Object.keys(subArgs).filter((k) => !declaredInputKeys.has(k))

  const setSubArg = (key: string, value: any) => {
    const next = { ...subArgs }
    if (value === '' || value === null || value === undefined) delete next[key]
    else next[key] = value
    updateParam('variables', JSON.stringify(next, null, 2))
  }

  const applySubPreset = (presetId: string) => {
    const preset = subPresets.find((x) => x.id === presetId)
    if (!preset) return
    updateParam('variables', JSON.stringify({ ...subArgs, ...(preset.values || {}) }, null, 2))
    onNotify(`已应用预设「${preset.name}」，可继续局部修改`, 'info')
  }

  const saveSubPreset = async () => {
    const name = subPresetName.trim()
    if (!name) {
      onNotify('请先填写预设名称', 'warn')
      return
    }
    try {
      await api.createParamPreset({ name, target_workflow_id: subWorkflowId, values: subArgs })
      setSubPresetName('')
      setSubPresets(await api.listParamPresets(subWorkflowId))
      onNotify(`已保存预设「${name}」`, 'success')
    } catch (e: any) {
      onNotify(`保存预设失败: ${e.message}`, 'error')
    }
  }

  const removeSubPreset = async (presetId: string) => {
    try {
      await api.deleteParamPreset(presetId)
      setSubPresets(await api.listParamPresets(subWorkflowId))
    } catch (e: any) {
      onNotify(`删除预设失败: ${e.message}`, 'error')
    }
  }

  const handlePickPoint = async (mode: 'coord' | 'drag_start' | 'drag_end' | 'uia' | 'approval_target' | 'grid_p1' | 'grid_p2') => {
    setBusyTool(mode)
    onNotify(
      mode === 'grid_p1'
        ? '请左键点击【第 1 张卡片】位置（右键或 ESC 取消）'
        : mode === 'grid_p2'
        ? '请左键点击【第 2 张同类卡片】位置，自动计算卡片间距'
        : '屏幕取点器已开启：左键点击目标位置，右键或 ESC 取消',
      'info'
    )
    try {
      const res = await api.pickPoint()
      if (res.cancelled) {
        onNotify('已取消取点', 'info')
        return
      }
      if (mode === 'drag_start') {
        updateParams({ x1: res.x, y1: res.y })
      } else if (mode === 'drag_end') {
        updateParams({ x2: res.x, y2: res.y })
      } else if (mode === 'grid_p1') {
        updateParams({ start_x: res.x ?? 0, start_y: res.y ?? 0 })
      } else if (mode === 'grid_p2') {
        const sx = Number(p.start_x ?? 0)
        const sy = Number(p.start_y ?? 0)
        const dx = (res.x ?? 0) - sx
        const dy = (res.y ?? 0) - sy
        updateParams({ step_x: dx, step_y: dy })
        onNotify(`已自动算出卡片步进 Δ=(${dx}, ${dy})px`, 'success')
        return
      } else if (mode === 'approval_target') {
        updateParams({ target_x: res.x, target_y: res.y, auto_type_desktop: true })
      } else if (mode === 'uia') {
        const uia = res.uia || {}
        updateParams({
          window_title: res.window?.title || uia.window_title || p.window_title || '',
          control_name: uia.name || '',
          automation_id: uia.automation_id || '',
          control_type: uia.control_type || '',
        })
      } else {
        updateParams({
          x: res.x,
          y: res.y,
          window_title: res.window?.title || p.window_title || '',
          rel_x: res.rel_x ?? 0,
          rel_y: res.rel_y ?? 0,
          ...(step.type === 'text_input' ? { click_first: true } : {}),
        })
      }
      onNotify(`已拾取坐标 (${res.x}, ${res.y})${res.window?.title ? ` · 窗口「${res.window.title.slice(0, 18)}」` : ''}`, 'success')
    } catch (e: any) {
      onNotify(`取点失败: ${e.message}`, 'error')
    } finally {
      setBusyTool('')
    }
  }

  const handleCropTemplate = async (saveAsTemplate = true, regionKey = 'region') => {
    setBusyTool('crop')
    onNotify('区域框选已开启：拖拽框选目标区域，ESC 取消', 'info')
    try {
      const res = await api.cropRegion(saveAsTemplate, saveAsTemplate ? step.name || '' : '')
      if (res.cancelled) {
        onNotify('已取消框选', 'info')
        return
      }
      if (saveAsTemplate && res.filename) {
        updateParam('template', res.filename)
        await loadAuxData()
        onNotify(`模板已保存：${res.filename} (${res.width}×${res.height})`, 'success')
      } else if (!saveAsTemplate && res.region) {
        if (step.type === 'human_approval') {
          updateParams({ capture_mode: 'region', region: res.region })
        } else {
          updateParam(regionKey, res.region)
        }
        onNotify(`已设定框选区域 (${res.region.left},${res.region.top}) ${res.width}×${res.height}`, 'success')
      }
    } catch (e: any) {
      onNotify(`框选失败: ${e.message}`, 'error')
    } finally {
      setBusyTool('')
    }
  }

  const handlePickWebElement = async (targetField = 'selector') => {
    setBusyTool('webpick')
    onNotify('请在已连接的 Chrome/Edge 页面中点击目标网页元素（ESC 取消）', 'info')
    try {
      const res = await api.pickWebElement(workflow.settings.cdp_url || 'http://127.0.0.1:9222')
      if (res.cancelled) {
        onNotify('已取消网页拾取', 'info')
        return
      }
      // 选择器 + 候选指纹一起落盘：主选择器将来失效时，运行期可自动自愈
      updateParams({
        [targetField]: res.selector,
        selector_candidates: res.candidates || [],
      })
      if (res.verified) {
        onNotify(
          res.unique
            ? `已拾取并校验：唯一命中「${res.selector}」，可点击`
            : `已拾取并校验：命中 ${res.match_count} 个，已精确锁定被拾取的那个`,
          'success'
        )
      } else {
        onNotify(`已拾取选择器：${res.selector}（未能自动校验，建议点「验证」确认）`, 'warn')
      }
    } catch (e: any) {
      onNotify(`网页拾取失败: ${e.message}`, 'error')
    } finally {
      setBusyTool('')
    }
  }

  const handleVerifyWebSelector = async (field = 'selector') => {
    const sel = String(p[field] ?? '').trim()
    if (!sel) {
      onNotify('请先拾取或填写元素选择器', 'warn')
      return
    }
    setBusyTool('webverify')
    try {
      const res = await api.verifyWebSelector({
        cdp_url: p.cdp_url || workflow.settings.cdp_url || 'http://127.0.0.1:9222',
        tab_index: p.tab_index ?? null,
        selector: sel,
        parent_selector: p.parent_selector || '',
        parent_index: p.parent_index ?? null,
      })
      if (res.ok) {
        onNotify(`校验通过：命中 ${res.matched} 个，元素可见且可点击（页面已绿色高亮）`, 'success')
      } else if (res.reason === 'occluded') {
        onNotify(`命中了，但点击会落到浮层「${res.occluder}」上，建议调整选择器或用滚动/等待后重试`, 'warn')
      } else if (res.reason === 'not_found') {
        onNotify('页面上没有匹配元素：选择器可能已失效，请重新拾取', 'error')
      } else if (res.reason === 'invalid_selector') {
        onNotify('选择器语法无法解析，请检查 CSS/XPath 写法', 'error')
      } else {
        onNotify(`校验未通过：${res.reason || '元素当前不可见'}`, 'warn')
      }
    } catch (e: any) {
      onNotify(`校验失败: ${e.message}`, 'error')
    } finally {
      setBusyTool('')
    }
  }

  const listCdpUrl = () => p.cdp_url || workflow.settings.cdp_url || 'http://127.0.0.1:9222'

  const handleRefreshTabs = async () => {
    setBusyTool('tabs')
    try {
      const res = await api.listBrowserTabs(listCdpUrl())
      setListTabs(res.tabs || [])
      setListTabsDetail(res.ok ? '' : res.detail || '无法连接浏览器调试端口')
      if (!res.ok) onNotify(res.detail || '无法连接浏览器调试端口', 'warn')
    } catch (e: any) {
      if (e?.status === 404) {
        setListTabsDetail('后端尚未加载「标签页列表」接口（404），请重启后端服务后重试')
        onNotify('后端尚未加载新接口，请重启后端服务后重试', 'error')
      } else {
        setListTabsDetail(e.message)
        onNotify(`读取标签页失败：${e.message}`, 'error')
      }
    } finally {
      setBusyTool('')
    }
  }

  const handlePickListWeb = async () => {
    setBusyTool('picklistweb')
    onNotify(
      '已切换到目标窗口：把鼠标移到要循环的元素上，绿色高亮 = 将被循环并点击的全部元素；↑/↓ 调整层级，左键确认，Esc 取消',
      'info'
    )
    try {
      const res = await api.pickListWeb({
        cdp_url: listCdpUrl(),
        tab_index: p.tab_index ?? null,
        tab_match: p.tab_match || '',
        mode: 'items',
      })
      if (res.cancelled) {
        onNotify('已取消列表拾取', 'info')
        return
      }
      setListPick({
        mode: 'web_cards',
        count: res.count || 0,
        samples: res.sample_texts || [],
        selector: res.selector || '',
        empty: res.empty_count || 0,
        innerSelector: res.inner_selector || '',
        innerCount: res.inner_count || 0,
      })
      setListPreview(null)
      updateParams({
        source_mode: 'web_cards',
        selector: res.selector || '',
        click_inner: res.inner_selector || '',
        tab_index: res.tab?.index ?? p.tab_index ?? null,
      })
      if ((res.empty_count || 0) > 0) {
        onNotify(
          `已识别 ${res.count || 0} 项，但其中 ${res.empty_count} 项没有任何文字（可能是纯图标元素）；如需按文字过滤请按 ↑/↓ 换一层`,
          'warn'
        )
      } else {
        onNotify(`已识别 ${res.count || 0} 个列表项：${res.selector || ''}`, 'success')
      }
    } catch (e: any) {
      if (e?.status === 404) {
        onNotify('后端尚未加载「网页列表拾取」接口（404），请重启后端服务后重试', 'error')
      } else {
        onNotify(`网页列表拾取失败：${e.message}`, 'error')
      }
    } finally {
      setBusyTool('')
    }
  }

  /** 在已保存的循环项内部再选一个「点击目标」：鼠标指哪就点哪，不用用户手写选择器 */
  const handlePickInnerTarget = async () => {
    const selector = String(p.selector || '').trim()
    if (!selector) {
      onNotify('请先完成「选择元素」，再选择项内点击目标', 'warn')
      return
    }
    setBusyTool('pickinner')
    onNotify('已切换到目标窗口：把鼠标移到任意一个循环项里要点击的元素上，绿色 = 每一项里将被点击的元素；左键确认，Esc 取消', 'info')
    try {
      const res = await api.pickListWeb({
        cdp_url: listCdpUrl(),
        tab_index: p.tab_index ?? null,
        tab_match: p.tab_match || '',
        mode: 'inner',
        selector,
      })
      if (res.cancelled) {
        onNotify('已取消点击目标选择', 'info')
        return
      }
      const inner = res.inner_selector || ''
      const hit = res.inner_count || 0
      const total = res.count || 0
      setListPick((prev: any) => ({
        ...(prev || { mode: 'web_cards', count: total, samples: [], selector, empty: 0 }),
        innerSelector: inner,
        innerCount: hit,
      }))
      updateParam('click_inner', inner)
      if (hit < total) {
        onNotify(`点击目标只在 ${hit}/${total} 项里存在，其余 ${total - hit} 项会退回点击整项`, 'warn')
      } else {
        onNotify(inner ? `已设置项内点击目标（${hit}/${total} 项命中）` : '已设置为点击循环项本身', 'success')
      }
    } catch (e: any) {
      onNotify(`选择点击目标失败：${e.message}`, 'error')
    } finally {
      setBusyTool('')
    }
  }

  const handlePickListDesktop = async () => {
    setBusyTool('picklistdesk')
    onNotify(
      '已置顶目标窗口：把鼠标移到任意一行上，绿色高亮 = 将被循环的全部元素；↑/↓ 调整层级，左键确认，右键 / Esc 取消',
      'info'
    )
    try {
      const res = await api.pickListDesktop({
        window_title: p.window_title || '',
        hwnd: Number(p.window_hwnd || 0),
        auto_hide_studio: true,
      })
      if (res.cancelled) {
        onNotify(res.error || '已取消列表拾取', res.error ? 'error' : 'info')
        return
      }
      const item = res.item_rect || {}
      setListPick({
        mode: 'uia_items',
        count: res.count || 0,
        samples: (res.samples || []).map((s) => s.text || s.name || ''),
        selector: `${res.control_type || ''}${res.class_name ? ` · ${res.class_name}` : ''}`,
      })
      setListPreview(null)
      updateParams({
        source_mode: 'uia_items',
        uia_control_type: res.control_type || 'ListItemControl',
        uia_class_name: res.class_name || '',
        uia_automation_id: res.automation_id || '',
        uia_container: res.container || null,
        uia_size: item.width && item.height ? { width: Number(item.width), height: Number(item.height) } : null,
        window_hwnd: res.window?.hwnd || Number(p.window_hwnd || 0),
        window_title: res.window?.title || p.window_title || '',
      })
      onNotify(`已识别 ${res.count || 0} 个同类列表项（${res.control_type || '控件'}）`, 'success')
    } catch (e: any) {
      if (e?.status === 404) {
        onNotify('后端尚未加载「桌面列表拾取」接口（404），请重启后端服务后重试', 'error')
      } else {
        onNotify(`桌面列表拾取失败：${e.message}`, 'error')
      }
    } finally {
      setBusyTool('')
    }
  }

  const handlePreviewList = async (highlight = false) => {
    setBusyTool(highlight ? 'listhl' : 'listprev')
    try {
      const res = await api.previewListItems({
        source_mode: p.source_mode || 'web_cards',
        selector: p.selector || '',
        cdp_url: listCdpUrl(),
        tab_index: p.tab_index ?? null,
        tab_match: p.tab_match || '',
        query: p.query || '',
        exact: !!p.exact,
        template: p.template || '',
        confidence: p.confidence ?? 0.82,
        region: p.region || null,
        window_title: p.window_title || '',
        window_hwnd: Number(p.window_hwnd || 0),
        uia_control_type: p.uia_control_type || 'ListItemControl,DataItemControl,TreeItemControl',
        uia_control_name: p.uia_control_name || '',
        uia_class_name: p.uia_class_name || '',
        uia_automation_id: p.uia_automation_id || '',
        uia_container: p.uia_container || null,
        uia_size: p.uia_size || null,
        start_x: p.start_x ?? 0,
        start_y: p.start_y ?? 0,
        step_x: p.step_x ?? 0,
        step_y: p.step_y ?? 90,
        count: p.count ?? 6,
        filter: p.filter || null,
        highlight,
        highlight_ms: 6000,
      })
      setListPreview(res)
      if (res.ok) {
        const pass = res.pass_count ?? res.count
        const filtered = res.filtered_count ?? 0
        onNotify(
          `扫描到 ${res.count} 项：进入循环 ${pass} 项${filtered ? `，条件过滤掉 ${filtered} 项` : ''}${
            highlight ? '（已在目标窗口高亮）' : ''
          }`,
          pass > 0 ? 'success' : 'warn'
        )
      } else {
        onNotify(res.detail || '未命中任何列表项', 'warn')
      }
    } catch (e: any) {
      onNotify(`预览失败: ${e.message}`, 'error')
    } finally {
      setBusyTool('')
    }
  }

  // ── loop_list filter builder ─────────────────────────────────────────────────────────
  const listFilter = (p.filter && typeof p.filter === 'object' ? p.filter : {}) as {
    enabled?: boolean
    logic?: string
    conditions?: Array<{ field?: string; op?: string; value?: string }>
  }
  const listFilterConditions = Array.isArray(listFilter.conditions) ? listFilter.conditions : []
  const listFieldOptions = LIST_FILTER_FIELDS[p.source_mode || 'web_cards'] || LIST_FILTER_FIELDS.web_cards
  const setListFilter = (patch: { enabled?: boolean; logic?: string; conditions?: Array<any> }) =>
    updateParam('filter', {
      enabled: !!listFilter.enabled,
      logic: listFilter.logic === 'any' ? 'any' : 'all',
      conditions: listFilterConditions,
      ...patch,
    })
  const updateListCondition = (idx: number, patch: { field?: string; op?: string; value?: string }) =>
    setListFilter({ conditions: listFilterConditions.map((c, i) => (i === idx ? { ...c, ...patch } : c)) })
  const addListCondition = () =>
    setListFilter({
      enabled: true,
      conditions: [...listFilterConditions, { field: listFieldOptions[0]?.value || 'text', op: 'contains', value: '' }],
    })
  const removeListCondition = (idx: number) => {
    const next = listFilterConditions.filter((_, i) => i !== idx)
    setListFilter({ conditions: next, enabled: next.length > 0 ? !!listFilter.enabled : false })
  }

  const handleTestStep = async () => {
    setBusyTool('test')
    setTestResult(null)
    try {
      const res = await api.testSingleStep(step, workflow.variables || {}, workflow.settings as WorkflowSettings)
      setTestResult(res)
      if (res.ok) onNotify(`单步调试成功 (${res.duration_ms}ms)`, 'success')
      else onNotify(`单步调试失败: ${res.error}`, 'error')
    } catch (e: any) {
      setTestResult({ ok: false, duration_ms: 0, error: e.message })
    } finally {
      setBusyTool('')
    }
  }

  /** Insert a token at the caret of the bound field; fall back to appending when unfocused */
  const insertToken = (field: string, expr: string, source?: string) => {
    const el = fieldRefs.current[field]
    const cur = String(p[field] ?? '')
    let start = el ? el.selectionStart : cur.length
    let end = el ? el.selectionEnd : cur.length
    if (start == null || start < 0 || start > cur.length) start = cur.length
    if (end == null || end < start) end = start
    const value = cur.slice(0, start) + expr + cur.slice(end)
    if (source) {
      const loc = findStepLocation(workflow.steps, step.id)
      if (!loc) return
      const read = createNewStep('pool_pop')
      read.params = {...read.params, pool_name: source, save_to: expr.slice(2, -2).split('.')[0]}
      const updated = updateStepInTree(workflow.steps, step.id, s => ({...s, params:{...s.params, [field]: value}}))
      onLink(insertStepAtLocation(updated, loc.parentId, loc.branch, read, loc.index), step.id)
    } else {
      updateParam(field, value)
    }
    requestAnimationFrame(() => {
      if (!el) return
      el.focus()
      const pos = start + expr.length
      el.setSelectionRange(pos, pos)
    })
  }

  const collectExtracted = (list: WorkflowStep[]): string[] => {
    const out: string[] = []
    for (const s of list) {
      if (s.type === 'random_choice' && s.params?.save_to) {
        out.push(s.params.save_to + '.name', s.params.save_to + '.index')
      } else if (['file_search', 'ocr_read', 'web_extract', 'clipboard_get', 'uia_get_text', 'web_eval_js'].includes(s.type) && s.params?.save_to) {
        out.push(String(s.params.save_to))
      } else if (s.type === 'set_var' && s.params?.key) {
        out.push(String(s.params.key))
      } else if ((s.type === 'loop_list' || s.type === 'loop') && s.params?.item_var) {
        out.push(String(s.params.item_var))
      }
      if (s.children?.length) out.push(...collectExtracted(s.children))
      if (s.else_children?.length) out.push(...collectExtracted(s.else_children))
    }
    return Array.from(new Set(out))
  }

  /** Append rows to the selected pool */
  const handlePoolAppend = async () => {
    if (!poolDialogId || !poolDraftText.trim()) return
    setPoolBusy('push')
    try {
      const res = await api.pushPoolItems(poolDialogId, { bulk_text: poolDraftText, parse_json_lines: true })
      onNotify(`已追加 ${res.added} 条到「${res.pool?.name || '数据池'}」`, 'success')
      setPoolDraftText('')
      await loadAuxData()
    } catch (e: any) {
      onNotify(`追加失败: ${e.message}`, 'error')
    } finally {
      setPoolBusy('')
    }
  }

  const handlePoolReset = async () => {
    if (!poolDialogId) return
    setPoolBusy('reset')
    try {
      const pl = await api.resetPool(poolDialogId)
      onNotify(`已重置「${pl.name}」，全部条目恢复可用`, 'info')
      await loadAuxData()
    } catch (e: any) {
      onNotify(`重置失败: ${e.message}`, 'error')
    } finally {
      setPoolBusy('')
    }
  }

  /** Create a real data pool (same as the Data Pool page) and optionally seed it immediately */
  const handleCreatePool = async () => {
    const name = poolNewName.trim()
    if (!name) {
      onNotify('请先填写数据池名称', 'warn')
      return
    }
    setPoolBusy('create')
    try {
      const created = await api.createPool({
        name,
        description: '在步骤属性中创建',
        mode: poolNewMode,
        initial_items: [],
      })
      onNotify(`已创建数据池「${created.name}」`, 'success')
      setPoolDialogId(created.id)
      setPoolCreating(false)
      setPoolNewName('')
      await loadAuxData()
      if (poolDraftText.trim()) {
        const res = await api.pushPoolItems(created.id, { bulk_text: poolDraftText, parse_json_lines: true })
        setPoolDraftText('')
        onNotify(`已写入 ${res.added} 条数据`, 'success')
        await loadAuxData()
      }
    } catch (e: any) {
      onNotify(`创建失败: ${e.message}`, 'error')
    } finally {
      setPoolBusy('')
    }
  }

  const renderDynamicDataBar = (field = 'text') => {
    const extractedVars = collectExtracted(workflow.steps)
    const approvalVars = workflow.steps
      .filter((s) => s.type === 'human_approval')
      .map((s) => s.params?.save_to || 'client_feedback')

    const poolChips: { label: string; expr: string; source?: string }[] = []
    for (const pl of ctxData.pools || []) {
      const binding = poolBinding(workflow.steps, step.id, pl)
      const poolVarName = binding || 'pool_' + pl.id.replace(/^pool_/, '').replace(/[^a-zA-Z0-9_]/g, '_').slice(-12)
      const source = binding ? undefined : pl.name
      if (pl.fields?.length) {
        for (const f of pl.fields) {
          poolChips.push({ source, label: `${pl.name}.${f}`, expr: `{{${poolVarName}.${f}}}` })
        }
      } else {
        poolChips.push({ source, label: pl.name, expr: `{{${poolVarName}}}` })
      }
    }
    const feedbackChips = (approvalVars.length ? approvalVars : ['client_feedback']).map((v) => ({
      label: `📱 {{${v}}}`,
      expr: `{{${v}}}`,
    }))
    // 嵌套循环：外层当前项在运行时通过 {{loops.N.变量}} / {{outer.变量}} 读取（各层互不覆盖）
    const ancestorLoopVars = (() => {
      const trail: WorkflowStep[] = []
      const locate = (list: WorkflowStep[], path: WorkflowStep[]): boolean => {
        for (const s of list) {
          if (s.id === step.id) {
            trail.push(...path)
            return true
          }
          if (s.children?.length && locate(s.children, [...path, s])) return true
          if (s.else_children?.length && locate(s.else_children, [...path, s])) return true
        }
        return false
      }
      locate(workflow.steps, [])
      return trail
        .filter((s) => s.type === 'loop_list' || s.type === 'loop')
        .map((s) => String(s.params?.item_var || (s.type === 'loop_list' ? 'card_text' : 'item')))
    })()
    const outerLoopChips = [
      ...ancestorLoopVars.map((v, i) => ({ label: `外层#${i} · ${v}`, expr: `{{loops.${i}.${v}}}` })),
      ...(ancestorLoopVars.length > 0
        ? [{ label: `上一层 · ${ancestorLoopVars[ancestorLoopVars.length - 1]}`, expr: `{{outer.${ancestorLoopVars[ancestorLoopVars.length - 1]}}}` }]
        : []),
    ]
    const varChips = [
      ...outerLoopChips,
      ...(workflow.inputs || []).map((i) => ({ label: `入参 · ${i.key}`, expr: `{{in.${i.key}}}` })),
      ...extractedVars.map((k) => ({ label: `提取 · ${k}`, expr: `{{${k}}}` })),
      ...Object.keys(workflow.variables || {}).map((k) => ({ label: k, expr: `{{${k}}}` })),
      ...(ctxData.variables || [])
        .filter((v: any) => !v.is_secret)
        .map((v: any) => ({ label: v.key, expr: `{{${v.key}}}` })),
    ]
    const secretChips = (ctxData.variables || [])
      .filter((v: any) => v.is_secret)
      .map((v: any) => ({ label: `🔑 ${v.key}`, expr: `{{secret.${v.key}}}` }))

    // One descriptor per source: adding a new binding source is a single entry here.
    const groups: Array<{
      key: 'pool' | 'feedback' | 'vars' | 'secrets'
      label: string
      empty: string
      items: Array<{ label: string; expr: string; source?: string }>
    }> = [
      { key: 'pool', label: '数据池', empty: '尚未创建数据池', items: poolChips },
      { key: 'feedback', label: '手机反馈', empty: '流程中暂无人工协助步骤', items: feedbackChips },
      { key: 'vars', label: '流程变量 / 提取结果', empty: '暂无变量', items: varChips },
      { key: 'secrets', label: '凭据', empty: '尚未配置凭据', items: secretChips },
    ]

    const q = bindingQuery.trim().toLowerCase()
    const activeGroup = groups.find((g) => g.key === bindingTab) || groups[0]
    const activeItems = q
      ? activeGroup.items.filter((c) => c.label.toLowerCase().includes(q) || c.expr.toLowerCase().includes(q))
      : activeGroup.items
    const openPicker = (e: React.MouseEvent) => {
      if (bindingOpen) {
        setBindingOpen(false)
        return
      }
      const r = (e.currentTarget as HTMLElement).getBoundingClientRect()
      const width = Math.min(344, window.innerWidth - 24)
      const left = Math.max(8, Math.min(r.right - width, window.innerWidth - width - 8))
      const height = 348
      const top = Math.max(8, Math.min(r.bottom + 6, window.innerHeight - height - 8))
      setBindingAnchor({ top, left, width })
      setBindingQuery('')
      setBindingOpen(true)
    }

    return (
      <>
        {/* One compact row — the heavy UI only appears when asked for */}
        <div className="flex items-center gap-1.5">
          <button
            ref={bindingTriggerRef}
            type="button"
            onClick={openPicker}
            className={cn(
              'flex-1 h-8 inline-flex items-center gap-1.5 px-2.5 rounded-lg border text-[11.5px] transition',
              bindingOpen
                ? 'bg-[#f8fbff] border-[#bfdbfe] text-[#1d4ed8]'
                : 'bg-white border-[#e4e6ed] text-[#475569] hover:border-[#bfdbfe] hover:bg-[#f8fbff]'
            )}
          >
            <Zap className="w-3.5 h-3.5 text-[#2563eb] shrink-0" />
            <span className="font-medium">插入动态数据</span>
            <span className="ml-auto text-[9.5px] text-[#a1a1aa] font-mono tabular-nums">
              {groups.reduce((n, g) => n + g.items.length, 0)}
            </span>
            <ChevronDown className={cn('w-3 h-3 text-[#94a3b8] shrink-0 transition-transform', bindingOpen && 'rotate-180')} />
          </button>
          <button
            type="button"
            onClick={() => {
              const first = ctxData.pools?.[0]?.id || ''
              if (!poolDialogId) setPoolDialogId(first)
              setPoolCreating((ctxData.pools || []).length === 0)
              setPoolDialogOpen(true)
            }}
            title="新建 / 管理数据池"
            className="h-8 shrink-0 inline-flex items-center gap-1 px-2 rounded-lg border border-[#e4e6ed] bg-white text-[11px] text-[#475569] hover:text-[#1d4ed8] hover:border-[#bfdbfe] transition"
          >
            <Database className="w-3.5 h-3.5" />
            数据池
          </button>
        </div>

        {onInsertBefore && (
          <div className="flex items-center gap-2 pt-0.5 pl-1">
            <span className="text-[9.5px] text-[#a1a1aa]">取数前置</span>
            <button
              type="button"
              onClick={() => onInsertBefore(step.id, 'human_approval')}
              className="text-[10px] text-[#6d28d9] hover:underline"
              title="在此输入框步骤之前插入一个「远程人工协助 / 区域截图反馈」步骤"
            >
              远程协助
            </button>
            <span className="text-[#e4e6ed]">·</span>
            <button
              type="button"
              onClick={e => { setBindingTab('pool'); openPicker(e) }}
              className="text-[10px] text-[#1d4ed8] hover:underline"
              title="从数据池选择字段，优先引用已有数据"
            >
              选择池字段
            </button>
          </div>
        )}

        {/* Floating picker (fixed, so the inspector's scroll area can never clip it) */}
        {bindingOpen && bindingAnchor && (
          <div
            ref={bindingPopRef}
            className="fixed z-[70] rounded-xl border border-[#e4e6ed] bg-white shadow-[0_18px_50px_-20px_rgba(15,23,42,0.4)] overflow-hidden"
            style={{ top: bindingAnchor.top, left: bindingAnchor.left, width: bindingAnchor.width }}
          >
            <div className="p-2 border-b border-[#f0f2f7]">
              <div className="relative">
                <Search className="w-3 h-3 text-[#94a3b8] absolute left-2 top-1/2 -translate-y-1/2" />
                <input
                  ref={bindingSearchRef}
                  value={bindingQuery}
                  onChange={(e) => setBindingQuery(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' && activeItems[0]) {
                      insertToken(field, activeItems[0].expr, activeItems[0].source)
                      setBindingOpen(false)
                    }
                  }}
                  placeholder="搜索数据池 / 变量 / 凭据，回车插入首条"
                  className="w-full h-7 pl-7 pr-2 rounded-lg bg-[#f5f6f8] border border-transparent focus:border-[#2563eb]/40 focus:bg-white text-[11px] placeholder:text-[#a1a1aa] focus:outline-none transition"
                />
              </div>
            </div>

            <div className="flex items-center gap-0.5 px-1.5 pt-1.5">
              {groups.map((g) => (
                <button
                  key={g.key}
                  type="button"
                  onClick={() => setBindingTab(g.key)}
                  className={cn(
                    'flex-1 min-w-0 px-1.5 py-1 rounded-md text-[10.5px] font-medium transition truncate',
                    bindingTab === g.key ? 'bg-[#eff6ff] text-[#1d4ed8]' : 'text-[#64748b] hover:bg-[#f5f6f8]'
                  )}
                  title={g.label}
                >
                  {g.label}
                  <span className="ml-1 text-[9px] font-mono opacity-60 tabular-nums">{g.items.length}</span>
                </button>
              ))}
            </div>

            <div className="max-h-[236px] overflow-y-auto p-1.5 space-y-0.5">
              {activeItems.length === 0 ? (
                <div className="px-2 py-7 text-center text-[10.5px] text-[#a1a1aa] leading-relaxed">
                  {q ? '没有匹配项' : activeGroup.empty}
                  {!q && bindingTab === 'pool' && (
                    <button
                      type="button"
                      onClick={() => {
                        setBindingOpen(false)
                        setPoolCreating(true)
                        setPoolDialogOpen(true)
                      }}
                      className="block mx-auto mt-1.5 text-[10.5px] text-[#2563eb] hover:underline"
                    >
                      新建数据池
                    </button>
                  )}
                </div>
              ) : (
                activeItems.map((c) => (
                  <button
                    key={c.label + c.expr}
                    type="button"
                    onClick={() => {
                      insertToken(field, c.expr, c.source)
                      setBindingOpen(false)
                    }}
                    className="group w-full flex items-center gap-2 px-2 py-1.5 rounded-lg text-left hover:bg-[#f4f6fa] transition-colors"
                  >
                    <span className={cn('w-1.5 h-1.5 rounded-full shrink-0', BINDING_DOTS[bindingTab])} />
                    <span className="flex-1 min-w-0 truncate text-[11.5px] text-[#334155]">{c.label}</span>
                    <span className="shrink-0 max-w-[46%] truncate font-mono text-[9.5px] text-[#a1a1aa] group-hover:text-[#2563eb]">
                      {c.source ? '＋取数并引用' : c.expr}
                    </span>
                  </button>
                ))
              )}
            </div>

            <div className="flex items-center justify-between px-2.5 py-1.5 border-t border-[#f0f2f7] text-[9.5px] text-[#a1a1aa]">
              {bindingTab === 'pool' ? (
                <button
                  type="button"
                  onClick={() => {
                    setBindingOpen(false)
                    setPoolCreating((ctxData.pools || []).length === 0)
                    if (!poolDialogId) setPoolDialogId(ctxData.pools?.[0]?.id || '')
                    setPoolDialogOpen(true)
                  }}
                  className="text-[10px] text-[#2563eb] hover:underline"
                >
                  ＋ 新建 / 管理数据池
                </button>
              ) : (
                <span>插入到光标处</span>
              )}
              <span>Esc 关闭</span>
            </div>
          </div>
        )}

        {/* Data-pool dialog: create a real pool, or add data to an existing one */}
        {poolDialogOpen && (
          <div className="fixed inset-0 z-[80] flex items-center justify-center p-4" onClick={() => setPoolDialogOpen(false)}>
            <div className="absolute inset-0 bg-slate-900/25 backdrop-blur-[2px]" />
            <div
              className="relative w-[460px] max-w-full rounded-2xl border border-[#e5e7ef] bg-white shadow-2xl p-4 space-y-3"
              onClick={(e) => e.stopPropagation()}
            >
              <div className="flex items-center gap-2">
                <div className="w-7 h-7 rounded-lg bg-[#eff6ff] flex items-center justify-center">
                  <Database className="w-3.5 h-3.5 text-[#1d4ed8]" />
                </div>
                <div className="min-w-0">
                  <div className="text-[12.5px] font-semibold text-[#18181b]">{poolCreating ? '新建数据池' : '数据池内容'}</div>
                  <div className="text-[10px] text-[#94a3b8]">
                    {poolCreating ? '创建后可立即写入数据并被流程引用' : '追加/重置数据，与数据池页面完全一致'}
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => setPoolDialogOpen(false)}
                  className="ml-auto p-1 rounded-md text-[#94a3b8] hover:bg-[#f4f5f8] hover:text-[#18181b] transition"
                >
                  <X className="w-3.5 h-3.5" />
                </button>
              </div>

              {poolCreating ? (
                <>
                  <div className="space-y-1">
                    <label className="af-label">数据池名称</label>
                    <input
                      autoFocus
                      value={poolNewName}
                      onChange={(e) => setPoolNewName(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' && poolNewName.trim() && !poolBusy) handleCreatePool()
                      }}
                      placeholder="例如 待处理订单队列"
                      className="af-input text-[12px]"
                    />
                  </div>
                  <div className="space-y-1">
                    <label className="af-label">消费模式</label>
                    <SimpleSelect
                      className="text-[11.5px] h-8"
                      value={poolNewMode}
                      onValueChange={(v) => setPoolNewMode(v as typeof poolNewMode)}
                      options={[
                        { value: 'consume_once', label: '用完即消（每条只取一次）' },
                        { value: 'cycle', label: '循环复用（取完回到第一条）' },
                        { value: 'random', label: '随机取一条' },
                      ]}
                    />
                  </div>
                </>
              ) : (
                <div className="flex items-center gap-1.5">
                  <SimpleSelect
                    className="text-[11.5px] h-8 flex-1"
                    value={poolDialogId || ctxData.pools?.[0]?.id || ''}
                    onValueChange={(v) => setPoolDialogId(v)}
                    options={(ctxData.pools || []).map((pl: any) => ({
                      value: pl.id,
                      label: `${pl.name}（可用 ${pl.available_count ?? 0}）`,
                    }))}
                    placeholder="暂无数据池"
                  />
                  <button
                    type="button"
                    onClick={handlePoolReset}
                    disabled={!poolDialogId || !!poolBusy}
                    className="inline-flex items-center gap-1 px-2 h-8 rounded-lg border border-[#e4e6ed] bg-white text-[11px] text-[#64748b] hover:text-[#b45309] hover:border-[#fde68a] transition disabled:opacity-40"
                    title="把所有条目恢复为可用"
                  >
                    {poolBusy === 'reset' ? <Loader2 className="w-3 h-3 animate-spin" /> : <RotateCcw className="w-3 h-3" />}
                    重置
                  </button>
                </div>
              )}

              <div className="space-y-1">
                <label className="af-label">{poolCreating ? '初始数据（可选）' : '追加数据'}</label>
                <textarea
                  rows={6}
                  value={poolDraftText}
                  onChange={(e) => setPoolDraftText(e.target.value)}
                  placeholder={'每行一条；JSON 行会自动解析成字段，例如\n{"订单号":"A001","金额":"99.00"}\n{"订单号":"A002","金额":"128.00"}'}
                  className="af-input font-mono text-[11.5px] resize-y"
                />
                <p className="text-[10px] text-[#94a3b8] leading-tight">
                  JSON 行里的字段会成为绑定标签，例如 <code className="font-mono">{'{{pool_item.订单号}}'}</code>
                </p>
              </div>

              <div className="flex items-center justify-between gap-2">
                <button
                  type="button"
                  onClick={() => setPoolCreating((v) => !v)}
                  className="text-[10.5px] text-[#2563eb] hover:underline disabled:opacity-40"
                  disabled={!!poolBusy}
                >
                  {poolCreating ? '← 选择已有数据池' : '＋ 新建数据池'}
                </button>
                <div className="flex items-center gap-1.5">
                  <Button variant="secondary" size="xs" onClick={() => setPoolDialogOpen(false)}>
                    关闭
                  </Button>
                  {poolCreating ? (
                    <Button
                      variant="brand"
                      size="xs"
                      onClick={handleCreatePool}
                      disabled={!poolNewName.trim() || !!poolBusy}
                    >
                      {poolBusy === 'create' ? <Loader2 className="w-3 h-3 animate-spin" /> : <Plus className="w-3 h-3" />}
                      创建数据池
                    </Button>
                  ) : (
                    <Button
                      variant="tonalBlue"
                      size="xs"
                      onClick={handlePoolAppend}
                      disabled={!poolDialogId || !poolDraftText.trim() || !!poolBusy}
                    >
                      {poolBusy === 'push' ? <Loader2 className="w-3 h-3 animate-spin" /> : <Plus className="w-3 h-3" />}
                      追加数据
                    </Button>
                  )}
                </div>
              </div>
            </div>
          </div>
        )}
      </>
    )
  }

  const renderWindowPicker = (field = 'window_title', label = '目标窗口标题（支持正则，留空表示全局）') => (
    <div>
      <div className="flex items-center justify-between mb-1">
        <label className="text-[11.5px] font-medium text-[#52525b]">{label}</label>
        <button type="button" onClick={loadAuxData} className="text-[11px] text-[#2563eb] hover:text-[#1d4ed8] flex items-center gap-0.5">
          <RefreshCw className="w-3 h-3" /> 刷新
        </button>
      </div>
      <input
        className="af-input font-mono text-xs"
        value={p[field] ?? ''}
        onChange={(e) => updateParam(field, e.target.value)}
        placeholder="例如：微信|记事本|Chrome"
        list="af-windows-datalist"
      />
      <datalist id="af-windows-datalist">
        {windows.map((w) => (
          <option key={w.hwnd} value={w.title}>
            [{w.process}] {w.title}
          </option>
        ))}
      </datalist>
    </div>
  )

  const visMeta = getStepVisualMeta(step.type)
  const accMeta = getStepAccent(step.type)
  const StepIconComp = visMeta.icon
  const breadcrumb = findStepBreadcrumb(workflow.steps, step.id)
  const links = stepLinks(workflow.steps, step, workflow.settings.default_delay_ms)
  const readinessFields = (
    <div className="space-y-2">
      <label className="af-label">{tr('就绪标志文字（可选）', 'Ready text (optional)')}</label>
      <input className="af-input text-xs" value={p.ready_text ?? ''}
        onChange={e => updateParam('ready_text', e.target.value)}
        placeholder={tr('例如「加载完成」或订单号', 'For example, an order number')} />
      {String(p.ready_text ?? '').trim() ? (
        <>
          <label className="flex items-center justify-between gap-2 text-xs">
            {tr('整段文字精确匹配', 'Match the entire text block')}
            <Switch checked={!!p.ready_exact} onCheckedChange={v => updateParam('ready_exact', v)} />
          </label>
          {renderWindowPicker('ready_window_title', tr('仅在指定窗口置于前台后识别（可选）', 'Foreground window title (optional)'))}
          <div className="flex items-center gap-2">
            <button type="button" onClick={() => handleCropTemplate(false, 'ready_region')} disabled={!!busyTool} className="af-btn-secondary text-xs">
              <Crop size={14}/>{p.ready_region ? tr('重选识别区域', 'Change region') : tr('框选文字区域', 'Select text region')}
            </button>
            {p.ready_region && <button type="button" className="text-xs text-slate-500" onClick={() => updateParam('ready_region', null)}>{tr('清除', 'Clear')}</button>}
          </div>
          <p className="text-[11px] text-slate-500">{p.ready_region ? `${p.ready_region.width} × ${p.ready_region.height} · ` : p.ready_window_title ? tr('指定窗口 · ', 'Window · ') : tr('全屏 · ', 'Screen · ')}
            {p.ready_exact ? tr('匹配完整的文字识别结果，可区分“完成”和“未完成”。', 'An entire recognized text block must match.') : tr('按包含文字匹配，请选加载完成后才出现的内容。', 'Choose text that only appears when loading finishes. Matches substrings.')}</p>
        </>
      ) : (
        <p className="text-[11px] text-slate-500">{tr('优先等下一步的目标。控件、找图等动作使用自身超时。没有目标时根据画面稳定性判断。', 'Targeted actions use their own timeout. Otherwise, wait for a stable screen.')}</p>
      )}
      <div className="flex items-center justify-between gap-2">
        <label className="af-label">{tr('智能等待超时 (ms)', 'Wait timeout (ms)')}</label>
        <input type="number" min={1} className="af-input font-mono text-xs max-w-28" value={p.max_wait_ms ?? 10000}
          onChange={e => updateParam('max_wait_ms', Number(e.target.value))}/>
      </div>
    </div>
  )
  const windowMode = (
    <div>
      <label className="af-label">浏览器窗口</label>
      <div className="flex gap-1 rounded-xl bg-slate-100 p-1">
        {[['keep', '默认'], ['normal','普通'], ['maximized', '最大化'], ['fullscreen', '全屏']].map(([value, label]) =>
          <button key={value} type="button" aria-pressed={(p.window_state || 'keep') === value}
            onClick={() => updateParam('window_state', value)}
            className="flex-1 rounded-lg py-1.5 text-xs text-slate-600 hover:text-blue-700 aria-pressed:bg-white aria-pressed:text-blue-700 aria-pressed:shadow-sm">{label}</button>)}
      </div>
    </div>
  )

  return (
    <div className="af-inspector h-full flex flex-col bg-white">
      {/* Header */}
      <div className="px-4 py-3 border-b border-[#e5e7ef] space-y-2.5 bg-[#fafbfd]">
        {breadcrumb && breadcrumb.length > 1 && (
          <div className="flex items-center gap-1 text-[10.5px] text-[#64748b] flex-wrap">
            {breadcrumb.slice(0, -1).map((item, idx) => (
              <React.Fragment key={item.step.id}>
                {idx > 0 && <ChevronRight className="w-3 h-3 text-[#cbd5e1]" />}
                <button
                  type="button"
                  onClick={() => onSelectStep?.(item.step.id)}
                  className="hover:text-[#1d4ed8] hover:underline truncate max-w-[130px]"
                >
                  {item.step.name}
                </button>
              </React.Fragment>
            ))}
            <ChevronRight className="w-3 h-3 text-[#cbd5e1]" />
            <span className="font-medium text-[#1d4ed8]">
              {breadcrumb[breadcrumb.length - 1].branchFromParent === 'else_children' ? 'ELSE 分支' : '嵌套步骤'}
            </span>
          </div>
        )}

        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2.5 min-w-0">
            <div className={cn('w-9 h-9 rounded-xl border flex items-center justify-center shrink-0 shadow-[inset_0_1px_0_rgba(255,255,255,0.8)]', accMeta.iconBg, accMeta.iconText, accMeta.iconBorder)}>
              <StepIconComp className="w-4 h-4" />
            </div>
            <div className="min-w-0 flex-1">
              <div className="text-[14px] font-semibold text-[#18181b] truncate">{tr(def?.label || step.type,step.type.replace(/_/g,' '))}</div>
            </div>
          </div>
          <div className="flex items-center gap-1 shrink-0">
            {onOpenCode && (
              <Button
                variant="outline"
                size="xs"
                onClick={() => onOpenCode(step.id)}
                title="在分屏/代码视图中定位此步骤对应的 Python 代码"
              >
                <Code2 className="w-3 h-3 text-[#2563eb]" />
                {tr('代码', 'Code')}
              </Button>
            )}
            <Button
              variant="outline"
              size="xs"
              onClick={handleTestStep}
              disabled={!!busyTool}
              title={tr('单独执行当前步骤', 'Test this step')}
            >
              {busyTool === 'test' ? <Loader2 className="w-3 h-3 animate-spin" /> : <Play className="w-3 h-3 text-[#16a34a]" />}
              {tr('试跑', 'Test')}
            </Button>
            {onClose && (
              <Button variant="ghost" size="iconSm" onClick={onClose} title={tr('收起属性面板', 'Hide properties')}>
                <X className="w-4 h-4" />
              </Button>
            )}
          </div>
        </div>

        {/* Context-Aware Debug Actions */}
        <details className="text-xs text-slate-600">
          <summary className="cursor-pointer hover:text-blue-700">{tr('调试与接录', 'Debug and record')}</summary>
          <div className="grid grid-cols-3 gap-1.5 mt-2">
          <button
            onClick={() => onRunToHere(step.id)}
            className="af-btn-secondary py-1.5 px-2 text-[11px]"
            title="从头运行并在本步骤执行完后停下"
          >
            <StepForward className="w-3 h-3 text-[#0284c7]" /> 跑至此处
          </button>
          <button
            onClick={() => onRunFromHere(step.id)}
            className="af-btn-secondary py-1.5 px-2 text-[11px]"
            title="跳过前面步骤，直接从本步骤往后运行"
          >
            <FastForward className="w-3 h-3 text-[#2563eb]" /> 从此运行
          </button>
          <button
            onClick={() => onReplayThenRecordAfter(step.id)}
            className="af-btn-secondary py-1.5 px-2 text-[11px]"
            title="先自动复现到这一步，完成后自动进入衔接录制并插在此步后面"
          >
            <CircleDot className="w-3 h-3 text-[#dc2626]" /> 跑完接录
          </button>
          </div>
        </details>
      </div>

      {/* Scrollable Body */}
      <div key={step.id} className="flex-1 overflow-y-auto p-4 space-y-4">
        {links.map(link => <button key={link.label} type="button" onClick={() => onLink(link.apply(), link.focus)}
          className="flex items-center gap-2 w-full p-2.5 rounded-xl text-left bg-blue-50 hover:bg-blue-100 text-blue-700 text-xs">
          <Zap size={14}/>{tr(link.label,link.label.replace('合入下一步 · 执行前等待 ', 'Merge into next step · Wait '))}
        </button>)}
        {/* Live Step Error / Status Banner */}
        {stepState?.error && (
          <div className="p-3 rounded-xl bg-[#fce8e6] border border-[#f6aea9] text-xs text-[#c5221f]">
            <div className="font-semibold mb-0.5">本步最近报错：</div>
            <div className="font-mono text-[11px] break-all">{stepState.error}</div>
          </div>
        )}

        {step.type !== 'human_approval' && <StepCheck rule={p.completion_check} web={step.type.startsWith('web_')} cdp={workflow.settings.cdp_url}
          change={rule=>updateParam('completion_check',rule)}/>}
        {/* Click Visual Thumbnail Preview */}
        {step.thumbnail && (
          <div className="p-2.5 rounded-xl bg-[#f8fafd] border border-slate-200 flex items-center gap-3">
            <img
              src={`/media/thumbnails/${step.thumbnail}`}
              alt="click anchor"
              className="w-24 h-14 object-cover rounded-lg border border-slate-200 shrink-0"
            />
            <div className="text-[11px] text-[#5f6368]">
              <div className="font-semibold text-[#202124]">点击位置</div>
              <div className="mt-0.5">红圈标记录制位置</div>
            </div>
          </div>
        )}

        {/* ---- Remote Human Assistance / Screenshot Feedback Inspector ---- */}
        {step.type === 'human_approval' && (
          <div className="space-y-3 p-3.5 rounded-xl bg-[#fafafa] border border-[#eceef2]">
            <div className="flex items-center gap-1.5 text-xs font-semibold text-[#6d28d9]">
              <Smartphone className="w-4 h-4" /> 远程人工协助 / 区域截图反馈
            </div>
            <div>
              <label className="af-label">通知标题</label>
              <input className="af-input" value={p.title ?? ''} onChange={(e) => updateParam('title', e.target.value)} placeholder="如：请查看截图并回复核对值 / 验证码 / 审批意见" />
            </div>
            <div>
              <label className="af-label">回复提示</label>
              <textarea rows={2} className="af-input text-xs" value={p.prompt ?? ''} onChange={(e) => updateParam('prompt', e.target.value)} />
            </div>
            <div className="grid grid-cols-2 gap-2.5">
              <div>
                <label className="af-label">回复方式</label>
                <SimpleSelect
                  className="text-xs"
                  value={p.approval_type || 'text_input'}
                  onValueChange={(v) => updateParam('approval_type', v)}
                  options={[
                    { value: 'text_input', label: '文本回复并反写输入框' },
                    { value: 'click_point', label: '手机直接点图回传坐标' },
                    { value: 'confirm', label: '确认批准 / 拒绝' },
                    { value: 'choice', label: '自定义按钮多选' },
                  ]}
                />
              </div>
              <div>
                <label className="af-label">反馈存入变量名</label>
                <input className="af-input font-mono text-xs" value={p.save_to ?? 'client_feedback'} onChange={(e) => updateParam('save_to', e.target.value)} />
              </div>
            </div>
            {p.approval_type === 'choice' && (
              <div>
                <label className="af-label">可选按钮（逗号分隔）</label>
                <input className="af-input text-xs" value={Array.isArray(p.options) ? p.options.join(', ') : p.options || ''} onChange={(e) => updateParam('options', e.target.value)} placeholder="继续提交, 跳过此单, 重新处理" />
              </div>
            )}
            <div>
              <label className="af-label">发给手机端的截图范围</label>
              <SimpleSelect
                className="text-xs"
                value={p.capture_mode || 'region'}
                onValueChange={(v) => updateParam('capture_mode', v)}
                options={[
                  { value: 'region', label: '框选区域' },
                  { value: 'full_screen', label: '整个桌面屏幕' },
                  { value: 'web_selector', label: '网页元素选择器（CDP 浏览器专用）' },
                  { value: 'window', label: '指定桌面窗口' },
                  { value: 'none', label: '不附带截图' },
                ]}
              />
            </div>
            {p.capture_mode === 'web_selector' && (
              <div className="space-y-1.5">
                <button onClick={() => handlePickWebElement('web_selector')} disabled={!!busyTool} className="af-btn-secondary w-full text-xs">
                  <Globe className="w-3.5 h-3.5 text-[#4f46e5]" /> 从浏览器拾取目标截图元素
                </button>
                <input className="af-input font-mono text-xs" value={p.web_selector ?? ''} onChange={(e) => updateParam('web_selector', e.target.value)} placeholder="例如 img.captcha-img 或 .verify-box" />
              </div>
            )}
            {p.capture_mode === 'region' && (
              <div className="space-y-1.5">
                <button onClick={() => handleCropTemplate(false)} disabled={!!busyTool} className="af-btn-secondary w-full text-xs">
                  <Crop className="w-3.5 h-3.5 text-[#d97706]" /> ✂ 框选发给手机的屏幕区域
                </button>
                {p.region && (
                  <div className="text-[11px] font-mono text-[#0e7490]">
                    已框选：({p.region.left}, {p.region.top}) {p.region.width}×{p.region.height}
                  </div>
                )}
              </div>
            )}
            {p.capture_mode === 'window' && renderWindowPicker('window_title', '截图窗口标题')}

            {p.approval_type === 'text_input' && (
              <div className="space-y-2.5 pt-3 border-t border-[#eceef2]">
                <div className="text-[11px] text-[#52525b]">
                  回复存入 <code className="px-1 py-0.5 rounded bg-[#f5f3ff] text-[#6d28d9]">{`{{${p.save_to || 'client_feedback'}}}`}</code>
                </div>
                <div className="flex flex-wrap gap-3 text-xs text-[#27272a]">
                  <label className="flex items-center gap-1.5">
                    <input type="checkbox" checked={!!p.auto_type_desktop} onChange={(e) => updateParam('auto_type_desktop', e.target.checked)} />
                    自动反写进桌面输入框
                  </label>
                  <label className="flex items-center gap-1.5">
                    <input type="checkbox" checked={!!p.clear_before} onChange={(e) => updateParam('clear_before', e.target.checked)} />
                    写入前清空(Ctrl+A)
                  </label>
                  <label className="flex items-center gap-1.5">
                    <input type="checkbox" checked={!!p.press_enter} onChange={(e) => updateParam('press_enter', e.target.checked)} />
                    写入后回车
                  </label>
                </div>
                {p.auto_type_desktop && (
                  <div className="p-2.5 rounded-xl bg-white border border-[#eceef2] space-y-2">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-[11px] text-[#1d4ed8] font-medium">回填位置</span>
                      {p.target_x != null && p.target_y != null && (
                        <button
                          type="button"
                          onClick={() => updateParams({ target_x: null, target_y: null })}
                          className="text-[10.5px] text-[#71717a] hover:text-[#dc2626]"
                        >
                          清除定点
                        </button>
                      )}
                    </div>
                    <button
                      type="button"
                      onClick={() => handlePickPoint('approval_target')}
                      disabled={!!busyTool}
                      className="af-btn-secondary w-full text-xs"
                    >
                      <Crosshair className="w-3.5 h-3.5 text-[#0891b2]" />
                      {p.target_x != null && p.target_y != null
                        ? `重选目标输入分段 (${p.target_x}, ${p.target_y})`
                        : '拾取目标输入框位置（留空则在当前焦点写入）'}
                    </button>
                    <div className="grid grid-cols-2 gap-2">
                      <input
                        type="number"
                        className="af-input font-mono text-xs"
                        placeholder="目标 X"
                        value={p.target_x ?? ''}
                        onChange={(e) => updateParam('target_x', e.target.value === '' ? null : Number(e.target.value))}
                      />
                      <input
                        type="number"
                        className="af-input font-mono text-xs"
                        placeholder="目标 Y"
                        value={p.target_y ?? ''}
                        onChange={(e) => updateParam('target_y', e.target.value === '' ? null : Number(e.target.value))}
                      />
                    </div>
                  </div>
                )}
                <input
                  className="af-input font-mono text-xs"
                  value={p.auto_input_selector ?? ''}
                  onChange={(e) => updateParam('auto_input_selector', e.target.value)}
                  placeholder="可选：若为网页也可填 CSS 选择器自动反写"
                />
              </div>
            )}

            {p.approval_type === 'click_point' && (
              <label className="flex items-center gap-1.5 text-xs text-[#3f3f46]">
                <input type="checkbox" checked={p.auto_click_point !== false} onChange={(e) => updateParam('auto_click_point', e.target.checked)} />
                收到手机端标点后，自动在桌面对应物理像素位置拟真点击！
              </label>
            )}

            <div className="grid grid-cols-2 gap-2">
              <div><label className="af-label">等待超时(秒)</label><input type="number" className="af-input font-mono text-xs" value={p.timeout_sec ?? 300} onChange={(e) => updateParam('timeout_sec', Number(e.target.value))} /></div>
              <div>
                <label className="af-label">拒绝时策略</label>
                <SimpleSelect
                  className="text-xs"
                  value={p.on_reject || 'fail'}
                  onValueChange={(v) => updateParam('on_reject', v)}
                  options={[
                    { value: 'fail', label: '终止报错' },
                    { value: 'skip_remaining', label: '结束本轮' },
                    { value: 'continue', label: '继续执行' },
                  ]}
                />
              </div>
            </div>
          </div>
        )}

        {/* ---- Consumable Data Pool Inspector ---- */}
        {(step.type === 'pool_pop' || step.type === 'pool_push') && (
          <div className="space-y-3 p-3.5 rounded-xl bg-[#fafafa] border border-[#eceef2]">
            <div className="flex items-center justify-between">
              <span className="flex items-center gap-1.5 text-xs font-semibold text-[#1d4ed8]">
                <Database className="w-4 h-4" /> 数据池
              </span>
              <button type="button" onClick={loadAuxData} className="text-[11px] text-[#2563eb] hover:underline">刷新</button>
            </div>
            <div>
              <label className="af-label">选择数据池</label>
              <SimpleSelect
                className="text-xs"
                value={p.pool_name || ''}
                onValueChange={(v) => updateParam('pool_name', v)}
                options={[
                  { value: '', label: '-- 请选择配置数据池 --' },
                  ...pools.map((pl) => ({
                    value: pl.name,
                    label: `${pl.name} [${pl.mode === 'consume_once' ? '用完即消' : pl.mode === 'cycle' ? '循环' : '随机'} · 余 ${pl.available_count} 条]`,
                  })),
                ]}
              />
            </div>
            {step.type === 'pool_pop' ? (
              <>
                {breadcrumb?.some(({step: parent}) => ['loop', 'loop_list'].includes(parent.type)) &&
                  pools.some(pl => [pl.name, pl.id].includes(p.pool_name) && pl.mode === 'consume_once') && (
                  <label className="flex items-center justify-between gap-2 rounded-xl bg-blue-50 px-3 py-2 text-xs text-blue-800">
                    {p.fresh ? '额外消耗一条' : '同一轮复用同一条'}
                    <Switch checked={!p.fresh} onCheckedChange={v => updateParam('fresh', !v)} />
                  </label>
                )}
                <div className="grid grid-cols-2 gap-2.5">
                  <div><label className="af-label">存入变量</label><input className="af-input font-mono text-xs" value={p.save_to ?? 'pool_item'} onChange={(e) => updateParam('save_to', e.target.value)} /></div>
                  <div>
                    <label className="af-label">池空时动作</label>
                    <SimpleSelect
                      className="text-xs"
                      value={p.on_empty || 'skip_remaining'}
                      onValueChange={(v) => updateParam('on_empty', v)}
                      options={[
                        { value: 'skip_remaining', label: '优雅结束流程' },
                        { value: 'continue', label: '置空继续' },
                        { value: 'fail', label: '报错终止' },
                      ]}
                    />
                  </div>
                </div>
                <div className="text-[11px] text-[#52525b] bg-white p-2.5 rounded-lg border border-[#eceef2] leading-relaxed">
                  引用结果 <code>{'{{' + (p.save_to || 'pool_item') + '}}'}</code>
                </div>
              </>
            ) : (
              <div>
                <label className="af-label">要写入的值（文本或 JSON，支持 {'{{变量}}'}）</label>
                <textarea rows={3} className="af-input font-mono text-xs" value={p.value ?? ''} onChange={(e) => updateParam('value', e.target.value)} />
              </div>
            )}
          </div>
        )}

        {/* Mouse & Keyboard */}
        {(step.type === 'mouse_click' || step.type === 'mouse_move') && (
          <div className="space-y-3">
            <button onClick={() => handlePickPoint('coord')} disabled={!!busyTool} className="w-full af-btn-primary py-2 text-xs">
              {busyTool === 'coord' ? <Loader2 className="w-4 h-4 animate-spin" /> : <Crosshair className="w-4 h-4" />}
              屏幕十字准星取点（同时捕获窗口与相对坐标）
            </button>
            <div className="flex flex-wrap gap-3 text-xs text-[#3f3f46]">
              <label className="flex items-center gap-1.5 cursor-pointer">
                <input type="checkbox" checked={!!p.relative_to_window} onChange={(e) => updateParams({ relative_to_window: e.target.checked, ...(e.target.checked ? { relative_to_card: false } : {}) })} />
                相对窗口坐标
              </label>
              {step.type === 'mouse_click' && (
                <label className="flex items-center gap-1.5 cursor-pointer text-[#15803d] font-medium">
                  <input type="checkbox" checked={!!p.relative_to_card} onChange={(e) => updateParams({ relative_to_card: e.target.checked, ...(e.target.checked ? { relative_to_window: false } : {}) })} />
                  相对当前循环卡片偏移（卡片内多处填值/点击）
                </label>
              )}
            </div>
            {p.relative_to_card && step.type === 'mouse_click' ? (
              <div className="p-2.5 rounded-xl bg-[#f0fdf4] border border-[#bbf7d0] space-y-2">
                <div className="text-[11px] text-[#166534]">运行时会自动加到当前循环卡片的锚点坐标 (card_x, card_y) 上，滚屏与不等高卡片也精准命中。</div>
                <div className="grid grid-cols-2 gap-2">
                  <div><label className="af-label">卡片偏移 ΔX</label><input type="number" className="af-input font-mono text-xs" value={p.card_offset_x ?? 0} onChange={(e) => updateParam('card_offset_x', Number(e.target.value))} /></div>
                  <div><label className="af-label">卡片偏移 ΔY</label><input type="number" className="af-input font-mono text-xs" value={p.card_offset_y ?? 0} onChange={(e) => updateParam('card_offset_y', Number(e.target.value))} /></div>
                </div>
              </div>
            ) : p.relative_to_window ? (
              <>
                {renderWindowPicker('window_title', '基准窗口标题')}
                <div className="grid grid-cols-2 gap-2">
                  <div><label className="af-label">相对 X</label><input type="number" className="af-input font-mono" value={p.rel_x ?? 0} onChange={(e) => updateParam('rel_x', Number(e.target.value))} /></div>
                  <div><label className="af-label">相对 Y</label><input type="number" className="af-input font-mono" value={p.rel_y ?? 0} onChange={(e) => updateParam('rel_y', Number(e.target.value))} /></div>
                </div>
              </>
            ) : (
              <div className="grid grid-cols-2 gap-2">
                <div><label className="af-label">屏幕 X</label><input type="number" className="af-input font-mono" value={p.x ?? 0} onChange={(e) => updateParam('x', Number(e.target.value))} /></div>
                <div><label className="af-label">屏幕 Y</label><input type="number" className="af-input font-mono" value={p.y ?? 0} onChange={(e) => updateParam('y', Number(e.target.value))} /></div>
              </div>
            )}
            {step.type === 'mouse_click' && (
              <div className="grid grid-cols-3 gap-2">
                <div>
                  <label className="af-label">按键</label>
                  <SimpleSelect
                    className="text-xs"
                    value={p.button || 'left'}
                    onValueChange={(v) => updateParam('button', v)}
                    options={[
                      { value: 'left', label: '左键' },
                      { value: 'right', label: '右键' },
                      { value: 'middle', label: '中键' },
                    ]}
                  />
                </div>
                <div><label className="af-label">次数</label><input type="number" min={1} max={5} className="af-input font-mono" value={p.clicks ?? 1} onChange={(e) => updateParam('clicks', Number(e.target.value))} /></div>
                <div><label className="af-label">抖动(px)</label><input type="number" min={0} max={30} className="af-input font-mono" value={p.jitter_px ?? 0} onChange={(e) => updateParam('jitter_px', Number(e.target.value))} /></div>
              </div>
            )}
          </div>
        )}

        {step.type === 'mouse_click' && p.ready_patch && workflow.settings.smart_pacing !== false && (
          <label className="flex items-center justify-between gap-2 text-xs">
            {tr('点击前核对录制图像', 'Check recorded image before clicking')}
            <Switch checked={p.check_ready !== false} onCheckedChange={v => updateParam('check_ready', v)}/>
          </label>
        )}

        {step.type === 'mouse_drag' && (
          <div className="space-y-3">
            <div className="grid grid-cols-2 gap-2">
              <button onClick={() => handlePickPoint('drag_start')} className="af-btn-secondary text-xs"><Crosshair className="w-3.5 h-3.5 text-[#0891b2]" /> 取起点 ({p.x1},{p.y1})</button>
              <button onClick={() => handlePickPoint('drag_end')} className="af-btn-secondary text-xs"><Crosshair className="w-3.5 h-3.5 text-[#059669]" /> 取终点 ({p.x2},{p.y2})</button>
            </div>
            <div className="grid grid-cols-2 gap-2">
              <div><label className="af-label">起点 X1</label><input type="number" className="af-input font-mono" value={p.x1 ?? 0} onChange={(e) => updateParam('x1', Number(e.target.value))} /></div>
              <div><label className="af-label">起点 Y1</label><input type="number" className="af-input font-mono" value={p.y1 ?? 0} onChange={(e) => updateParam('y1', Number(e.target.value))} /></div>
              <div><label className="af-label">终点 X2</label><input type="number" className="af-input font-mono" value={p.x2 ?? 0} onChange={(e) => updateParam('x2', Number(e.target.value))} /></div>
              <div><label className="af-label">终点 Y2</label><input type="number" className="af-input font-mono" value={p.y2 ?? 0} onChange={(e) => updateParam('y2', Number(e.target.value))} /></div>
            </div>
            <div><label className="af-label">拖拽耗时（秒）</label><input type="number" step="0.05" className="af-input font-mono" value={p.duration_sec ?? 0.45} onChange={(e) => updateParam('duration_sec', Number(e.target.value))} /></div>
          </div>
        )}

        {step.type === 'mouse_scroll' && (
          <div className="space-y-3">
            <div className="grid grid-cols-2 gap-2">
              <div><label className="af-label">滚动刻度（负向下）</label><input type="number" className="af-input font-mono" value={p.clicks ?? -5} onChange={(e) => updateParam('clicks', Number(e.target.value))} /></div>
              <div className="flex items-end pb-1.5"><label className="flex items-center gap-2 text-xs text-[#3f3f46]"><input type="checkbox" checked={!!p.horizontal} onChange={(e) => updateParam('horizontal', e.target.checked)} /> 水平滚轮</label></div>
            </div>
            <div className="grid grid-cols-2 gap-2">
              <div><label className="af-label">目标 X（留空原地滚）</label><input className="af-input font-mono" value={p.x ?? ''} onChange={(e) => updateParam('x', e.target.value)} /></div>
              <div><label className="af-label">目标 Y</label><input className="af-input font-mono" value={p.y ?? ''} onChange={(e) => updateParam('y', e.target.value)} /></div>
            </div>
          </div>
        )}

        {step.type === 'key_press' && (
          <div className="grid grid-cols-2 gap-2">
            <div><label className="af-label">按键名</label><input className="af-input font-mono" value={p.key ?? 'enter'} onChange={(e) => updateParam('key', e.target.value)} /></div>
            <div><label className="af-label">次数</label><input type="number" min={1} className="af-input font-mono" value={p.count ?? 1} onChange={(e) => updateParam('count', Number(e.target.value))} /></div>
          </div>
        )}

        {step.type === 'hotkey' && (
          <div>
            <label className="af-label">组合键</label>
            <input className="af-input font-mono" value={p.keys ?? 'ctrl+c'} onChange={(e) => updateParam('keys', e.target.value)} />
            <div className="flex flex-wrap gap-1.5 mt-2">
              {['ctrl+a', 'ctrl+c', 'ctrl+v', 'ctrl+s', 'alt+tab', 'alt+f4', 'win+d'].map((hk) => (
                <button key={hk} type="button" onClick={() => updateParam('keys', hk)} className="px-2 py-0.5 text-[11px] font-mono bg-[#f4f4f5] hover:bg-[#e4e4e7] text-[#1d4ed8] border border-[#e4e4e7] rounded">{hk}</button>
              ))}
            </div>
          </div>
        )}

        {step.type === 'text_input' && (
          <div className="space-y-3">
            {renderDynamicDataBar('text')}
            <div>
              <label className="af-label">输入文本</label>
              <textarea
                rows={4}
                ref={(el) => {
                  fieldRefs.current.text = el
                }}
                className="af-input font-mono text-xs"
                value={p.text ?? ''}
                onChange={(e) => updateParam('text', e.target.value)}
              />
            </div>
            <details className="af-fold"><summary>输入方式与速度</summary>
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="af-label">输入方式</label>
                <SimpleSelect
                  className="text-xs"
                  value={p.mode || 'auto'}
                  onValueChange={(v) => updateParam('mode', v)}
                  options={[
                    { value: 'auto', label: '自动选择' },
                    { value: 'hardware_scancode', label: '硬件扫描码' },
                    { value: 'remote_paste', label: '远程粘贴' },
                    { value: 'human_unicode', label: '模拟键入' },
                    { value: 'unicode', label: '快速键入' },
                    { value: 'clipboard', label: '粘贴' },
                  ]}
                />
              </div>
              <div><label className="af-label">字符间隔(ms)</label><input type="number" className="af-input font-mono" value={p.char_delay_ms ?? 22} onChange={(e) => updateParam('char_delay_ms', Number(e.target.value))} /></div>
            </div>
            </details>
            <div className="flex flex-wrap gap-4 text-xs text-[#3f3f46]">
              <label className="flex items-center gap-1.5"><input type="checkbox" checked={!!p.clear_before} onChange={(e) => updateParam('clear_before', e.target.checked)} /> 先清空</label>
              <label className="flex items-center gap-1.5"><input type="checkbox" checked={!!p.press_enter} onChange={(e) => updateParam('press_enter', e.target.checked)} /> 回车</label>
              <label className="flex items-center gap-1.5"><input type="checkbox" checked={!!p.click_first} onChange={(e) => updateParam('click_first', e.target.checked)} /> 先点击聚焦</label>
            </div>
            {p.click_first && (
              <div className="p-2.5 rounded-xl bg-[#fafafa] border border-[#eceef2] space-y-2">
                <button onClick={() => handlePickPoint('coord')} className="af-btn-secondary w-full text-xs"><Crosshair className="w-3.5 h-3.5 text-[#2563eb]" /> 取输入框坐标 ({p.x},{p.y})</button>
                <div className="grid grid-cols-2 gap-2">
                  <input type="number" className="af-input font-mono text-xs" value={p.x ?? 0} onChange={(e) => updateParam('x', Number(e.target.value))} />
                  <input type="number" className="af-input font-mono text-xs" value={p.y ?? 0} onChange={(e) => updateParam('y', Number(e.target.value))} />
                </div>
              </div>
            )}
          </div>
        )}

        {step.type === 'clipboard_set' && <div><label className="af-label">写入剪贴板内容</label><textarea rows={3} className="af-input font-mono text-xs" value={p.text ?? ''} onChange={(e) => updateParam('text', e.target.value)} /></div>}
        {step.type === 'clipboard_get' && (
          <div className="space-y-3">
            <div><label className="af-label">保存到变量名</label><input className="af-input font-mono" value={p.save_to ?? 'clip_text'} onChange={(e) => updateParam('save_to', e.target.value)} /></div>
            <div>
              <label className="af-label">结果清洗规则</label>
              <SimpleSelect
                className="text-xs"
                value={p.clean_mode || 'trim'}
                onValueChange={(v) => updateParam('clean_mode', v)}
                options={[
                  { value: 'trim', label: '去除首尾空格（推荐）' },
                  { value: 'single_line', label: '合并换行为单行' },
                  { value: 'digits', label: '仅提取数字/金额' },
                  { value: 'alnum', label: '仅提取编号/字母数字' },
                  { value: 'raw', label: '保留原始内容' },
                ]}
              />
            </div>
          </div>
        )}

        {step.type === 'file_search' && (
          <div className="space-y-3">
            <div>
              <label className="af-label">搜索目录</label>
              <input className="af-input font-mono text-xs" value={p.directory ?? ''} placeholder="例如 D:\工作目录" onChange={e => updateParam('directory', e.target.value)} />
            </div>
            <div>
              <label className="af-label">文件名或通配符</label>
              <input className="af-input font-mono text-xs" value={p.pattern ?? ''} placeholder="例如 管理器.exe 或 报表*.xlsx" onChange={e => updateParam('pattern', e.target.value)} />
            </div>
            <SimpleSelect value={p.mode || 'unique'} onValueChange={v => updateParams({ mode: v, open_result: v !== 'all' && !!p.open_result })}
              options={[{ value: 'unique', label: '唯一匹配 · 多个结果时报错' }, { value: 'newest', label: '最近修改的文件' }, { value: 'all', label: '全部路径 · 用于遍历列表' }]} />
            <label className="flex items-center justify-between text-xs">包含子目录<Switch checked={p.recursive !== false} onCheckedChange={v => updateParam('recursive', v)} /></label>
            {p.mode !== 'all' && <label className="flex items-center justify-between text-xs">找到后打开文件或启动程序<Switch checked={!!p.open_result} onCheckedChange={v => updateParam('open_result', v)} /></label>}
            <div className="grid grid-cols-2 gap-2">
              <div><label className="af-label">存入变量</label><input className="af-input font-mono text-xs" value={p.save_to ?? 'file_path'} onChange={e => updateParam('save_to', e.target.value)} /></div>
              <div><label className="af-label">超时（秒）</label><input type="number" min={1} className="af-input text-xs" value={p.timeout_sec ?? 30} onChange={e => updateParam('timeout_sec', Number(e.target.value))} /></div>
            </div>
            <p className="text-[11px] leading-relaxed text-slate-500">{p.mode === 'all' ? '最多返回 500 条路径。下一步可添加通用循环，遍历该变量。' : p.open_result ? '请指定可信目录。打开后可用「激活窗口」等待应用出现。' : '只保存匹配到的完整路径。'}</p>
          </div>
        )}

        {step.type === 'app_launch' && (
          <div className="space-y-3">
            <div><label className="af-label">程序路径或命令</label><input className="af-input font-mono text-xs" value={p.target ?? ''} onChange={(e) => updateParam('target', e.target.value)} /></div>
            <div><label className="af-label">启动参数</label><input className="af-input font-mono text-xs" value={p.args ?? ''} onChange={(e) => updateParam('args', e.target.value)} /></div>
            <div><label className="af-label">启动后等待(ms)</label><input type="number" className="af-input font-mono" value={p.wait_ms ?? 800} onChange={(e) => updateParam('wait_ms', Number(e.target.value))} /></div>
          </div>
        )}

        {(step.type === 'window_activate' || step.type === 'window_wait') && (
          <div className="space-y-3">
            {renderWindowPicker('title_pattern', '窗口标题正则')}
            <div><label className="af-label">进程名正则（可选）</label><input className="af-input font-mono text-xs" value={p.process_pattern ?? ''} onChange={(e) => updateParam('process_pattern', e.target.value)} /></div>
            <div className="grid grid-cols-2 gap-2">
              <div><label className="af-label">超时（秒）</label><input type="number" className="af-input font-mono" value={p.timeout_sec ?? 5} onChange={(e) => updateParam('timeout_sec', Number(e.target.value))} /></div>
              {step.type === 'window_activate' ? (
                <div className="flex items-end pb-1.5"><label className="flex items-center gap-2 text-xs text-[#3f3f46]"><input type="checkbox" checked={!!p.maximize} onChange={(e) => updateParam('maximize', e.target.checked)} /> 最大化</label></div>
              ) : (
                <div>
                  <label className="af-label">等待状态</label>
                  <SimpleSelect
                    className="text-xs"
                    value={p.state || 'appear'}
                    onValueChange={(v) => updateParam('state', v)}
                    options={[
                      { value: 'appear', label: '出现' },
                      { value: 'close', label: '关闭' },
                    ]}
                  />
                </div>
              )}
            </div>
          </div>
        )}

        {(step.type === 'uia_click' || step.type === 'uia_set_text' || step.type === 'uia_get_text') && (
          <div className="space-y-3">
            <button onClick={() => handlePickPoint('uia')} disabled={!!busyTool} className="w-full af-btn-primary py-2 text-xs"><Crosshair className="w-4 h-4" /> 点击桌面控件自动拾取 UIA 属性</button>
            {renderWindowPicker('window_title', '所属窗口标题')}
            <div className="grid grid-cols-2 gap-2">
              <div><label className="af-label">控件名称 Name</label><input className="af-input font-mono text-xs" value={p.control_name ?? ''} onChange={(e) => updateParam('control_name', e.target.value)} /></div>
              <div><label className="af-label">AutomationId</label><input className="af-input font-mono text-xs" value={p.automation_id ?? ''} onChange={(e) => updateParam('automation_id', e.target.value)} /></div>
            </div>
            <div className="grid grid-cols-2 gap-2">
              <div><label className="af-label">控件类型</label><input className="af-input font-mono text-xs" value={p.control_type ?? ''} onChange={(e) => updateParam('control_type', e.target.value)} /></div>
              <div><label className="af-label">超时（秒）</label><input type="number" className="af-input font-mono" value={p.timeout_sec ?? 5} onChange={(e) => updateParam('timeout_sec', Number(e.target.value))} /></div>
            </div>
            {step.type === 'uia_set_text' && <div><label className="af-label">写入文本</label><textarea rows={3} className="af-input font-mono text-xs" value={p.text ?? ''} onChange={(e) => updateParam('text', e.target.value)} /></div>}
            {step.type === 'uia_get_text' && <div><label className="af-label">保存到变量</label><input className="af-input font-mono" value={p.save_to ?? 'ctrl_text'} onChange={(e) => updateParam('save_to', e.target.value)} /></div>}
          </div>
        )}

        {(step.type === 'image_click' || step.type === 'image_wait') && (
          <div className="space-y-3">
            <button onClick={() => handleCropTemplate(true)} disabled={!!busyTool} className="w-full af-btn-primary py-2 text-xs"><Crop className="w-4 h-4" /> 框选屏幕区域保存为找图模板</button>
            <div>
              <label className="af-label">选择模板图像</label>
              <SimpleSelect
                className="text-xs"
                value={p.template || ''}
                onValueChange={(v) => updateParam('template', v)}
                options={[
                  { value: '', label: '-- 请选择或框选新建模板 --' },
                  ...templates.map((t) => ({ value: t.filename, label: `${t.name} (${t.width}×${t.height})` })),
                ]}
              />
              {p.template && <div className="mt-2 p-2 bg-[#f4f5f7] rounded-xl flex justify-center"><img src={`/media/templates/${p.template}`} alt="template" className="max-h-24 object-contain rounded" /></div>}
            </div>
            <div className="grid grid-cols-2 gap-2">
              <div><label className="af-label">相似度</label><input type="number" step="0.02" min={0.4} max={0.99} className="af-input font-mono" value={p.confidence ?? 0.82} onChange={(e) => updateParam('confidence', Number(e.target.value))} /></div>
              <div><label className="af-label">超时（秒）</label><input type="number" className="af-input font-mono" value={p.timeout_sec ?? 8} onChange={(e) => updateParam('timeout_sec', Number(e.target.value))} /></div>
            </div>
            {renderWindowPicker('window_title', '限定窗口（留空全屏）')}
          </div>
        )}

        {(step.type === 'ocr_click' || step.type === 'ocr_read') && (
          <div className="space-y-3">
            {step.type === 'ocr_click' && (
              <>
                <div><label className="af-label">查找并点击的屏幕文字</label><input className="af-input" value={p.query ?? ''} onChange={(e) => updateParam('query', e.target.value)} /></div>
                <div className="grid grid-cols-2 gap-2">
                  <div><label className="af-label">超时（秒）</label><input type="number" className="af-input font-mono" value={p.timeout_sec ?? 8} onChange={(e) => updateParam('timeout_sec', Number(e.target.value))} /></div>
                  <div className="flex items-end gap-3 pb-1.5 text-xs text-[#3f3f46]">
                    <label className="flex items-center gap-1"><input type="checkbox" checked={!!p.exact} onChange={(e) => updateParam('exact', e.target.checked)} /> 精确</label>
                    <label className="flex items-center gap-1"><input type="checkbox" checked={!!p.use_regex} onChange={(e) => updateParam('use_regex', e.target.checked)} /> 正则</label>
                  </div>
                </div>
              </>
            )}
            {renderWindowPicker('window_title', '限定窗口（留空全屏）')}
            {step.type === 'ocr_read' && (
              <div className="space-y-2.5">
                <div className="af-subcard p-2.5 space-y-2">
                  <div className="flex items-center justify-between">
                    <span className="text-[11px] text-[#3f3f46] font-medium">巡检识别区域（可选，留空识别整个窗口/全屏）</span>
                    {p.region && (
                      <button type="button" onClick={() => updateParam('region', null)} className="text-[10.5px] text-[#71717a] hover:text-[#dc2626]">
                        清除框选
                      </button>
                    )}
                  </div>
                  <button type="button" onClick={() => handleCropTemplate(false)} disabled={!!busyTool} className="af-btn-secondary w-full text-xs">
                    <Crop className="w-3.5 h-3.5 text-[#d97706]" />
                    {p.region ? `重选区域 (${p.region.left},${p.region.top} · ${p.region.width}×${p.region.height})` : '✂ 框选局部巡检区域'}
                  </button>
                </div>
                <div><label className="af-label">识别文字存入变量</label><input className="af-input font-mono" value={p.save_to ?? 'screen_text'} onChange={(e) => updateParam('save_to', e.target.value)} /></div>
                <div>
                  <label className="af-label">结果清洗规则</label>
                  <SimpleSelect
                    className="text-xs"
                    value={p.clean_mode || 'trim'}
                    onValueChange={(v) => updateParam('clean_mode', v)}
                    options={[
                      { value: 'trim', label: '去除首尾空格（推荐）' },
                      { value: 'single_line', label: '合并换行为单行' },
                      { value: 'digits', label: '仅提取数字/金额' },
                      { value: 'alnum', label: '仅提取编号/字母数字' },
                      { value: 'raw', label: '保留原始内容' },
                    ]}
                  />
                </div>
                <label className="flex items-center justify-between gap-2 p-2.5 rounded-xl bg-[#fafafa] border border-[#e4e4e7] text-xs text-[#27272a]">
                  <span>提取后同步复制到剪贴板</span>
                  <Switch checked={!!p.copy_to_clipboard} onCheckedChange={(v) => updateParam('copy_to_clipboard', v)} />
                </label>
              </div>
            )}
          </div>
        )}

        {step.type === 'screenshot' && (
          <div className="space-y-3">
            {renderWindowPicker('window_title', '截取窗口（留空截全屏）')}
            <div><label className="af-label">文件名（可选）</label><input className="af-input font-mono text-xs" value={p.filename ?? ''} onChange={(e) => updateParam('filename', e.target.value)} /></div>
            <div><label className="af-label">路径存入变量</label><input className="af-input font-mono" value={p.save_to ?? 'shot_path'} onChange={(e) => updateParam('save_to', e.target.value)} /></div>
          </div>
        )}

        {['web_connect', 'web_goto', 'http_request'].includes(step.type) && (
          <p className="text-xs text-slate-500">{tr('访问被拒绝或限流（HTTP 403 / 429）时停止本次运行，不自动重试。', 'A 403 or 429 stops this run without retries.')}</p>
        )}

        {step.type === 'web_connect' && (
          <div className="space-y-3">
            <div>
              <label className="af-label">浏览器控制模式</label>
              <SimpleSelect
                className="text-xs"
                value={p.mode || 'cdp'}
                onValueChange={(v) => updateParam('mode', v)}
                options={[
                  { value: 'cdp', label: '接管本机浏览器' },
                  { value: 'persistent', label: '独立浏览器' },
                ]}
              />
            </div>
            {(p.mode !== 'persistent' || !p.headless) && windowMode}
            {(p.mode || 'cdp') === 'cdp' ? (
              <details className="af-fold"><summary>连接设置</summary>
              <SimpleSelect value={p.channel || 'chrome'} onValueChange={v => updateParam('channel',v)}
                options={[{value:'chrome',label:'Chrome'},{value:'msedge',label:'Edge'}]}/>
              <div className="mt-2"><label className="af-label">CDP 调试地址</label><input className="af-input font-mono text-xs" value={p.cdp_url ?? 'http://127.0.0.1:9222'} onChange={(e) => updateParam('cdp_url', e.target.value)} /></div></details>
            ) : (
              <div className="grid grid-cols-2 gap-2.5">
                <div>
                  <label className="af-label">内核</label>
                  <SimpleSelect
                    className="text-xs"
                    value={p.channel || 'chrome'}
                    onValueChange={(v) => updateParam('channel', v)}
                    options={[
                      { value: 'chrome', label: 'Chrome' },
                      { value: 'msedge', label: 'Edge' },
                    ]}
                  />
                </div>
                <div className="flex items-end pb-1.5"><label className="flex items-center gap-2 text-xs text-[#3f3f46]"><input type="checkbox" checked={!!p.headless} onChange={(e) => updateParam('headless', e.target.checked)} /> 无头模式</label></div>
              </div>
            )}
          </div>
        )}

        {step.type === 'web_goto' && (
          <div className="space-y-3">
            <div><label className="af-label">网址</label><input className="af-input font-mono text-xs" value={p.url ?? ''} onChange={(e) => updateParam('url', e.target.value)} /></div>
            <div>
              <p className="text-xs text-slate-500 mb-3">优先使用当前浏览器，未连接时自动启动。</p>
              {windowMode}
            </div>
            <details className="af-fold">
              <summary>加载设置</summary>
              <label className="af-label">等待条件</label>
              <SimpleSelect
                className="text-xs"
                value={p.wait_until || 'domcontentloaded'}
                onValueChange={(v) => updateParam('wait_until', v)}
                options={[
                  { value: 'domcontentloaded', label: 'DOM 就绪' },
                  { value: 'load', label: '完全加载' },
                  { value: 'networkidle', label: '网络空闲' },
                ]}
              />
              <label className="af-label mt-3">超时（毫秒）</label>
              <input className="af-input" type="number" min={0} value={p.timeout_ms ?? 30000} onChange={e => updateParam('timeout_ms',Number(e.target.value))}/>
            </details>
          </div>
        )}

        {(step.type === 'web_click' || step.type === 'web_input' || step.type === 'web_wait' || step.type === 'web_extract' || step.type === 'web_select') && (
          <div className="space-y-3">
            <div className="grid grid-cols-2 gap-2">
              <button onClick={() => handlePickWebElement('selector')} disabled={!!busyTool} className="w-full af-btn-secondary border-[#c7d2fe] bg-[#eef2ff]/60 text-[#4338ca] hover:bg-[#e0e7ff] py-2 text-xs">
                {busyTool === 'webpick' ? <Loader2 className="w-4 h-4 animate-spin" /> : <Globe className="w-4 h-4" />}
                拾取元素
              </button>
              <button onClick={() => handleVerifyWebSelector('selector')} disabled={!!busyTool} className="w-full af-btn-secondary border-[#bbf7d0] bg-[#f0fdf4]/70 text-[#15803d] hover:bg-[#dcfce7] py-2 text-xs">
                {busyTool === 'webverify' ? <Loader2 className="w-4 h-4 animate-spin" /> : <CheckCircle2 className="w-4 h-4" />}
                验证能否点到
              </button>
            </div>
            <div><label className="af-label">元素选择器</label><input className="af-input font-mono text-xs" value={p.selector ?? ''} onChange={(e) => updateParam('selector', e.target.value)} /></div>
            {Array.isArray(p.selector_candidates) && p.selector_candidates.length > 1 && (
              <div className="text-[11px] text-[#52525b] bg-[#fafafa] border border-[#e4e4e7] rounded-lg px-2.5 py-1.5">
                备用选择器 · {p.selector_candidates.length - 1} 个
              </div>
            )}
            {step.type === 'web_wait' && (p.selector
              ? <SimpleSelect value={p.state || 'visible'} onValueChange={v => updateParam('state',v)}
                  options={[{value:'visible',label:'等待可见'},{value:'hidden',label:'等待隐藏'},{value:'attached',label:'等待出现'},{value:'detached',label:'等待移除'}]} />
              : <p className="text-xs text-slate-500">留空时等待网络空闲</p>)}
            {step.type === 'web_input' && (
              <>
                {renderDynamicDataBar('text')}
                <div>
                  <label className="af-label">填写内容</label>
                  <textarea
                    rows={3}
                    ref={(el) => {
                      fieldRefs.current.text = el
                    }}
                    className="af-input font-mono text-xs"
                    value={p.text ?? ''}
                    onChange={(e) => updateParam('text', e.target.value)}
                  />
                </div>
                <div className="grid grid-cols-2 gap-2.5">
                  <div>
                    <label className="af-label">方式</label>
                    <SimpleSelect
                      className="text-xs"
                      value={p.input_mode || 'fill'}
                      onValueChange={(v) => updateParam('input_mode', v)}
                      options={[
                        { value: 'fill', label: 'Fill 直接填值' },
                        { value: 'type', label: 'Type 拟真逐字' },
                        { value: 'paste', label: 'Paste 粘贴' },
                      ]}
                    />
                  </div>
                  <div><label className="af-label">间隔(ms)</label><input type="number" className="af-input font-mono" value={p.delay_ms ?? 35} onChange={(e) => updateParam('delay_ms', Number(e.target.value))} /></div>
                </div>
                <div className="flex gap-4 text-xs text-[#3f3f46]">
                  <label className="flex items-center gap-1.5"><input type="checkbox" checked={!!p.clear_before} onChange={(e) => updateParam('clear_before', e.target.checked)} /> 先清空</label>
                  <label className="flex items-center gap-1.5"><input type="checkbox" checked={!!p.press_enter} onChange={(e) => updateParam('press_enter', e.target.checked)} /> 回车</label>
                </div>
              </>
            )}
            {step.type === 'web_extract' && (
              <div className="space-y-2.5">
                <div className="grid grid-cols-2 gap-2.5">
                  <div>
                    <label className="af-label">提取类型</label>
                    <SimpleSelect
                      className="text-xs"
                      value={p.extract_type || 'inner_text'}
                      onValueChange={(v) => updateParam('extract_type', v)}
                      options={[
                        { value: 'inner_text', label: '元素文本' },
                        { value: 'all_texts', label: '全部列表' },
                        { value: 'value', label: '输入框值' },
                        { value: 'attr', label: '元素属性' },
                        { value: 'html', label: 'HTML' },
                      ]}
                    />
                  </div>
                  <div><label className="af-label">存入变量</label><input className="af-input font-mono text-xs" value={p.save_to ?? 'web_data'} onChange={(e) => updateParam('save_to', e.target.value)} /></div>
                </div>
                <div>
                  <label className="af-label">结果清洗规则</label>
                  <SimpleSelect
                    className="text-xs"
                    value={p.clean_mode || 'trim'}
                    onValueChange={(v) => updateParam('clean_mode', v)}
                    options={[
                      { value: 'trim', label: '去除首尾空格（推荐）' },
                      { value: 'single_line', label: '合并换行为单行' },
                      { value: 'digits', label: '仅提取数字/金额' },
                      { value: 'alnum', label: '仅提取编号/字母数字' },
                      { value: 'raw', label: '保留原始内容' },
                    ]}
                  />
                </div>
                <label className="flex items-center justify-between gap-2 p-2.5 rounded-xl bg-[#fafafa] border border-[#e4e4e7] text-xs text-[#27272a]">
                  <span>提取后同步复制到剪贴板</span>
                  <Switch checked={!!p.copy_to_clipboard} onCheckedChange={(v) => updateParam('copy_to_clipboard', v)} />
                </label>
              </div>
            )}
            {step.type === 'web_select' && (
              <div className="grid grid-cols-2 gap-2">
                <div><label className="af-label">Value</label><input className="af-input font-mono text-xs" value={p.value ?? ''} onChange={(e) => updateParam('value', e.target.value)} /></div>
                <div><label className="af-label">或 Label</label><input className="af-input text-xs" value={p.label ?? ''} onChange={(e) => updateParam('label', e.target.value)} /></div>
              </div>
            )}
          </div>
        )}

        {step.type === 'web_eval_js' && (
          <div className="space-y-3">
            <div className="border border-slate-200 rounded-xl overflow-hidden h-44">
              <Editor height="100%" defaultLanguage="javascript" theme="light" value={p.script ?? ''} onChange={(v) => updateParam('script', v || '')} options={{ minimap: { enabled: false }, fontSize: 12, lineNumbers: 'off', scrollBeyondLastLine: false }} />
            </div>
            <div><label className="af-label">返回值存入变量</label><input className="af-input font-mono" value={p.save_to ?? 'js_result'} onChange={(e) => updateParam('save_to', e.target.value)} /></div>
          </div>
        )}

        {step.type === 'web_switch_tab' && (
          <div className="space-y-3">
            <div><label className="af-label">标题/URL关键词</label><input className="af-input" value={p.match ?? ''} onChange={(e) => updateParam('match', e.target.value)} /></div>
            <div><label className="af-label">或打开新标签页 URL</label><input className="af-input font-mono text-xs" value={p.new_url ?? ''} onChange={(e) => updateParam('new_url', e.target.value)} /></div>
          </div>
        )}

        {step.type === 'web_scroll' && (
          <div className="space-y-3">
            <div><label className="af-label">垂直滚动像素</label><input type="number" className="af-input font-mono" value={p.delta_y ?? 600} onChange={(e) => updateParam('delta_y', Number(e.target.value))} /></div>
            <div><label className="af-label">或滚动到元素选择器</label><input className="af-input font-mono text-xs" value={p.selector ?? ''} onChange={(e) => updateParam('selector', e.target.value)} /></div>
          </div>
        )}

        {step.type === 'wait' && (
          <div className="space-y-3">
            {/* 方式二选一：一眼选定，不需要读说明 */}
            <div className="grid grid-cols-2 gap-2">
              {[
                { smart: true, icon: <Zap className="w-3.5 h-3.5" />, title: tr('智能等待', 'Smart wait'), sub: tr('就绪后继续', 'Until ready') },
                { smart: false, icon: <Clock className="w-3.5 h-3.5" />, title: tr('固定等待', 'Fixed wait'), sub: tr('按指定时长继续', 'Set duration') },
              ].map((m) => {
                const active = !!p.smart_wait === m.smart
                return (
                  <button
                    key={String(m.smart)}
                    type="button"
                    onClick={() => !active && updateParams({ smart_wait: m.smart, min_ms: m.smart ? 240 : '', max_ms: '' })}
                    className={cn(
                      'flex items-start gap-2 p-2.5 rounded-xl border text-left transition',
                      active
                        ? 'border-[#2563eb] bg-[#eff6ff]/60 text-[#1d4ed8]'
                        : 'border-[#e4e4e7] bg-white text-[#52525b] hover:border-[#cbd5e1]'
                    )}
                  >
                    <span className="mt-0.5 shrink-0">{m.icon}</span>
                    <span className="min-w-0">
                      <span className="block text-xs font-semibold">{m.title}</span>
                      <span className="block text-[11px] opacity-75">{m.sub}</span>
                    </span>
                  </button>
                )
              })}
            </div>

            {p.smart_wait ? (
              <div className="space-y-2.5">
                <div className="flex flex-wrap gap-1.5">
                  {[
                    { label: '快速', cap: '8s', min_ms: 180, idle_cap_ms: 800, max_wait_ms: 8000 },
                    { label: '常规', cap: '10s', min_ms: 240, idle_cap_ms: 1400, max_wait_ms: 10000 },
                    { label: '慢加载', cap: '15s', min_ms: 350, idle_cap_ms: 2500, max_wait_ms: 15000 },
                  ].map((preset) => (
                    <button
                      key={preset.label}
                      type="button"
                      onClick={() => updateParams({ min_ms: preset.min_ms, idle_cap_ms: preset.idle_cap_ms, max_wait_ms: preset.max_wait_ms })}
                      className={cn(
                        'px-2.5 py-1 rounded-full text-[11px] border transition',
                        (p.max_wait_ms ?? 10000) === preset.max_wait_ms && (p.idle_cap_ms ?? 1400) === preset.idle_cap_ms
                          ? 'bg-[#eff6ff] border-[#2563eb] text-[#1d4ed8] font-medium'
                          : 'bg-white border-[#e4e4e7] text-[#52525b] hover:bg-[#f4f4f5]'
                      )}
                    >
                      {preset.label} · {preset.cap}
                    </button>
                  ))}
                </div>
                {readinessFields}
                <button type="button" onClick={() => setShowWaitTune((v) => !v)} className="text-[11px] text-[#2563eb] hover:underline">
                  {showWaitTune ? '收起微调' : '调整缓冲与静止观察时间'}
                </button>
                {showWaitTune && (
                  <div className="grid grid-cols-2 gap-2">
                    <div><label className="af-label">最短缓冲 (ms)</label><input type="number" min={0} className="af-input font-mono text-xs" value={p.min_ms === '' ? 240 : p.min_ms ?? 240} onChange={(e) => updateParam('min_ms', Number(e.target.value))} /></div>
                    <div><label className="af-label">静止观察上限 (ms)</label><input type="number" min={0} className="af-input font-mono text-xs" value={p.idle_cap_ms ?? 1400} onChange={(e) => updateParam('idle_cap_ms', Number(e.target.value))} /></div>
                  </div>
                )}
              </div>
            ) : (
              <div className="space-y-2.5">
                <div className="flex flex-wrap gap-1.5">
                  {[
                    { label: tr('0.5 秒','0.5 s'), ms: 500 },
                    { label: tr('1 秒','1 s'), ms: 1000 },
                    { label: tr('2 秒','2 s'), ms: 2000 },
                    { label: tr('5 秒','5 s'), ms: 5000 },
                  ].map((chip) => (
                    <button
                      key={chip.ms}
                      type="button"
                      onClick={() => updateParam('ms', chip.ms)}
                      className={cn(
                        'px-3 py-1 rounded-full text-xs border transition',
                        Number(p.ms ?? 1000) === chip.ms
                          ? 'bg-[#eff6ff] border-[#2563eb] text-[#1d4ed8] font-medium'
                          : 'bg-white border-[#e4e4e7] text-[#52525b] hover:bg-[#f4f4f5]'
                      )}
                    >
                      {chip.label}
                    </button>
                  ))}
                </div>
                <div><label className="af-label">{tr('自定义时长（毫秒）', 'Duration (ms)')}</label><input type="number" className="af-input font-mono" value={p.ms ?? 1000} onChange={(e) => updateParam('ms', Number(e.target.value))} /></div>
              </div>
            )}

          </div>
        )}

        {step.type === 'set_var' && (
          <div className="space-y-3">
            <div><label className="af-label">变量名</label><input className="af-input font-mono" value={p.key ?? ''} onChange={(e) => updateParam('key', e.target.value)} /></div>
            <div><label className="af-label">变量值 / 表达式</label><input className="af-input font-mono text-xs" value={p.value ?? ''} onChange={(e) => updateParam('value', e.target.value)} /></div>
            <label className="flex items-center gap-2 text-xs text-[#3c4043]"><input type="checkbox" checked={!!p.is_expression} onChange={(e) => updateParam('is_expression', e.target.checked)} /> Python 表达式</label>
          </div>
        )}

        {step.type === 'random_choice' && (
          <div className="space-y-3">
            <div className="rounded-xl border border-violet-100 bg-violet-50/60 p-3 text-xs text-slate-700">
              <strong>每次只执行一个入口</strong>
              <p className="mt-1 leading-relaxed">每个直接子步骤都是候选。若一个入口需要多个动作，请先组成「步骤组」。</p>
              <ol className="mt-2 space-y-1">
                {step.children.map((child, i) => <li key={child.id} className={cn('truncate', !child.enabled && 'text-slate-400 line-through')}>{i + 1}. {child.name}</li>)}
              </ol>
              {step.children.filter(c => c.enabled).length < 2 && <p className="mt-2 text-amber-700">请添加至少两个可用入口才能随机切换。</p>}
            </div>
            <label className="flex items-center justify-between text-xs">本次运行避免连续选中同一入口<Switch checked={p.avoid_repeat !== false} onCheckedChange={v => updateParam('avoid_repeat', v)} /></label>
            {p.avoid_repeat !== false && step.children.filter(child => child.enabled).length === 2 &&
              <p className="text-xs text-slate-500">两个入口时，首次随机选择，之后交替执行。关闭上方开关可让每轮独立抽取，允许连续重复。</p>}
            <div><label className="af-label">选中结果存入变量（可留空）</label><input className="af-input font-mono text-xs" value={p.save_to ?? 'entry'} onChange={e => updateParam('save_to', e.target.value)} /></div>
            {p.save_to && <p className="text-xs text-slate-500">可引用 <code>{'{{' + p.save_to + '.name}}'}</code> 和 <code>{'{{' + p.save_to + '.index}}'}</code></p>}
          </div>
        )}
        {step.type === 'step_group' && <p className="text-xs leading-relaxed text-slate-600">依次执行组内步骤。放入「随机入口」后，整组作为一个候选。</p>}

        {step.type === 'condition_if' && (() => {
          const condType = (p.cond_type || 'expr') as 'var_check' | 'screen_text' | 'screen_image' | 'web_element' | 'expr'
          return (
            <div className="space-y-3 p-3.5 rounded-2xl bg-[#f8fafd] border border-[#e4e4e7]">
              <div className="flex items-center justify-between">
                <div className="text-xs font-semibold text-[#18181b]">分支规则</div>
                <label className="flex items-center gap-1.5 text-[11px] text-[#52525b] cursor-pointer">
                  <input type="checkbox" checked={!!p.negate} onChange={(e) => updateParam('negate', e.target.checked)} />
                  结果取反 (NOT)
                </label>
              </div>
              <div className="text-[11px] text-[#52525b] leading-relaxed">
                条件成立时执行「满足」，否则执行「否则」。
              </div>

              <div>
                <label className="af-label">判断依据</label>
                <SimpleSelect
                  className="text-xs"
                  value={condType}
                  onValueChange={(v) => updateParam('cond_type', v)}
                  options={[
                    { value: 'var_check', label: '变量 / 当前卡片文字（如 card_text 包含/不包含）' },
                    { value: 'screen_text', label: '屏幕或当前卡片内是否出现文字（实时 OCR）' },
                    { value: 'screen_image', label: '屏幕或当前卡片内是否出现图标/图片' },
                    { value: 'web_element', label: '网页元素是否存在 / 文本包含（CDP）' },
                    { value: 'expr', label: '自定义 Python 条件表达式（高级）' },
                  ]}
                />
              </div>

              {condType === 'var_check' && (
                <div className="space-y-2.5">
                  <div className="grid grid-cols-2 gap-2">
                    <div>
                      <label className="af-label">变量名（支持点路径）</label>
                      <input
                        className="af-input font-mono text-xs"
                        value={p.var_name ?? 'card_text'}
                        onChange={(e) => updateParam('var_name', e.target.value)}
                        placeholder="card_text / row.status"
                      />
                    </div>
                    <div>
                      <label className="af-label">比较方式</label>
                      <SimpleSelect
                        className="text-xs"
                        value={p.op || 'contains'}
                        onValueChange={(v) => updateParam('op', v)}
                        options={[
                          { value: 'contains', label: '包含' },
                          { value: 'not_contains', label: '不包含' },
                          { value: 'contains_any', label: '包含任一词 (逗号隔开)' },
                          { value: 'not_contains_any', label: '均不包含 (逗号隔开)' },
                          { value: 'equals', label: '完全等于' },
                          { value: 'not_equals', label: '不等于' },
                          { value: 'not_empty', label: '非空' },
                          { value: 'is_empty', label: '为空' },
                          { value: 'gt', label: '数值 >' },
                          { value: 'gte', label: '数值 ≥' },
                          { value: 'lt', label: '数值 <' },
                          { value: 'lte', label: '数值 ≤' },
                          { value: 'regex', label: '正则匹配' },
                        ]}
                      />
                    </div>
                  </div>
                  {!['not_empty', 'is_empty'].includes(p.op || 'contains') && (
                    <div>
                      <label className="af-label">目标内容（支持 {'{{变量}}'}）</label>
                      <input
                        className="af-input text-xs"
                        value={p.target ?? ''}
                        onChange={(e) => updateParam('target', e.target.value)}
                        placeholder="例如：在线, 活跃 或 已沟通"
                      />
                    </div>
                  )}
                </div>
              )}

              {condType === 'screen_text' && (
                <div className="space-y-2.5">
                  <div>
                    <label className="af-label">检测关键词（逗号隔开，命中任一即成立）</label>
                    <input
                      className="af-input text-xs"
                      value={p.query ?? ''}
                      onChange={(e) => updateParam('query', e.target.value)}
                      placeholder="例如：已沟通, 立即沟通, 验证码"
                    />
                  </div>
                  <div className="grid grid-cols-2 gap-2">
                    <div>
                      <label className="af-label">判断条件</label>
                      <SimpleSelect
                        className="text-xs"
                        value={p.match_mode || 'exists'}
                        onValueChange={(v) => updateParam('match_mode', v)}
                        options={[
                          { value: 'exists', label: '出现该文字' },
                          { value: 'not_exists', label: '未出现该文字' },
                        ]}
                      />
                    </div>
                    <div className="flex items-end pb-1.5">
                      <label className="flex items-center gap-1.5 text-xs text-[#15803d] font-medium cursor-pointer">
                        <input
                          type="checkbox"
                          checked={!!p.use_current_card_region}
                          onChange={(e) => updateParam('use_current_card_region', e.target.checked)}
                        />
                        仅查当前循环卡片内
                      </label>
                    </div>
                  </div>
                </div>
              )}

              {condType === 'screen_image' && (
                <div className="space-y-2.5">
                  <div className="flex items-center gap-2">
                    <button type="button" onClick={() => handleCropTemplate(true)} disabled={!!busyTool} className="af-btn-primary py-1.5 px-3 text-xs">
                      <Crop className="w-3.5 h-3.5" /> 框选判断模板
                    </button>
                    <label className="flex items-center gap-1.5 text-xs text-[#15803d] font-medium cursor-pointer">
                      <input
                        type="checkbox"
                        checked={!!p.use_current_card_region}
                        onChange={(e) => updateParam('use_current_card_region', e.target.checked)}
                      />
                      仅查当前卡片内
                    </label>
                  </div>
                  <div>
                    <label className="af-label">图标/图片模板</label>
                    <SimpleSelect
                      className="text-xs"
                      value={p.template || ''}
                      onValueChange={(v) => updateParam('template', v)}
                      options={[
                        { value: '', label: '-- 选择或框选模板 --' },
                        ...templates.map((t) => ({ value: t.filename, label: `${t.name} (${t.width}×${t.height})` })),
                      ]}
                    />
                  </div>
                  <div className="grid grid-cols-2 gap-2">
                    <SimpleSelect
                      className="text-xs"
                      value={p.match_mode || 'exists'}
                      onValueChange={(v) => updateParam('match_mode', v)}
                      options={[
                        { value: 'exists', label: '画面出现该图' },
                        { value: 'not_exists', label: '画面未出现该图' },
                      ]}
                    />
                    <input
                      type="number"
                      step="0.02"
                      min={0.5}
                      max={0.98}
                      className="af-input font-mono text-xs"
                      value={p.confidence ?? 0.82}
                      onChange={(e) => updateParam('confidence', Number(e.target.value))}
                    />
                  </div>
                </div>
              )}

              {condType === 'web_element' && (
                <div className="space-y-2.5">
                  <div>
                    <label className="af-label">网页元素选择器 (CSS / XPath)</label>
                    <input
                      className="af-input font-mono text-xs"
                      value={p.selector ?? ''}
                      onChange={(e) => updateParam('selector', e.target.value)}
                      placeholder=".badge-online 或 button.chat"
                    />
                  </div>
                  <div className="grid grid-cols-2 gap-2">
                    <SimpleSelect
                      className="text-xs"
                      value={p.match_mode || 'exists'}
                      onValueChange={(v) => updateParam('match_mode', v)}
                      options={[
                        { value: 'exists', label: '元素存在' },
                        { value: 'not_exists', label: '元素不存在' },
                        { value: 'text_contains', label: '元素文字包含' },
                        { value: 'text_not_contains', label: '元素文字不含' },
                      ]}
                    />
                    <label className="flex items-center gap-1.5 text-xs text-[#15803d] font-medium cursor-pointer">
                      <input
                        type="checkbox"
                        checked={!!p.within_current_card}
                        onChange={(e) => updateParam('within_current_card', e.target.checked)}
                      />
                      限定当前卡片内
                    </label>
                  </div>
                  {(p.match_mode === 'text_contains' || p.match_mode === 'text_not_contains') && (
                    <input
                      className="af-input text-xs"
                      value={p.target ?? ''}
                      onChange={(e) => updateParam('target', e.target.value)}
                      placeholder="匹配文字内容"
                    />
                  )}
                </div>
              )}

              {condType === 'expr' && (
                <div>
                  <label className="af-label">Python 条件表达式</label>
                  <input
                    className="af-input font-mono text-xs"
                    value={p.expression ?? ''}
                    onChange={(e) => updateParam('expression', e.target.value)}
                    placeholder="any(k in str(vars.get('card_text', '')) for k in ['在线'])"
                  />
                </div>
              )}
            </div>
          )
        })()}

        {step.type === 'loop_list' && (
          <div className="space-y-3.5">
            <details className="af-fold">
              <summary>当前项 · {'{{' + (p.item_var || 'card_text') + '}}'}</summary>
              <div className="mt-1.5 pt-1.5 border-t border-[#bbf7d0]">
                <strong>循环嵌套</strong>：每一层有独立变量作用域，内层结束会自动还原外层的当前项；内层读取外层用{' '}
                <code className="px-1 py-0.5 rounded bg-white border border-[#bbf7d0] font-mono text-[10.5px]">{`{{outer.${p.item_var || 'card_text'}}}`}</code>
                （上一层）或 <code className="px-1 py-0.5 rounded bg-white border border-[#bbf7d0] font-mono text-[10.5px]">{`{{loops.0.${p.item_var || 'card_text'}}}`}</code>
                （0 = 最外层）。
              </div>
            </details>

            {/* ① 列表来源 */}
            <div>
              <label className="af-label">① 列表来源</label>
              <SimpleSelect
                className="text-xs"
                value={p.source_mode || 'web_cards'}
                onValueChange={(v) => {
                  updateParam('source_mode', v)
                  setListPick(null)
                  setListPreview(null)
                }}
                options={[
                  { value: 'web_cards', label: '网页同类元素 (DOM 精确识别 · 推荐)' },
                  { value: 'uia_items', label: '桌面控件列表 (原生 UIA · 微信/钉钉/ERP 等)' },
                  { value: 'ocr_items', label: '屏幕找字按钮 (零 CDP · 网页/桌面/远控通用)' },
                  { value: 'image_items', label: '屏幕找图图标 (零 CDP · 网页/桌面/远控通用)' },
                  { value: 'grid_step', label: '两点等距步进坐标 (无按钮卡片兜底)' },
                ]}
              />
            </div>

            {/* ② 目标窗口 */}
            {(p.source_mode || 'web_cards') === 'web_cards' ? (
              <div className="space-y-2 p-3 rounded-xl bg-[#fafafa] border border-[#eceef2]">
                <div className="flex items-center justify-between">
                  <span className="text-[11px] font-semibold text-[#52525b]">② 浏览器标签页</span>
                  <button
                    type="button"
                    onClick={handleRefreshTabs}
                    disabled={!!busyTool}
                    className="text-[10.5px] text-[#2563eb] hover:underline flex items-center gap-1"
                  >
                    {busyTool === 'tabs' ? <Loader2 className="w-3 h-3 animate-spin" /> : <RefreshCw className="w-3 h-3" />}
                    刷新标签页
                  </button>
                </div>
                <SimpleSelect
                  className="text-xs"
                  value={p.tab_index === null || p.tab_index === undefined ? '' : String(p.tab_index)}
                  onValueChange={(v) => updateParam('tab_index', v === '' ? null : Number(v))}
                  options={[
                    { value: '', label: '自动（运行时取当前活动标签页）' },
                    ...listTabs.map((t) => ({
                      value: String(t.index),
                      label: `#${t.index + 1} ${t.title || '(无标题)'} · ${(t.url || '').slice(0, 40)}`,
                    })),
                  ]}
                />
                {listTabsDetail && (
                  <div className="text-[10.5px] text-[#dc2626] leading-snug">
                    {listTabsDetail}（请用调试模式启动浏览器，或先点下方「启动调试浏览器」）
                  </div>
                )}
                <div>
                  <label className="af-label">标题或网址关键词</label>
                  <input
                    className="af-input text-xs"
                    value={p.tab_match ?? ''}
                    onChange={(e) => updateParam('tab_match', e.target.value)}
                    placeholder="例如：BOSS直聘 或 zhipin.com"
                  />
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <button
                    type="button"
                    onClick={handleRefreshTabs}
                    disabled={!!busyTool}
                    className="af-btn-secondary py-1.5 text-xs"
                  >
                    <RefreshCw className="w-3.5 h-3.5" /> 重新读取标签页
                  </button>
                  <button
                    type="button"
                    onClick={async () => {
                      setBusyTool('launchcdp')
                      try {
                        await api.launchCDP({})
                        onNotify('已启动调试浏览器，请打开目标网页后重新读取标签页', 'success')
                      } catch (e: any) {
                        onNotify(`启动失败：${e.message}`, 'error')
                      } finally {
                        setBusyTool('')
                      }
                    }}
                    disabled={!!busyTool}
                    className="af-btn-secondary py-1.5 text-xs"
                  >
                    <Globe className="w-3.5 h-3.5 text-[#2563eb]" /> 启动调试浏览器
                  </button>
                </div>
              </div>
            ) : (
              <div className="space-y-2 p-3 rounded-xl bg-[#fafafa] border border-[#eceef2]">
                <div className="flex items-center justify-between">
                  <span className="text-[11px] font-semibold text-[#52525b]">② 目标窗口</span>
                  <button
                    type="button"
                    onClick={loadAuxData}
                    className="text-[10.5px] text-[#2563eb] hover:underline flex items-center gap-1"
                  >
                    <RefreshCw className="w-3 h-3" /> 刷新窗口
                  </button>
                </div>
                <SimpleSelect
                  className="text-xs"
                  value={p.window_title ?? ''}
                  onValueChange={(v) => {
                    const w = windows.find((x) => x.title === v)
                    updateParams({ window_title: v, window_hwnd: w ? w.hwnd : 0 })
                  }}
                  options={[
                    { value: '', label: '不指定（当前屏幕 / 任意窗口）' },
                    ...windows.map((w) => ({ value: w.title, label: `${w.title}${w.process ? ` · ${w.process}` : ''}` })),
                  ]}
                />
                <div>
                  <label className="af-label">或手动填写窗口标题关键字</label>
                  <input
                    className="af-input text-xs"
                    value={p.window_title ?? ''}
                    onChange={(e) => updateParam('window_title', e.target.value)}
                    placeholder="例如：微信 / 钉钉 / 用友 U8"
                  />
                </div>
              </div>
            )}

            {(p.source_mode || 'web_cards') === 'web_cards' && (
              <div className="space-y-2.5 p-3 rounded-xl bg-[#fafafa] border border-[#eceef2]">
                <div className="text-[11px] font-semibold text-[#52525b]">③ 匹配列表项</div>
                <button
                  type="button"
                  onClick={handlePickListWeb}
                  disabled={!!busyTool}
                  className="af-btn-primary w-full py-2 text-xs"
                >
                  {busyTool === 'picklistweb' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Crosshair className="w-3.5 h-3.5" />}
                  选择同类元素
                </button>
                <div className="text-[10.5px] text-[#71717a] leading-snug">
                  绿框标记同类元素，↑ ↓ 调整范围，点击确认。
                </div>
                {listPick?.mode === 'web_cards' && (
                  <div className="p-2 rounded-lg bg-[#f0fdf4] border border-[#bbf7d0] text-[11px] text-[#166534] space-y-1">
                    <div className="font-medium">已识别 {listPick.count} 个列表项</div>
                    {listPick.samples?.length > 0 && (
                      <div className="text-[10.5px] text-[#15803d] leading-snug">
                        示例：{listPick.samples.slice(0, 3).filter(Boolean).join(' / ') || '(无文本)'}
                      </div>
                    )}
                    {listPick.empty > 0 && (
                      <div className="text-[10.5px] text-amber-700 bg-amber-50 border border-amber-200 rounded px-1.5 py-1 leading-snug">
                        ⚠ 其中 {listPick.empty} 项没有任何文字（多为纯图标元素）。若这不是你要循环的对象，请重新「选择元素」并按 ↑/↓ 换一层。
                      </div>
                    )}
                  </div>
                )}
                <div>
                  <label className="af-label">列表项选择器</label>
                  <input
                    className="af-input font-mono text-xs"
                    value={p.selector ?? ''}
                    onChange={(e) => updateParam('selector', e.target.value)}
                    placeholder="点上方「选择元素」自动生成，例如 .job-card-item"
                  />
                </div>
                <div className="p-2 rounded-lg bg-white border border-[#e4e6ed] space-y-1.5">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-[11px] font-semibold text-[#52525b]">每轮点击哪里</span>
                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        onClick={handlePickInnerTarget}
                        disabled={!!busyTool}
                        className="af-btn-secondary py-1 px-2 text-[10.5px]"
                      >
                        {busyTool === 'pickinner' ? <Loader2 className="w-3 h-3 animate-spin" /> : <Crosshair className="w-3 h-3" />}
                        在页面中选择点击目标
                      </button>
                      {p.click_inner && (
                        <button
                          type="button"
                          onClick={() => updateParam('click_inner', '')}
                          className="text-[10.5px] text-[#71717a] hover:text-[#dc2626] flex items-center gap-0.5"
                        >
                          <X className="w-3 h-3" /> 恢复为整项
                        </button>
                      )}
                    </div>
                  </div>
                  <div className="text-[10.5px] text-[#52525b] leading-snug">
                    {p.click_inner ? (
                      <>
                        当前：每轮点击项内的 <code className="font-mono text-[#15803d]">{p.click_inner}</code>
                        {listPick?.innerCount ? `（${listPick.innerCount}/${listPick.count} 项命中）` : ''}
                        ；未命中的项会自动退回点击整项。
                      </>
                    ) : (
                      <>当前：每轮直接点击高亮的循环项本身（与拾取时鼠标指着的元素一致）。</>
                    )}
                  </div>
                </div>
                <div>
                  <label className="af-label">返回列表方式</label>
                  <SimpleSelect
                    className="text-xs"
                    value={p.return_mode || 'none'}
                    onValueChange={(v) => updateParam('return_mode', v)}
                    options={[
                      { value: 'none', label: '使用循环体内录好的返回按钮（默认）' },
                      { value: 'close_new_tab', label: '自动关闭新开的详情页签并返回列表页' },
                      { value: 'browser_back', label: '自动执行浏览器后退返回列表页' },
                    ]}
                  />
                </div>
              </div>
            )}

            {p.source_mode === 'uia_items' && (
              <div className="space-y-2.5 p-3 rounded-xl bg-[#fafafa] border border-[#eceef2]">
                <div className="text-[11px] font-semibold text-[#52525b]">③ 匹配列表项</div>
                <button
                  type="button"
                  onClick={handlePickListDesktop}
                  disabled={!!busyTool}
                  className="af-btn-primary w-full py-2 text-xs"
                >
                  {busyTool === 'picklistdesk' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Crosshair className="w-3.5 h-3.5" />}
                  选择元素（鼠标悬停即高亮全部同类控件）
                </button>
                <div className="text-[10.5px] text-[#71717a] leading-snug">
                  绿框标记同类元素，↑ ↓ 调整范围，点击确认。
                </div>
                {listPick?.mode === 'uia_items' && (
                  <div className="p-2 rounded-lg bg-[#f0fdf4] border border-[#bbf7d0] text-[11px] text-[#166534] space-y-1">
                    <div className="font-medium">已识别 {listPick.count} 个同类列表项</div>
                    <div className="text-[10.5px] text-[#15803d]">匹配特征：{listPick.selector || '控件类型'}</div>
                    {listPick.samples?.length > 0 && (
                      <div className="text-[10.5px] text-[#15803d] leading-snug">
                        示例：{listPick.samples.slice(0, 3).filter(Boolean).join(' / ') || '(无文本)'}
                      </div>
                    )}
                  </div>
                )}
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label className="af-label">控件类型 (可多选，逗号分隔)</label>
                    <input
                      className="af-input font-mono text-xs"
                      value={p.uia_control_type ?? ''}
                      onChange={(e) => updateParam('uia_control_type', e.target.value)}
                      placeholder="ListItemControl,DataItemControl"
                    />
                  </div>
                  <div>
                    <label className="af-label">类名 ClassName（可选）</label>
                    <input
                      className="af-input font-mono text-xs"
                      value={p.uia_class_name ?? ''}
                      onChange={(e) => updateParam('uia_class_name', e.target.value)}
                      placeholder="拾取后自动填写"
                    />
                  </div>
                </div>
                <div>
                  <label className="af-label">名称正则（选填）</label>
                  <input
                    className="af-input font-mono text-xs"
                    value={p.uia_control_name ?? ''}
                    onChange={(e) => updateParam('uia_control_name', e.target.value)}
                    placeholder="留空 = 不过滤名称"
                  />
                </div>
              </div>
            )}

            {p.source_mode === 'ocr_items' && (
              <div className="space-y-2.5 p-3 rounded-xl bg-[#fafafa] border border-[#eceef2]">
                <div className="flex items-end gap-2">
                  <div className="flex-1">
                    <label className="af-label">每张卡片上的入口按钮文字</label>
                    <input
                      className="af-input text-xs"
                      value={p.query ?? ''}
                      onChange={(e) => updateParam('query', e.target.value)}
                      placeholder="例如：立即沟通、打招呼、查看详情"
                    />
                  </div>
                  <button
                    type="button"
                    onClick={() => handlePreviewList(false)}
                    disabled={!!busyTool}
                    className="af-btn-secondary h-9 px-3 text-xs shrink-0"
                  >
                    {busyTool === 'listprev' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : '扫描'}
                  </button>
                </div>
                <label className="flex items-center gap-2 text-xs text-[#3f3f46]">
                  <input type="checkbox" checked={!!p.exact} onChange={(e) => updateParam('exact', e.target.checked)} />
                  精确匹配按钮文字
                </label>
              </div>
            )}

            {p.source_mode === 'image_items' && (
              <div className="space-y-2.5 p-3 rounded-xl bg-[#fafafa] border border-[#eceef2]">
                <div className="grid grid-cols-2 gap-2">
                  <button type="button" onClick={() => handleCropTemplate(true)} disabled={!!busyTool} className="af-btn-primary py-1.5 text-xs">
                    <Crop className="w-3.5 h-3.5" /> 框选卡片图标
                  </button>
                  <button type="button" onClick={() => handlePreviewList(false)} disabled={!!busyTool} className="af-btn-secondary py-1.5 text-xs">
                    测试命中数
                  </button>
                </div>
                <div>
                  <label className="af-label">卡片特征模板</label>
                  <SimpleSelect
                    className="text-xs"
                    value={p.template || ''}
                    onValueChange={(v) => updateParam('template', v)}
                    options={[
                      { value: '', label: '-- 请框选或选择模板 --' },
                      ...templates.map((t) => ({ value: t.filename, label: `${t.name} (${t.width}×${t.height})` })),
                    ]}
                  />
                </div>
                <div>
                  <label className="af-label">匹配相似度</label>
                  <input
                    type="number"
                    step="0.02"
                    min={0.5}
                    max={0.98}
                    className="af-input font-mono text-xs"
                    value={p.confidence ?? 0.82}
                    onChange={(e) => updateParam('confidence', Number(e.target.value))}
                  />
                </div>
              </div>
            )}

            {p.source_mode === 'grid_step' && (
              <div className="space-y-2.5 p-3 rounded-xl bg-[#fafafa] border border-[#eceef2]">
                <div className="grid grid-cols-2 gap-2">
                  <button type="button" onClick={() => handlePickPoint('grid_p1')} disabled={!!busyTool} className="af-btn-secondary py-1.5 text-xs">
                    <Crosshair className="w-3.5 h-3.5 text-[#2563eb]" /> 取第 1 张卡
                  </button>
                  <button type="button" onClick={() => handlePickPoint('grid_p2')} disabled={!!busyTool} className="af-btn-secondary py-1.5 text-xs">
                    <Crosshair className="w-3.5 h-3.5 text-[#16a34a]" /> 取第 2 张卡
                  </button>
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <div><label className="af-label">首卡 X</label><input type="number" className="af-input font-mono text-xs" value={p.start_x ?? 0} onChange={(e) => updateParam('start_x', Number(e.target.value))} /></div>
                  <div><label className="af-label">首卡 Y</label><input type="number" className="af-input font-mono text-xs" value={p.start_y ?? 0} onChange={(e) => updateParam('start_y', Number(e.target.value))} /></div>
                  <div><label className="af-label">步进 ΔX</label><input type="number" className="af-input font-mono text-xs" value={p.step_x ?? 0} onChange={(e) => updateParam('step_x', Number(e.target.value))} /></div>
                  <div><label className="af-label">步进 ΔY</label><input type="number" className="af-input font-mono text-xs" value={p.step_y ?? 90} onChange={(e) => updateParam('step_y', Number(e.target.value))} /></div>
                </div>
                <div>
                  <label className="af-label">每屏卡片数量（滚屏前）</label>
                  <input type="number" min={1} max={30} className="af-input font-mono text-xs" value={p.count ?? 6} onChange={(e) => updateParam('count', Number(e.target.value))} />
                </div>
              </div>
            )}

            {/* ④ 过滤条件 */}
            <div className="space-y-2 p-3 rounded-xl bg-[#fafafa] border border-[#eceef2]">
              <div className="flex items-center justify-between gap-2">
                <span className="text-[11px] font-semibold text-[#52525b]">④ 筛选项目</span>
                <Switch
                  checked={!!listFilter.enabled && listFilterConditions.length > 0}
                  onCheckedChange={(v) => {
                    if (v && listFilterConditions.length === 0) addListCondition()
                    else setListFilter({ enabled: v })
                  }}
                />
              </div>
              {listFilter.enabled && listFilterConditions.length > 0 ? (
                <>
                  <SimpleSelect
                    className="text-xs"
                    value={listFilter.logic === 'any' ? 'any' : 'all'}
                    onValueChange={(v) => setListFilter({ logic: v })}
                    options={[
                      { value: 'all', label: '全部条件都要满足（且）' },
                      { value: 'any', label: '满足任一条件即可（或）' },
                    ]}
                  />
                  <div className="space-y-1.5">
                    {listFilterConditions.map((c, idx) => (
                      <div key={idx} className="space-y-1">
                        <div className="flex items-start gap-1.5">
                          <div className="w-[40%]">
                            <SimpleSelect
                              className="text-xs"
                              value={c.field || 'text'}
                              onValueChange={(v) => updateListCondition(idx, { field: v })}
                              options={listFieldOptions}
                            />
                          </div>
                          <div className="w-[34%]">
                            <SimpleSelect
                              className="text-xs"
                              value={c.op || 'contains'}
                              onValueChange={(v) => updateListCondition(idx, { op: v })}
                              options={LIST_FILTER_OPS}
                            />
                          </div>
                          <button
                            type="button"
                            onClick={() => removeListCondition(idx)}
                            className="text-[#a1a1aa] hover:text-[#dc2626] px-1 pt-1.5"
                            title="删除条件"
                          >
                            <X className="w-3.5 h-3.5" />
                          </button>
                        </div>
                        {LIST_FILTER_NO_VALUE_OPS.includes(c.op || '') ? null : (
                          <input
                            className="af-input text-xs"
                            value={c.value ?? ''}
                            onChange={(e) => updateListCondition(idx, { value: e.target.value })}
                            placeholder="对比值，可写 {{变量}}；多词用逗号分隔"
                          />
                        )}
                        {String(c.field || '').startsWith('attr:') && (
                          <input
                            className="af-input font-mono text-xs"
                            value={String(c.field || '').slice(5)}
                            onChange={(e) => updateListCondition(idx, { field: `attr:${e.target.value}` })}
                            placeholder="属性名，如 data-status"
                          />
                        )}
                      </div>
                    ))}
                  </div>
                  <button type="button" onClick={addListCondition} className="af-btn-secondary w-full py-1.5 text-xs">
                    <Plus className="w-3.5 h-3.5" /> 添加条件
                  </button>
                </>
              ) : (
                <div className="text-[10.5px] text-[#71717a] leading-snug">
                  未筛选，将处理全部项目。
                </div>
              )}
            </div>

            {/* ⑤ 预览与高亮 */}
            <div className="space-y-2 p-3 rounded-xl bg-[#fafafa] border border-[#eceef2]">
              <div className="text-[11px] font-semibold text-[#52525b]">⑤ 预览结果</div>
              <div className="grid grid-cols-2 gap-2">
                <button
                  type="button"
                  onClick={() => handlePreviewList(false)}
                  disabled={!!busyTool}
                  className="af-btn-secondary py-1.5 text-xs"
                >
                  {busyTool === 'listprev' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Play className="w-3.5 h-3.5 text-[#16a34a]" />}
                  扫描命中数
                </button>
                <button
                  type="button"
                  onClick={() => handlePreviewList(true)}
                  disabled={!!busyTool}
                  className="af-btn-primary py-1.5 text-xs"
                >
                  {busyTool === 'listhl' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Crosshair className="w-3.5 h-3.5" />}
                  在目标窗口高亮
                </button>
              </div>
              <div className="text-[10.5px] text-[#71717a] leading-snug">
                高亮预览会直接打开目标窗口并标出：<span className="text-[#16a34a] font-medium">绿色 = 进入循环</span>
                {listFilter.enabled ? '，灰色 = 被条件过滤掉' : ''}。
              </div>
              {listPreview?.ok && (
                <div className="p-2 rounded-lg bg-white border border-[#eceef2] space-y-1">
                  <div className="text-[11px] text-[#27272a]">
                    共识别 <span className="font-semibold">{listPreview.count}</span> 项 · 进入循环{' '}
                    <span className="font-semibold text-[#16a34a]">{listPreview.pass_count ?? listPreview.count}</span> 项
                    {(listPreview.filtered_count ?? 0) > 0 && (
                      <>
                        {' '}· 被过滤 <span className="font-semibold text-[#71717a]">{listPreview.filtered_count}</span> 项
                      </>
                    )}
                  </div>
                  {Array.isArray(listPreview.items) &&
                    listPreview.items.filter((it: any) => !(it.text || it.name || it.href)).length > 0 && (
                      <div className="text-[10.5px] text-amber-700 bg-amber-50 border border-amber-200 rounded px-1.5 py-1 leading-snug">
                        其中 {listPreview.items.filter((it: any) => !(it.text || it.name || it.href)).length} 项无文本，
                        通常是表头 / 占位行 / 纯图标元素；请确认选择器是否命中了你真正要循环的对象。
                      </div>
                    )}
                  {Array.isArray(listPreview.items) && listPreview.items.length > 0 && (
                    <div className="max-h-32 overflow-auto space-y-0.5 pt-1 border-t border-[#f0f1f4]">
                      {listPreview.items.slice(0, 12).map((it: any, i: number) => (
                        <div
                          key={i}
                          className={`text-[10.5px] truncate ${it.pass === false ? 'text-[#a1a1aa] line-through' : 'text-[#3f3f46]'}`}
                        >
                          {it.pass === false ? '✕' : '✓'} #{i + 1} {it.text || it.name || it.href || '(无文本)'}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>

            {/* Shared List Region Clamp (for screen modes) */}
            {(p.source_mode || 'web_cards') !== 'web_cards' && (
              <div className="p-2.5 rounded-xl bg-[#fafafa] border border-[#eceef2] space-y-2">
                <div className="flex items-center justify-between">
                  <span className="text-[11px] font-medium text-[#52525b]">限定列表区域（避免误点导航栏）</span>
                  {p.region && (
                    <button type="button" onClick={() => updateParam('region', null)} className="text-[10.5px] text-[#71717a] hover:text-[#dc2626]">
                      清除区域
                    </button>
                  )}
                </div>
                <button type="button" onClick={() => handleCropTemplate(false)} disabled={!!busyTool} className="af-btn-secondary w-full text-xs">
                  <Crop className="w-3.5 h-3.5 text-[#d97706]" />
                  {p.region ? `重选列表区 (${p.region.left},${p.region.top} · ${p.region.width}×${p.region.height})` : '框选列表区域（推荐）'}
                </button>
              </div>
            )}

            {/* Safety & Anti-Duplicate Switches */}
            <details className="af-fold space-y-2">
              <summary>处理规则 · {p.max_items === 0 ? '最多 500 项' : '最多 ' + (p.max_items ?? 30) + ' 项'}</summary>
              <label className="flex items-center justify-between gap-2 p-2.5 rounded-xl bg-[#fafafa] border border-[#eceef2] text-xs text-[#27272a]">
                <span>先打开当前项</span>
                <Switch checked={p.click_before_children !== false} onCheckedChange={(v) => updateParam('click_before_children', v)} />
              </label>
              <label className="flex items-center justify-between gap-2 p-2.5 rounded-xl bg-[#fafafa] border border-[#eceef2] text-xs text-[#27272a]">
                <span>跳过已处理项</span>
                <Switch checked={p.dedupe !== false} onCheckedChange={(v) => updateParam('dedupe', v)} />
              </label>
              <label className="flex items-center justify-between gap-2 p-2.5 rounded-xl bg-[#fafafa] border border-[#eceef2] text-xs text-[#27272a]">
                <span>自动滚动加载</span>
                <Switch checked={p.auto_scroll !== false} onCheckedChange={(v) => updateParam('auto_scroll', v)} />
              </label>
              <label className="flex items-center justify-between gap-2 p-2.5 rounded-xl bg-[#fafafa] border border-[#eceef2] text-xs text-[#27272a]">
                <span>出错时跳过当前项</span>
                <Switch
                  checked={(p.on_item_error || 'continue_item') === 'continue_item'}
                  onCheckedChange={(v) => updateParam('on_item_error', v ? 'continue_item' : 'fail')}
                />
              </label>
              {p.click_before_children !== false && (
                <div className="space-y-2 rounded-xl border p-2.5">
                  {p.source_mode !== 'web_cards' && (
                    <label className="flex items-center justify-between gap-2 text-xs">
                      {tr('点开后智能等待', 'Wait until ready after opening')}
                      <Switch checked={p.after_click_mode === 'smart'} onCheckedChange={v => updateParam('after_click_mode', v ? 'smart' : 'fixed')}/>
                    </label>
                  )}
                  {p.source_mode !== 'web_cards' && p.after_click_mode === 'smart' ? readinessFields : (
                    <div>
                      <label className="af-label">点开后固定等待 (ms)</label>
                      <input type="number" min={0} className="af-input font-mono text-xs" value={p.after_click_wait_ms ?? 600} onChange={(e) => updateParam('after_click_wait_ms', Number(e.target.value))} />
                    </div>
                  )}
                </div>
              )}
              <div className="grid grid-cols-2 gap-2 pt-1">
                {p.source_mode !== 'grid_step' && <div>
                  <label className="af-label">等列表出现 (秒)</label>
                  <input type="number" min={0} max={30} step={0.5} className="af-input font-mono text-xs" value={p.initial_wait_sec ?? 3.5} onChange={e => updateParam('initial_wait_sec', Number(e.target.value))}/>
                </div>}
                {p.auto_scroll !== false && <div>
                  <label className="af-label">{p.source_mode === 'web_cards' ? '滚动后等待 (ms)' : '滚动超时 (ms)'}</label>
                  <input type="number" min={200} className="af-input font-mono text-xs" value={p.scroll_wait_ms ?? 900} onChange={e => updateParam('scroll_wait_ms', Number(e.target.value))}/>
                </div>}
                <div>
                  <label className="af-label">最多处理 (含失败)</label>
                  <input type="number" min={0} max={500} className="af-input font-mono text-xs" value={p.max_items ?? 30} onChange={(e) => updateParam('max_items', Number(e.target.value))} />
                </div>
                <div>
                  <label className="af-label">摘要变量名</label>
                  <input className="af-input font-mono text-xs" value={p.item_var ?? 'card_text'} onChange={(e) => updateParam('item_var', e.target.value)} />
                </div>
              </div>
            </details>
          </div>
        )}

        {step.type === 'loop' && (
          <div className="space-y-3">
            <div>
              <label className="af-label">循环方式</label>
              <SimpleSelect
                className="text-xs"
                value={p.loop_mode || 'times'}
                onValueChange={(v) => updateParam('loop_mode', v)}
                options={[
                  { value: 'data_pool', label: '遍历动态数据池（批量搜索/填表推荐）' },
                  { value: 'text_lines', label: '遍历多行文本清单（每行一条关键词）' },
                  { value: 'for_each', label: '遍历流程列表变量 (for_each)' },
                  { value: 'times', label: '固定重复次数' },
                  { value: 'while', label: '满足条件持续循环 (While)' },
                ]}
              />
            </div>

            {p.loop_mode === 'data_pool' ? (
              <div className="space-y-2.5 p-3 rounded-xl bg-[#fafafa] border border-[#eceef2]">
                <div>
                  <label className="af-label">选择动态数据池</label>
                  <SimpleSelect
                    className="text-xs"
                    value={p.pool_name || ''}
                    onValueChange={(v) => updateParam('pool_name', v)}
                    options={[
                      { value: '', label: '-- 请选择数据池 --' },
                      ...pools.map((pl) => ({
                        value: pl.name,
                        label: `${pl.name} (余 ${pl.available_count} 条)`,
                      })),
                    ]}
                  />
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label className="af-label">当前行变量名</label>
                    <input className="af-input font-mono text-xs" value={p.item_var ?? 'row'} onChange={(e) => updateParam('item_var', e.target.value)} />
                  </div>
                  <div>
                    <label className="af-label">最大循环次数 (0=不限)</label>
                    <input type="number" min={0} max={500} className="af-input font-mono text-xs" value={p.max_items ?? 50} onChange={(e) => updateParam('max_items', Number(e.target.value))} />
                  </div>
                </div>
                <div className="text-[11px] text-[#52525b] bg-white p-2 rounded-lg border border-[#eceef2]">
                  本轮数据 <code className="text-blue-700">{'{{' + (p.item_var || 'row') + '}}'}</code>，子步骤可直接引用。
                </div>
              </div>
            ) : p.loop_mode === 'text_lines' ? (
              <div className="space-y-2.5 p-3 rounded-xl bg-[#fafafa] border border-[#eceef2]">
                <div>
                  <label className="af-label">待遍历清单（每行一项）</label>
                  <textarea rows={4} className="af-input font-mono text-xs" value={p.items_text ?? ''} onChange={(e) => updateParam('items_text', e.target.value)} placeholder={'关键词1\n关键词2\n关键词3'} />
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label className="af-label">当前项变量名</label>
                    <input className="af-input font-mono text-xs" value={p.item_var ?? 'kw'} onChange={(e) => updateParam('item_var', e.target.value)} />
                  </div>
                  <div>
                    <label className="af-label">最大循环次数</label>
                    <input type="number" min={0} max={500} className="af-input font-mono text-xs" value={p.max_items ?? 50} onChange={(e) => updateParam('max_items', Number(e.target.value))} />
                  </div>
                </div>
              </div>
            ) : p.loop_mode === 'for_each' ? (
              <div className="grid grid-cols-3 gap-2">
                <div><label className="af-label">列表变量</label><input className="af-input font-mono text-xs" value={p.items ?? ''} onChange={(e) => updateParam('items', e.target.value)} /></div>
                <div><label className="af-label">项变量名</label><input className="af-input font-mono text-xs" value={p.item_var ?? 'item'} onChange={(e) => updateParam('item_var', e.target.value)} /></div>
                <div><label className="af-label">上限次数</label><input type="number" min={0} max={500} className="af-input font-mono text-xs" value={p.max_items ?? 50} onChange={(e) => updateParam('max_items', Number(e.target.value))} /></div>
              </div>
            ) : p.loop_mode === 'while' ? (
              <div className="space-y-2.5">
                <div><label className="af-label">While 条件表达式</label><input className="af-input font-mono text-xs" value={p.expression ?? ''} onChange={(e) => updateParam('expression', e.target.value)} placeholder="ctx.check_screen_text('下一页')" /></div>
                <div><label className="af-label">最大循环保护次数</label><input type="number" min={1} max={500} className="af-input font-mono text-xs" value={p.max_items ?? p.max_iterations ?? 50} onChange={(e) => updateParams({ max_items: Number(e.target.value), max_iterations: Number(e.target.value) })} /></div>
              </div>
            ) : (
              <div><label className="af-label">重复次数</label><input type="number" min={1} max={500} className="af-input font-mono" value={p.times ?? 3} onChange={(e) => updateParam('times', Number(e.target.value))} /></div>
            )}

            <label className="flex items-center justify-between gap-2 p-2.5 rounded-xl bg-[#fafafa] border border-[#eceef2] text-xs text-[#27272a]">
              <span>单轮出错时跳过并继续下一轮</span>
              <Switch
                checked={(p.on_item_error || 'continue_item') === 'continue_item'}
                onCheckedChange={(v) => updateParam('on_item_error', v ? 'continue_item' : 'fail')}
              />
            </label>
          </div>
        )}

        {step.type === 'loop_control' && (
          <div className="space-y-3 p-3.5 rounded-2xl bg-[#f8fafd] border border-[#e4e4e7]">
            <label className="af-label">循环控制动作（作用于当前最近一层循环）</label>
            <SimpleSelect
              className="text-xs"
              value={p.action || 'continue'}
              onValueChange={(v) => updateParam('action', v)}
              options={[
                { value: 'continue', label: '⏭ 跳过本轮剩余步骤，继续下一项 (continue)' },
                { value: 'break', label: '⏹ 提前结束并跳出当前循环 (break)' },
              ]}
            />
          </div>
        )}

        {step.type === 'http_request' && (
          <div className="space-y-3">
            <div className="grid grid-cols-3 gap-2">
              <SimpleSelect
                className="font-mono text-xs"
                value={p.method || 'GET'}
                onValueChange={(v) => updateParam('method', v)}
                options={[
                  { value: 'GET', label: 'GET' },
                  { value: 'POST', label: 'POST' },
                  { value: 'PUT', label: 'PUT' },
                  { value: 'DELETE', label: 'DELETE' },
                ]}
              />
              <input className="af-input col-span-2 font-mono text-xs" value={p.url ?? ''} onChange={(e) => updateParam('url', e.target.value)} />
            </div>
            <div><label className="af-label">Headers JSON</label><textarea rows={2} className="af-input font-mono text-xs" value={typeof p.headers === 'string' ? p.headers : JSON.stringify(p.headers || {})} onChange={(e) => updateParam('headers', e.target.value)} /></div>
            <div><label className="af-label">Body JSON</label><textarea rows={3} className="af-input font-mono text-xs" value={typeof p.body === 'string' ? p.body : JSON.stringify(p.body || '')} onChange={(e) => updateParam('body', e.target.value)} /></div>
            <div><label className="af-label">响应存入变量</label><input className="af-input font-mono" value={p.save_to ?? 'http_resp'} onChange={(e) => updateParam('save_to', e.target.value)} /></div>
          </div>
        )}

        {step.type === 'call_workflow' && (
          <div className="space-y-3">
            <div>
              <label className="af-label">子流程</label>
              <SimpleSelect
                className="text-xs"
                value={p.workflow_id || ''}
                onValueChange={(v) => updateParam('workflow_id', v)}
                options={[
                  { value: '', label: '-- 选择 --' },
                  ...allWorkflows.filter((w) => w.id !== workflow.id).map((w) => ({ value: w.id, label: w.name })),
                ]}
              />
              <div className="flex gap-2 mt-2">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  className="flex-1 text-xs"
                  disabled={!subWorkflowId || !onOpenSubWorkflow}
                  onClick={() => onOpenSubWorkflow?.(subWorkflowId)}
                >
                  <ArrowUpRight className="w-3.5 h-3.5" /> 进入子流程编排
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  className="flex-1 text-xs"
                  disabled={!onCreateSubWorkflow}
                  onClick={() => onCreateSubWorkflow?.(step.id)}
                >
                  <Plus className="w-3.5 h-3.5" /> 新建组件并绑定
                </Button>
              </div>
            </div>

            {subWorkflow && subInputs.length > 0 && (
              <div className="space-y-2">
                <div className="text-[11px] text-[#64748b] leading-relaxed">
                  该子流程已声明输入契约：<b>只接收下列参数</b>，与父流程变量彻底隔离。子流程内用{' '}
                  <code className="font-mono">{'{{in.参数名}}'}</code> 读取。
                </div>
                {subInputs.map((inp) => {
                  const val = subArgs[inp.key]
                  const isTpl = typeof val === 'string' && val.includes('{{')
                  const missing = inp.required && (val === undefined || val === null || String(val).trim() === '')
                  const shown = val === undefined || val === null ? '' : typeof val === 'object' ? JSON.stringify(val) : String(val)
                  const defaultText =
                    inp.default !== undefined && inp.default !== null
                      ? `默认 ${typeof inp.default === 'object' ? JSON.stringify(inp.default) : String(inp.default)}`
                      : inp.required
                        ? '必填'
                        : '留空则不传'
                  return (
                    <div key={inp.key} className="space-y-1">
                      <label className="af-label flex items-center gap-1">
                        <span className="font-mono">{inp.key}</span>
                        {inp.required && <span className="text-rose-500">*</span>}
                        <span className="text-[10px] text-[#94a3b8]">{SUB_INPUT_TYPE_LABELS[inp.type] || '任意'}</span>
                      </label>
                      {inp.type === 'boolean' && !isTpl ? (
                        <SimpleSelect
                          className="text-xs"
                          value={val === undefined || val === null ? '' : String(Boolean(val))}
                          onValueChange={(v) => setSubArg(inp.key, v === '' ? '' : v === 'true')}
                          options={[
                            { value: '', label: `未设置（${defaultText}）` },
                            { value: 'true', label: '是 (true)' },
                            { value: 'false', label: '否 (false)' },
                          ]}
                        />
                      ) : (
                        <input
                          className={cn('af-input font-mono text-xs', missing && 'border-rose-400')}
                          value={shown}
                          placeholder={defaultText}
                          onChange={(e) => setSubArg(inp.key, e.target.value)}
                        />
                      )}
                      {inp.desc && <div className="text-[10.5px] text-[#94a3b8]">{inp.desc}</div>}
                    </div>
                  )
                })}
                {extraArgKeys.length > 0 && (
                  <div className="text-[11px] text-amber-700 bg-amber-50 border border-amber-200 rounded-lg px-2 py-1.5">
                    子流程未声明这些参数，运行时会被忽略：{extraArgKeys.join('、')}
                    <button
                      type="button"
                      className="ml-2 underline"
                      onClick={() => updateParam('variables', JSON.stringify(omitKeys(subArgs, extraArgKeys), null, 2))}
                    >
                      移除
                    </button>
                  </div>
                )}
              </div>
            )}

            {subWorkflow && subInputs.length === 0 && (
              <div className="text-[11px] text-amber-700 bg-amber-50 border border-amber-200 rounded-lg px-2 py-1.5 leading-relaxed">
                未指定输入，将继承父流程的全部变量。
              </div>
            )}

            {(subInputs.length === 0 || subArgsRaw) && (
              <div>
                <label className="af-label">传参 JSON</label>
                <textarea
                  rows={3}
                  className="af-input font-mono text-xs"
                  value={typeof p.variables === 'string' ? p.variables : JSON.stringify(p.variables || {}, null, 2)}
                  onChange={(e) => updateParam('variables', e.target.value)}
                />
              </div>
            )}
            {subInputs.length > 0 && (
              <button type="button" className="text-[11px] text-[#64748b] underline" onClick={() => setSubArgsRaw(!subArgsRaw)}>
                {subArgsRaw ? '收起原始 JSON' : '编辑原始 JSON（高级）'}
              </button>
            )}

            <div>
              <label className="af-label">返回值存入变量（可选）</label>
              <input
                className="af-input font-mono text-xs"
                value={p.save_to ?? ''}
                placeholder="留空则按契约平铺回当前流程"
                onChange={(e) => updateParam('save_to', e.target.value)}
              />
              {subOutputs.length > 0 && (
                <div className="text-[10.5px] text-[#94a3b8] mt-1">
                  返回变量 · {subOutputs.map((o) => o.key).join('、')}
                </div>
              )}
            </div>

            {subWorkflowId && (
              <div className="space-y-2 pt-2 border-t border-[#f0f1f5]">
                <label className="af-label">传参预设（多个主流程复用同一份参数）</label>
                {subPresets.length > 0 && (
                  <SimpleSelect
                    className="text-xs"
                    value=""
                    onValueChange={(v) => applySubPreset(v)}
                    options={[{ value: '', label: '-- 选择预设以应用 --' }, ...subPresets.map((x) => ({ value: x.id, label: x.name }))]}
                  />
                )}
                <div className="flex items-center gap-2">
                  <input
                    className="af-input text-xs flex-1"
                    placeholder="把当前传参存为预设，填写名称"
                    value={subPresetName}
                    onChange={(e) => setSubPresetName(e.target.value)}
                  />
                  <Button variant="outline" size="sm" onClick={saveSubPreset}>
                    保存预设
                  </Button>
                </div>
                {subPresets.length > 0 && (
                  <div className="flex flex-wrap gap-1">
                    {subPresets.map((x) => (
                      <span key={x.id} className="inline-flex items-center gap-1 text-[10.5px] px-1.5 py-0.5 rounded bg-[#f1f5f9] text-[#475569]">
                        {x.name}
                        <button type="button" className="text-rose-500" onClick={() => removeSubPreset(x.id)}>
                          ×
                        </button>
                      </span>
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>
        )}

        {step.type === 'log_message' && (
          <div className="space-y-2">
            <div><label className="af-label">{tr('日志内容', 'Log message')}</label><input className="af-input" value={p.message ?? ''} onChange={(e) => updateParam('message', e.target.value)} /></div>
            <div>
              <label className="af-label">级别</label>
              <SimpleSelect
                className="text-xs"
                value={p.level || 'info'}
                onValueChange={(v) => updateParam('level', v)}
                options={[
                  { value: 'info', label: 'Info' },
                  { value: 'success', label: 'Success' },
                  { value: 'warn', label: 'Warning' },
                ]}
              />
            </div>
          </div>
        )}

        {step.type === 'python_script' && (
          <div>
            <label className="af-label">嵌入式 Python 代码</label>
            <div className="border border-slate-200 rounded-xl overflow-hidden h-64">
              <Editor height="100%" defaultLanguage="python" theme="light" value={p.code ?? ''} onChange={(v) => updateParam('code', v || '')} options={{ minimap: { enabled: false }, fontSize: 12, tabSize: 4, scrollBeyondLastLine: false, automaticLayout: true }} />
            </div>
          </div>
        )}

        {(step.type === 'ai_ask' || step.type === 'ai_vision') && (
          <div className="space-y-3">
            <div><label className="af-label">AI Prompt</label><textarea rows={4} className="af-input text-xs" value={p.prompt ?? ''} onChange={(e) => updateParam('prompt', e.target.value)} /></div>
            {step.type === 'ai_ask' ? (
              <label className="flex items-center gap-2 text-xs text-[#3f3f46]"><input type="checkbox" checked={!!p.expect_json} onChange={(e) => updateParam('expect_json', e.target.checked)} /> 结构化 JSON</label>
            ) : (
              <>
                {renderWindowPicker('window_title', '截图范围窗口')}
                <label className="flex items-center gap-2 text-xs text-[#3f3f46]"><input type="checkbox" checked={!!p.auto_click} onChange={(e) => updateParam('auto_click', e.target.checked)} /> 识别到坐标后自动点击</label>
              </>
            )}
            <div><label className="af-label">存入变量</label><input className="af-input font-mono" value={p.save_to ?? (step.type === 'ai_ask' ? 'ai_reply' : 'ai_pos')} onChange={(e) => updateParam('save_to', e.target.value)} /></div>
          </div>
        )}

        <details className="af-fold">
          <summary>{tr('名称与备注', 'Name and notes')}{step.comment && ' · 已备注'}</summary>
          <input aria-label="步骤名称" className="af-input mb-2" value={step.name} onChange={e => onChange({...step, name:e.target.value})} />
          <textarea aria-label="备注" rows={2} className="af-input text-xs" placeholder="备注（选填）" value={step.comment || ''} onChange={e => onChange({...step, comment:e.target.value})}/>
        </details>
        {def?.desc && <details className="af-fold"><summary>{tr('如何使用', 'How it works')}</summary><p className="text-xs leading-relaxed">{def.desc}</p></details>}

        {/* Advanced Delay / Retry / Error Handling */}
        <div className="pt-3 border-t border-[#f0f1f4]">
          <button type="button" onClick={() => setShowAdvanced(!showAdvanced)} className="text-xs text-[#71717a] hover:text-[#1d4ed8] flex items-center gap-1.5 transition">
            <Sliders className="w-3.5 h-3.5" /> {showAdvanced ? tr('收起执行设置', 'Hide advanced settings') : tr('停顿、重试与容错', 'Delays, retries and errors')}{!showAdvanced && step.delay_before_ms > 0 && ' · 等待 ' + step.delay_before_ms + ' ms'}
          </button>
          {showAdvanced && (
            <div className="mt-3 space-y-2.5 p-3 rounded-xl bg-[#fafafa] border border-[#eceef2]">
              <div className="grid grid-cols-2 gap-2">
                <div><label className="af-label">执行前停顿(ms)</label><input type="number" className="af-input font-mono text-xs" value={step.delay_before_ms} onChange={(e) => onChange({ ...step, delay_before_ms: Number(e.target.value) })} /></div>
                <div><label className="af-label">失败重试次数</label><input type="number" min={0} max={20} className="af-input font-mono text-xs" value={step.retry_count} onChange={(e) => onChange({ ...step, retry_count: Number(e.target.value) })} /></div>
              </div>
              <div>
                <label className="af-label">出错时策略</label>
                <SimpleSelect
                  className="text-xs"
                  value={step.on_error}
                  onValueChange={(v) => onChange({ ...step, on_error: v as any })}
                  options={[
                    { value: 'fail', label: '终止或调试暂停' },
                    { value: 'continue', label: '忽略错误继续' },
                    { value: 'skip_remaining', label: '优雅结束本轮' },
                  ]}
                />
              </div>
            </div>
          )}
        </div>

        {testResult && (
          <div className={`p-3 rounded-xl border text-xs ${testResult.ok ? 'bg-[#e6f4ea] border-[#a8dab5] text-[#137333]' : 'bg-[#fce8e6] border-[#f6aea9] text-[#c5221f]'}`}>
            <div className="flex items-center gap-1.5 font-semibold mb-1">
              {testResult.ok ? <CheckCircle2 className="w-4 h-4 text-[#1e8e3e]" /> : <XCircle className="w-4 h-4 text-[#d93025]" />}
              {testResult.ok ? `单步试跑通过 (${testResult.duration_ms}ms)` : `单步试跑失败 (${testResult.duration_ms}ms)`}
            </div>
            <pre className="font-mono text-[11px] whitespace-pre-wrap break-all max-h-36 overflow-y-auto opacity-90">
              {testResult.ok ? JSON.stringify(testResult.result, null, 2) : testResult.error}
            </pre>
          </div>
        )}
      </div>
    </div>
  )
}
