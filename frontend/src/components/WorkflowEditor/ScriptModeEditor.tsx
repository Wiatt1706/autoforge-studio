import React, { useEffect, useMemo, useRef, useState } from 'react'
import Editor, { Monaco } from '@monaco-editor/react'
import {
  AlertTriangle,
  BookOpen,
  CheckCircle2,
  ChevronRight,
  Crop,
  Crosshair,
  Database,
  Globe,
  ListTree,
  Loader2,
  RefreshCw,
  SlidersHorizontal,
  Smartphone,
  Sparkles,
} from 'lucide-react'
import { api } from '../../api/client'
import type { StepExecState, WorkflowStep } from '../../types'
import { Popover, PopoverContent, PopoverTrigger } from '../ui/popover'
import { getStepVisualMeta } from '../ui/BrandIcons'
import { getStepAccent } from './stepRegistry'
import {
  findStepAtCodeLine,
  findStepBreadcrumb,
  parseCodeStepRanges,
  type CodeStepRange,
} from './stepTree'
import { cn } from '../../lib/utils'

interface Props {
  code: string
  cdpUrl: string
  steps?: WorkflowStep[]
  stepCount?: number
  selectedStepId?: string | null
  hoveredStepId?: string | null
  activeRunningStepId?: string | null
  followRun?: boolean
  stepStates?: Record<string, StepExecState>
  focusStepTick?: number
  compactToolbar?: boolean
  syncError?: string | null
  syncing?: boolean
  onChange: (code: string) => void
  onSyncNow?: () => void
  /** 点击代码行号旁的断点槽 → 与步骤流同一份断点数据双向同步 */
  onToggleBreakpoint?: (stepId: string) => void
  /** 光标移入某一步骤代码块时通知步骤流联动高亮/选中 */
  onCursorStepChange?: (stepId: string | null) => void
  /** 鼠标悬浮某一步骤代码块时通知分屏步骤流轻高亮 */
  onHoverStepChange?: (stepId: string | null) => void
  /** 从代码视图一键打开该步骤的可视化属性面板 */
  onInspectStep?: (stepId: string) => void
  onNotify: (msg: string, level?: 'info' | 'success' | 'warn' | 'error') => void
}

const CTX_COMPLETIONS = [
  { label: 'ctx.mouse.click', insertText: 'ctx.mouse.click(${1:x}, ${2:y}, button="left", clicks=1)', detail: '拟真贝塞尔移动并点击坐标' },
  { label: 'ctx.mouse.move', insertText: 'ctx.mouse.move(${1:x}, ${2:y})', detail: '拟真移动鼠标' },
  { label: 'ctx.mouse.drag', insertText: 'ctx.mouse.drag(${1:x1}, ${2:y1}, ${3:x2}, ${4:y2})', detail: '平滑拖拽' },
  { label: 'ctx.mouse.scroll', insertText: 'ctx.mouse.scroll(${1:-5})', detail: '鼠标滚轮滚动' },
  { label: 'ctx.keyboard.hotkey', insertText: 'ctx.keyboard.hotkey("${1:ctrl+v}")', detail: '组合键' },
  { label: 'ctx.keyboard.press', insertText: 'ctx.keyboard.press("${1:enter}")', detail: '单键按下' },
  { label: 'ctx.input.type', insertText: 'ctx.input.type("${1:中文内容}", mode="human_unicode", clear_before=True, press_enter=True)', detail: '防输入法乱码智能输入' },
  { label: 'ctx.input.paste', insertText: 'ctx.input.paste("${1:大段文本}")', detail: '剪贴板瞬时粘贴（自动还原原剪贴板）' },
  { label: 'ctx.window.activate', insertText: 'ctx.window.activate(title="${1:窗口标题}", timeout=5)', detail: '激活并置顶桌面窗口' },
  { label: 'ctx.window.list_windows', insertText: 'ctx.window.list_windows()', detail: '列出所有可见桌面窗口' },
  { label: 'ctx.uia.click_control', insertText: 'ctx.uia.click_control(window_title="${1:窗口}", control_name="${2:确定}")', detail: '点击 Windows UIA 控件' },
  { label: 'ctx.uia.set_text', insertText: 'ctx.uia.set_text("${1:文本}", window_title="${2:窗口}", control_type="EditControl")', detail: '向桌面控件直接写入文本' },
  { label: 'ctx.vision.click_image', insertText: 'ctx.vision.click_image("${1:template.png}", timeout_sec=8, confidence=0.82)', detail: 'OpenCV 屏幕找图并点击' },
  { label: 'ctx.ocr.click_text', insertText: 'ctx.ocr.click_text("${1:确定}", timeout=8)', detail: 'RapidOCR 屏幕找字并点击' },
  { label: 'ctx.ocr.scan_screen', insertText: 'ctx.ocr.scan_screen()', detail: 'OCR 扫描屏幕全部文字与坐标' },
  { label: 'ctx.web.connect', insertText: 'ctx.web.connect(mode="${1:cdp}", cdp_url="http://127.0.0.1:9222")', detail: '接管本机 Chrome 或启动独立浏览器' },
  { label: 'ctx.web.goto', insertText: 'ctx.web.goto("${1:https://}")', detail: '网页跳转' },
  { label: 'ctx.web.click', insertText: 'ctx.web.click("${1:#btn}")', detail: '点击网页选择器' },
  { label: 'ctx.web.input_text', insertText: 'ctx.web.input_text("${1:#input}", "${2:内容}", input_mode="fill", press_enter=True)', detail: '网页输入框控制' },
  { label: 'ctx.web.eval_js', insertText: 'ctx.web.eval_js("${1:document.title}")', detail: '在真实网页执行 JS' },
  { label: 'ctx.approval.request', insertText: 'apr = ctx.approval.request(title="${1:请识别验证码}", prompt="${2:请输入图中验证码}", approval_type="text_input", capture_mode="full_screen")', detail: '截屏推送手机客户端人工处理并挂起等待回传' },
  { label: 'ctx.pool.pop', insertText: 'item = ctx.pool.pop("${1:示例_待处理任务队列}")', detail: '从消费型/循环数据池取出下一条配置（用完即消）' },
  { label: 'ctx.pool.push', insertText: 'ctx.pool.push("${1:示例_待处理任务队列}", ${2:"新条目"})', detail: '向数据池追加条目' },
  { label: 'ctx.pool.remaining', insertText: 'ctx.pool.remaining("${1:示例_待处理任务队列}")', detail: '查询数据池剩余可用条数' },
  { label: 'ctx.ai.ask', insertText: 'ctx.ai.ask("${1:分析内容}", expect_json=True)', detail: 'AI 大模型文本决策' },
  { label: 'ctx.ai.see', insertText: 'ctx.ai.see("${1:找到登录按钮坐标}")', detail: 'AI 截屏视觉识图定位' },
  { label: 'ctx.http.post', insertText: 'ctx.http.post("${1:https://webhook}", json_body={"msg": "完成"})', detail: 'HTTP POST 推送通知' },
  { label: 'ctx.sleep', insertText: 'ctx.sleep(${1:1.0})', detail: '可中断等待（秒）' },
  { label: 'ctx.log', insertText: 'ctx.log("${1:消息}")', detail: '输出实时运行日志' },
]

let completionRegistered = false
let themeRegistered = false

export const ScriptModeEditor: React.FC<Props> = ({
  code,
  cdpUrl,
  steps = [],
  stepCount = 0,
  selectedStepId = null,
  hoveredStepId = null,
  activeRunningStepId = null,
  followRun = true,
  stepStates = {},
  focusStepTick = 0,
  compactToolbar = false,
  syncError,
  syncing,
  onChange,
  onSyncNow,
  onToggleBreakpoint,
  onCursorStepChange,
  onHoverStepChange,
  onInspectStep,
  onNotify,
}) => {
  const editorRef = useRef<any>(null)
  const decoRef = useRef<string[]>([])
  const suppressCursorEmitRef = useRef<number>(0)
  const [editorReady, setEditorReady] = useState(false)
  const [busy, setBusy] = useState('')
  const [showDocs, setShowDocs] = useState(false)
  const [outlineOpen, setOutlineOpen] = useState(false)

  const stepRanges = useMemo(() => parseCodeStepRanges(code), [code])
  const orderedRanges = useMemo(
    () => Array.from(stepRanges.values()).sort((a, b) => a.headerLine - b.headerLine),
    [stepRanges]
  )

  // Always keep latest refs for Monaco event listeners registered once in onMount
  const rangesRef = useRef<Map<string, CodeStepRange>>(stepRanges)
  rangesRef.current = stepRanges
  const cbRef = useRef({ onToggleBreakpoint, onCursorStepChange, onHoverStepChange })
  cbRef.current = { onToggleBreakpoint, onCursorStepChange, onHoverStepChange }

  const activeStepRange = selectedStepId ? stepRanges.get(selectedStepId) || null : null
  const activeBreadcrumb = useMemo(
    () => (selectedStepId && steps.length ? findStepBreadcrumb(steps, selectedStepId) : null),
    [steps, selectedStepId]
  )

  /**
   * Synchronize rich Monaco decorations:
   * - Step header dividers (`# [N] ... @af:step_id`)
   * - Breakpoint ruby dots in glyph margin
   * - Active selected step block highlight (linked from Steps Flow or cursor!)
   * - Hovered step block soft glow (linked from hovering cards in Split view!)
   * - Live running / paused / error step highlights during execution
   */
  useEffect(() => {
    const ed = editorRef.current
    if (!ed || !editorReady) return
    const decos: any[] = []

    for (const r of orderedRanges) {
      // Header comment subtle tint
      decos.push({
        range: { startLineNumber: r.headerLine, startColumn: 1, endLineNumber: r.headerLine, endColumn: 1 },
        options: {
          className: 'af-code-step-header',
          isWholeLine: true,
        },
      })

      // Breakpoint glyph margin dot
      if (r.hasBreakpoint) {
        decos.push({
          range: { startLineNumber: r.headerLine, startColumn: 1, endLineNumber: r.headerLine, endColumn: 1 },
          options: {
            glyphMarginClassName: 'af-code-bp',
            glyphMarginHoverMessage: { value: '断点：运行到该步骤前暂停（点击取消）' },
          },
        })
      }

      // Live Execution Status Highlight
      const st = stepStates[r.stepId]
      const isRunning = activeRunningStepId === r.stepId || st?.status === 'running'
      if (isRunning) {
        decos.push({
          range: { startLineNumber: r.startLine, startColumn: 1, endLineNumber: r.endLine, endColumn: 1 },
          options: {
            className: 'af-code-step-running',
            linesDecorationsClassName: 'af-code-gutter-running',
            isWholeLine: true,
          },
        })
      } else if (st?.status === 'error' || st?.status === 'error_paused') {
        decos.push({
          range: { startLineNumber: r.startLine, startColumn: 1, endLineNumber: r.endLine, endColumn: 1 },
          options: {
            className: 'af-code-step-error',
            linesDecorationsClassName: 'af-code-gutter-error',
            isWholeLine: true,
          },
        })
      } else if (st?.status === 'paused') {
        decos.push({
          range: { startLineNumber: r.startLine, startColumn: 1, endLineNumber: r.endLine, endColumn: 1 },
          options: {
            className: 'af-code-step-paused',
            linesDecorationsClassName: 'af-code-gutter-paused',
            isWholeLine: true,
          },
        })
      } else if (selectedStepId === r.stepId) {
        // Selected step block highlight
        decos.push({
          range: { startLineNumber: r.startLine, startColumn: 1, endLineNumber: r.endLine, endColumn: 1 },
          options: {
            className: 'af-code-step-selected',
            linesDecorationsClassName: 'af-code-gutter-selected',
            isWholeLine: true,
          },
        })
      } else if (hoveredStepId === r.stepId) {
        // Soft hover-linked glow from Steps Flow
        decos.push({
          range: { startLineNumber: r.startLine, startColumn: 1, endLineNumber: r.endLine, endColumn: 1 },
          options: {
            className: 'af-code-step-hovered',
            linesDecorationsClassName: 'af-code-gutter-hovered',
            isWholeLine: true,
          },
        })
      }
    }

    decoRef.current = ed.deltaDecorations(decoRef.current, decos)
  }, [orderedRanges, selectedStepId, hoveredStepId, activeRunningStepId, stepStates, editorReady])

  /** Smoothly scroll Monaco to the selected step when triggered by clicking a card or outline item */
  const revealStepInEditor = (stepId: string, focusEditor = false) => {
    const ed = editorRef.current
    if (!ed) return
    const r = rangesRef.current.get(stepId)
    if (!r) return
    suppressCursorEmitRef.current = Date.now() + 350
    ed.revealLineInCenterIfOutsideViewport(r.headerLine, 0)
    // Position cursor on the first executable line (or header if single-line)
    const targetLine = r.endLine > r.headerLine ? r.headerLine + 1 : r.headerLine
    ed.setPosition({ lineNumber: targetLine, column: r.indent + 1 })
    if (focusEditor) ed.focus()
  }

  useEffect(() => {
    if (!editorReady || !selectedStepId || focusStepTick === 0) return
    revealStepInEditor(selectedStepId, false)
  }, [selectedStepId, focusStepTick, editorReady])

  // Auto-reveal running step in Code / Split view
  useEffect(() => {
    if (!followRun || !editorReady || !activeRunningStepId) return
    const ed = editorRef.current
    const r = rangesRef.current.get(activeRunningStepId)
    if (ed && r) {
      ed.revealLineInCenterIfOutsideViewport(r.headerLine, 0)
    }
  }, [activeRunningStepId, editorReady, followRun])

  const handleBeforeMount = (monaco: Monaco) => {
    if (!themeRegistered) {
      themeRegistered = true
      monaco.editor.defineTheme('autoforge-light', {
        base: 'vs',
        inherit: true,
        rules: [
          { token: 'comment', foreground: '64748b', fontStyle: 'italic' },
          { token: 'keyword', foreground: '6d28d9', fontStyle: 'bold' },
          { token: 'string', foreground: '047857' },
          { token: 'number', foreground: 'd97706' },
          { token: 'identifier', foreground: '1e293b' },
        ],
        colors: {
          'editor.background': '#ffffff',
          'editor.foreground': '#18181b',
          'editor.lineHighlightBackground': '#f8faff',
          'editor.lineHighlightBorder': '#eef2ff',
          'editorLineNumber.foreground': '#94a3b8',
          'editorLineNumber.activeForeground': '#2563eb',
          'editorGutter.background': '#fafbfd',
          'editor.selectionBackground': '#dbeafe',
          'editor.inactiveSelectionBackground': '#eff6ff',
          'editorIndentGuide.background1': '#eef0f6',
          'editorIndentGuide.activeBackground1': '#cbd5e1',
          'editorCursor.foreground': '#2563eb',
        },
      })
    }

    if (!completionRegistered) {
      completionRegistered = true
      monaco.languages.registerCompletionItemProvider('python', {
        triggerCharacters: ['.'],
        provideCompletionItems: (model: any, position: any) => {
          const word = model.getWordUntilPosition(position)
          const range = {
            startLineNumber: position.lineNumber,
            endLineNumber: position.lineNumber,
            startColumn: word.startColumn,
            endColumn: word.endColumn,
          }
          return {
            suggestions: CTX_COMPLETIONS.map((item) => ({
              label: item.label,
              kind: monaco.languages.CompletionItemKind.Method,
              insertText: item.insertText,
              insertTextRules: monaco.languages.CompletionItemInsertTextRule.InsertAsSnippet,
              detail: item.detail,
              range,
            })),
          }
        },
      })
    }
  }

  const insertAtCursor = (snippet: string) => {
    const ed = editorRef.current
    if (!ed) {
      onChange((code ? code + '\n' : '') + snippet)
      return
    }
    const sel = ed.getSelection()
    ed.executeEdits('autoforge', [{ range: sel, text: snippet + '\n', forceMoveMarkers: true }])
    ed.focus()
  }

  const pickPointToCode = async () => {
    setBusy('pick')
    onNotify('请左键点击屏幕任意位置，自动生成点击代码', 'info')
    try {
      const res = await api.pickPoint()
      if (!res.cancelled) {
        const comment = res.window?.title ? `  # ${res.window.title.slice(0, 24)}` : ''
        insertAtCursor(`ctx.mouse.click(${res.x}, ${res.y})${comment}`)
        onNotify(`已插入点击代码 (${res.x}, ${res.y})`, 'success')
      }
    } catch (e: any) {
      onNotify(e.message, 'error')
    } finally {
      setBusy('')
    }
  }

  const cropToCode = async () => {
    setBusy('crop')
    onNotify('请框选屏幕上的目标按钮/图标，自动生成找图点击代码', 'info')
    try {
      const res = await api.cropRegion(true, '')
      if (!res.cancelled && res.filename) {
        insertAtCursor(`ctx.vision.click_image(${JSON.stringify(res.filename)}, timeout_sec=8, confidence=0.82)`)
        onNotify(`已保存模板并插入找图代码: ${res.filename}`, 'success')
      }
    } catch (e: any) {
      onNotify(e.message, 'error')
    } finally {
      setBusy('')
    }
  }

  const webPickToCode = async () => {
    setBusy('web')
    onNotify('请在 CDP 浏览器页面中点击元素，自动生成网页操作代码', 'info')
    try {
      const res = await api.pickWebElement(cdpUrl || 'http://127.0.0.1:9222')
      if (!res.cancelled && res.selector) {
        const isInput = ['input', 'textarea'].includes(res.tag)
        if (isInput) {
          insertAtCursor(`ctx.web.input_text(${JSON.stringify(res.selector)}, "要输入的内容", input_mode="fill", press_enter=True)`)
        } else {
          insertAtCursor(`ctx.web.click(${JSON.stringify(res.selector)})`)
        }
        onNotify(`已插入网页选择器代码: ${res.selector}`, 'success')
      }
    } catch (e: any) {
      onNotify(e.message, 'error')
    } finally {
      setBusy('')
    }
  }

  return (
    <div className="h-full flex flex-col bg-white min-w-0">
      {/* Quick Code-Insert & Live Sync Toolbar */}
      <div className="px-3.5 py-2 border-b border-[#e5e7ef] bg-[#fafbfd] flex items-center justify-between gap-2 flex-wrap">
        <div className="flex items-center gap-1.5 flex-wrap">
          <button
            type="button"
            onClick={pickPointToCode}
            disabled={!!busy}
            className="inline-flex items-center gap-1 h-7 px-2.5 rounded-lg bg-white hover:bg-[#eff6ff] border border-[#e4e6ed] hover:border-[#bfdbfe] text-[11.5px] font-medium text-[#27272a] hover:text-[#1d4ed8] transition"
          >
            {busy === 'pick' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Crosshair className="w-3.5 h-3.5 text-[#2563eb]" />}
            取点
          </button>
          <button
            type="button"
            onClick={cropToCode}
            disabled={!!busy}
            className="inline-flex items-center gap-1 h-7 px-2.5 rounded-lg bg-white hover:bg-[#fffbeb] border border-[#e4e6ed] hover:border-[#fde68a] text-[11.5px] font-medium text-[#27272a] hover:text-[#b45309] transition"
          >
            {busy === 'crop' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Crop className="w-3.5 h-3.5 text-[#d97706]" />}
            找图
          </button>
          <button
            type="button"
            onClick={webPickToCode}
            disabled={!!busy}
            className="inline-flex items-center gap-1 h-7 px-2.5 rounded-lg bg-white hover:bg-[#eef2ff] border border-[#e4e6ed] hover:border-[#c7d2fe] text-[11.5px] font-medium text-[#27272a] hover:text-[#4338ca] transition"
          >
            {busy === 'web' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Globe className="w-3.5 h-3.5 text-[#4f46e5]" />}
            网页拾取
          </button>
          {!compactToolbar && (
            <>
              <button
                type="button"
                onClick={() =>
                  insertAtCursor(
                    `ctx.vars['client_feedback'] = ctx.approval.request(title="请查看截图并反馈", prompt="手机回复后自动填入", approval_type="text_input", capture_mode="full_screen").get('text', '')`
                  )
                }
                className="inline-flex items-center gap-1 h-7 px-2.5 rounded-lg bg-white hover:bg-[#fdf4ff] border border-[#e4e6ed] hover:border-[#f5d0fe] text-[11.5px] font-medium text-[#27272a] hover:text-[#a21caf] transition"
              >
                <Smartphone className="w-3.5 h-3.5 text-[#a21caf]" /> 远程协助
              </button>
              <button
                type="button"
                onClick={() =>
                  insertAtCursor(
                    `ctx.vars['pool_item'] = ctx.pool.pop("案例_批量工单录入队列")\nctx.log("取出数据: {{pool_item}}")`
                  )
                }
                className="inline-flex items-center gap-1 h-7 px-2.5 rounded-lg bg-white hover:bg-[#ecfdf5] border border-[#e4e6ed] hover:border-[#a7f3d0] text-[11.5px] font-medium text-[#27272a] hover:text-[#047857] transition"
              >
                <Database className="w-3.5 h-3.5 text-[#059669]" /> 数据池
              </button>
              <button
                type="button"
                onClick={() =>
                  insertAtCursor(`ctx.vars['ai_pos'] = ctx.ai.see("请定位界面上的目标按钮坐标")`)
                }
                className="inline-flex items-center gap-1 h-7 px-2.5 rounded-lg bg-white hover:bg-[#f5f3ff] border border-[#e4e6ed] hover:border-[#ddd6fe] text-[11.5px] font-medium text-[#27272a] hover:text-[#6d28d9] transition"
              >
                <Sparkles className="w-3.5 h-3.5 text-[#7c3aed]" /> AI 视觉
              </button>
            </>
          )}
        </div>

        <div className="flex items-center gap-1.5">
          {/* Live Bidirectional Sync Status Pill */}
          <div className="inline-flex items-center gap-1.5 h-7 px-2.5 rounded-full bg-white border border-[#e4e6ed] text-[11px] text-[#52525b]">
            {syncing ? (
              <>
                <Loader2 className="w-3 h-3 animate-spin text-[#2563eb]" />
                <span>双向同步中...</span>
              </>
            ) : syncError ? (
              <>
                <AlertTriangle className="w-3 h-3 text-[#dc2626]" />
                <span className="text-[#dc2626] font-medium">语法待修正</span>
              </>
            ) : (
              <>
                <CheckCircle2 className="w-3 h-3 text-[#16a34a]" />
                <span>步骤同体 · {stepCount} 步</span>
              </>
            )}
          </div>

          {onSyncNow && (
            <button
              type="button"
              onClick={onSyncNow}
              disabled={syncing}
              className="inline-flex items-center gap-1 h-7 px-2 rounded-lg text-[11.5px] font-medium text-[#52525b] hover:bg-[#eff6ff] hover:text-[#1d4ed8] transition disabled:opacity-40"
              title="立即解析同步回步骤流并规范代码格式"
            >
              <RefreshCw className={cn('w-3.5 h-3.5', syncing && 'animate-spin')} />
              {!compactToolbar && <span>同步整理</span>}
            </button>
          )}
          <button
            type="button"
            onClick={() => setShowDocs(!showDocs)}
            className={cn(
              'inline-flex items-center gap-1 h-7 px-2 rounded-lg text-[11.5px] font-medium transition',
              showDocs ? 'bg-[#eff6ff] text-[#1d4ed8]' : 'text-[#52525b] hover:bg-[#f4f5f8] hover:text-[#18181b]'
            )}
          >
            <BookOpen className="w-3.5 h-3.5" />
            {!compactToolbar && <span>{showDocs ? '收起 SDK' : 'SDK'}</span>}
          </button>
        </div>
      </div>

      {/* Synchronized Step-Block Breadcrumb & Quick-Jump Outline Bar */}
      <div className="px-3.5 py-1.5 border-b border-[#eef0f5] bg-white flex items-center justify-between gap-2 text-[11.5px] min-h-[34px]">
        <div className="flex items-center gap-1.5 min-w-0 flex-1">
          <Popover open={outlineOpen} onOpenChange={setOutlineOpen}>
            <PopoverTrigger asChild>
              <button
                type="button"
                className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-[#f4f5f8] hover:bg-[#eff6ff] border border-[#e6e8ef] hover:border-[#bfdbfe] text-[11px] font-medium text-[#475569] hover:text-[#1d4ed8] shrink-0 transition"
                title="按步骤大纲快速跳转代码位置"
              >
                <ListTree className="w-3 h-3" />
                <span>步骤大纲 ({orderedRanges.length})</span>
              </button>
            </PopoverTrigger>
            <PopoverContent align="start" className="w-80 p-1.5 max-h-80 overflow-y-auto">
              <div className="px-2 py-1 text-[10.5px] font-semibold text-[#64748b] uppercase tracking-wider">
                点击快速定位代码与步骤卡片
              </div>
              {orderedRanges.length === 0 ? (
                <div className="py-5 text-center text-xs text-[#94a3b8]">暂无已同步步骤</div>
              ) : (
                <div className="space-y-0.5 mt-1">
                  {orderedRanges.map((r) => {
                    const matched = selectedStepId === r.stepId
                    return (
                      <button
                        key={r.stepId}
                        type="button"
                        onClick={() => {
                          setOutlineOpen(false)
                          onCursorStepChange?.(r.stepId)
                          revealStepInEditor(r.stepId, true)
                        }}
                        style={{ paddingLeft: `${8 + Math.min(r.indent, 16) * 3}px` }}
                        className={cn(
                          'w-full flex items-center gap-2 pr-2 py-1.5 rounded-lg text-left text-xs transition',
                          matched ? 'bg-[#eff6ff] text-[#1d4ed8] font-medium' : 'hover:bg-[#f4f5f8] text-[#27272a]'
                        )}
                      >
                        <span
                          className={cn(
                            'w-1.5 h-1.5 rounded-full shrink-0',
                            r.hasBreakpoint ? 'bg-[#dc2626]' : matched ? 'bg-[#2563eb]' : 'bg-[#cbd5e1]'
                          )}
                        />
                        <span className="font-mono text-[10.5px] text-[#94a3b8] shrink-0">L{r.headerLine}</span>
                        <span className="truncate flex-1">{r.title || r.stepId}</span>
                      </button>
                    )
                  })}
                </div>
              )}
            </PopoverContent>
          </Popover>

          {/* Active Step Breadcrumb Trail */}
          {activeBreadcrumb && activeBreadcrumb.length > 0 ? (
            <div className="flex items-center gap-1 min-w-0 overflow-hidden">
              {activeBreadcrumb.map((item, idx) => {
                const isLast = idx === activeBreadcrumb.length - 1
                const vis = getStepVisualMeta(item.step.type)
                const StepIcon = vis.icon
                const acc = getStepAccent(item.step.type)
                return (
                  <React.Fragment key={item.step.id}>
                    {idx > 0 && <ChevronRight className="w-3 h-3 text-[#cbd5e1] shrink-0" />}
                    <button
                      type="button"
                      onClick={() => {
                        onCursorStepChange?.(item.step.id)
                        revealStepInEditor(item.step.id, true)
                      }}
                      className={cn(
                        'inline-flex items-center gap-1 px-1.5 py-0.5 rounded-md truncate transition max-w-[200px]',
                        isLast
                          ? 'bg-[#eff6ff]/80 text-[#1d4ed8] font-medium border border-[#dbeafe]'
                          : 'text-[#64748b] hover:bg-[#f4f5f8] hover:text-[#18181b]'
                      )}
                    >
                      {isLast && <StepIcon className={cn('w-3 h-3 shrink-0', acc.iconText)} />}
                      <span className="truncate text-[11px]">{item.step.name}</span>
                    </button>
                  </React.Fragment>
                )
              })}
              {activeStepRange && (
                <span className="ml-1 font-mono text-[10px] text-[#94a3b8] shrink-0 hidden md:inline">
                  L{activeStepRange.startLine}
                  {activeStepRange.endLine > activeStepRange.startLine ? `–${activeStepRange.endLine}` : ''}
                </span>
              )}
            </div>
          ) : (
            <span className="text-[11px] text-[#94a3b8] truncate">
              点击任意代码行即可联动选中对应步骤 · 点击左侧行号槽可同步切换断点
            </span>
          )}
        </div>

        {/* Inspect active step visually */}
        {selectedStepId && onInspectStep && (
          <button
            type="button"
            onClick={() => onInspectStep(selectedStepId)}
            className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-[#eff6ff] hover:bg-[#dbeafe] border border-[#bfdbfe] text-[11px] font-medium text-[#1d4ed8] shrink-0 transition"
          >
            <SlidersHorizontal className="w-3 h-3" />
            <span>属性编辑</span>
          </button>
        )}
      </div>

      {syncError && (
        <div className="px-4 py-1.5 bg-[#fef2f2] border-b border-[#fecaca] text-xs text-[#b91c1c] flex items-center gap-2">
          <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
          <span className="font-mono truncate">{syncError}</span>
        </div>
      )}

      <div className="flex-1 flex min-h-0">
        <div className="flex-1 min-w-0">
          <Editor
            height="100%"
            defaultLanguage="python"
            theme="autoforge-light"
            value={code}
            onChange={(v) => onChange(v || '')}
            beforeMount={handleBeforeMount}
            onMount={(ed, monaco) => {
              editorRef.current = ed
              setEditorReady(true)

              // Click glyph margin on ANY line of a step block toggles that step's breakpoint
              ed.onMouseDown((e: any) => {
                if (e.target?.type !== monaco.editor.MouseTargetType.GUTTER_GLYPH_MARGIN) return
                const line = e.target.position?.lineNumber
                if (!line) return
                const hit = findStepAtCodeLine(rangesRef.current, line)
                if (hit?.stepId) cbRef.current.onToggleBreakpoint?.(hit.stepId)
              })

              // Cursor position change → highlight/select corresponding step in Steps Flow
              ed.onDidChangeCursorPosition((e: any) => {
                if (Date.now() < suppressCursorEmitRef.current) return
                const line = e.position?.lineNumber
                if (!line) return
                const hit = findStepAtCodeLine(rangesRef.current, line)
                if (hit?.stepId) {
                  cbRef.current.onCursorStepChange?.(hit.stepId)
                }
              })

              // Mouse move over lines → subtle card glow in Split view
              ed.onMouseMove((e: any) => {
                const line = e.target?.position?.lineNumber
                if (!line) {
                  cbRef.current.onHoverStepChange?.(null)
                  return
                }
                const hit = findStepAtCodeLine(rangesRef.current, line)
                cbRef.current.onHoverStepChange?.(hit?.stepId || null)
              })

              ed.onMouseLeave(() => {
                cbRef.current.onHoverStepChange?.(null)
              })
            }}
            options={{
              fontSize: compactToolbar ? 12.5 : 13.5,
              lineHeight: compactToolbar ? 21 : 22,
              fontFamily: '"JetBrains Mono", "Cascadia Code", Consolas, monospace',
              minimap: { enabled: !compactToolbar },
              glyphMargin: true,
              lineDecorationsWidth: 10,
              smoothScrolling: true,
              cursorBlinking: 'smooth',
              cursorSmoothCaretAnimation: 'on',
              renderLineHighlight: 'all',
              roundedSelection: true,
              tabSize: 4,
              automaticLayout: true,
              padding: { top: 14, bottom: 20 },
            }}
          />
        </div>

        {showDocs && (
          <div className="w-72 border-l border-[#e5e7ef] bg-[#fafbfd] p-3 overflow-y-auto text-xs space-y-2 shrink-0">
            <div className="flex items-center justify-between">
              <span className="font-semibold text-[#1d4ed8]">Runfold SDK (ctx)</span>
              <span className="text-[10px] text-[#94a3b8]">点击插入</span>
            </div>
            {CTX_COMPLETIONS.map((c) => (
              <div
                key={c.label}
                onClick={() => insertAtCursor(c.insertText.replace(/\$\{\d+:([^}]+)\}/g, '$1'))}
                className="bg-white border border-[#e4e6ed] rounded-xl p-2.5 hover:border-[#2563eb] hover:shadow-xs cursor-pointer transition"
              >
                <div className="font-mono text-[#1d4ed8] text-[11px] font-medium">{c.label}()</div>
                <div className="text-[#64748b] mt-0.5 text-[11px] leading-snug">{c.detail}</div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}
