import React, { useEffect, useRef, useState } from 'react'
import Editor, { Monaco } from '@monaco-editor/react'
import { Crosshair, Crop, Globe, Sparkles, BookOpen, Loader2, Smartphone, Database, RefreshCw, AlertTriangle, CheckCircle2 } from 'lucide-react'
import { api } from '../../api/client'

interface Props {
  code: string
  cdpUrl: string
  stepCount?: number
  syncError?: string | null
  syncing?: boolean
  onChange: (code: string) => void
  onSyncNow?: () => void
  /** 点击代码行号旁的断点槽 → 与步骤流同一份断点数据双向同步 */
  onToggleBreakpoint?: (stepId: string) => void
  onNotify: (msg: string, level?: 'info' | 'success' | 'warn' | 'error') => void
}

/** 步骤头部注释：`# [序号] [断点] [已禁用] 名称  @af:step_xxx` —— 与后端 code_sync 保持一致 */
const STEP_HEADER_RE = /^\s*#\s*\[(\d+)\]\s*((?:\[(?:断点|已禁用)\]\s*)*).*?@af:([A-Za-z0-9_-]+)\s*$/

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

export const ScriptModeEditor: React.FC<Props> = ({
  code,
  cdpUrl,
  stepCount = 0,
  syncError,
  syncing,
  onChange,
  onSyncNow,
  onToggleBreakpoint,
  onNotify,
}) => {
  const editorRef = useRef<any>(null)
  const decoRef = useRef<string[]>([])
  const [editorReady, setEditorReady] = useState(false)
  const [busy, setBusy] = useState('')
  const [showDocs, setShowDocs] = useState(false)

  /** 把步骤头部注释里的断点标记渲染成行号旁的红点，与步骤流 gutter 断点一一对应 */
  useEffect(() => {
    const ed = editorRef.current
    if (!ed || !editorReady) return
    const decos: any[] = []
    code.split('\n').forEach((ln, i) => {
      const m = ln.match(STEP_HEADER_RE)
      if (!m) return
      const line = i + 1
      decos.push({
        range: { startLineNumber: line, startColumn: 1, endLineNumber: line, endColumn: 1 },
        options: { className: 'af-code-step-header', isWholeLine: true },
      })
      if ((m[2] || '').includes('断点')) {
        decos.push({
          range: { startLineNumber: line, startColumn: 1, endLineNumber: line, endColumn: 1 },
          options: {
            glyphMarginClassName: 'af-code-bp',
            glyphMarginHoverMessage: { value: '断点：运行到该步骤前暂停（点击取消）' },
          },
        })
      }
    })
    decoRef.current = ed.deltaDecorations(decoRef.current, decos)
  }, [code, editorReady])

  const handleBeforeMount = (monaco: Monaco) => {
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
    <div className="h-full flex flex-col bg-white">
      {/* Quick Code-Insert & Live Sync Toolbar */}
      <div className="px-4 py-2 border-b border-[#e4e4e7] bg-[#fafafa] flex items-center justify-between gap-2 flex-wrap">
        <div className="flex items-center gap-1.5 flex-wrap">
          <button onClick={pickPointToCode} disabled={!!busy} className="af-btn-secondary text-xs py-1 px-2.5">
            {busy === 'pick' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Crosshair className="w-3.5 h-3.5 text-sky-400" />}
            取点代码
          </button>
          <button onClick={cropToCode} disabled={!!busy} className="af-btn-secondary text-xs py-1 px-2.5">
            {busy === 'crop' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Crop className="w-3.5 h-3.5 text-amber-400" />}
            找图代码
          </button>
          <button onClick={webPickToCode} disabled={!!busy} className="af-btn-secondary text-xs py-1 px-2.5">
            {busy === 'web' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Globe className="w-3.5 h-3.5 text-indigo-400" />}
            网页拾取
          </button>
          <button
            onClick={() =>
              insertAtCursor(
                `ctx.vars['client_feedback'] = ctx.approval.request(title="请查看截图并反馈", prompt="手机回复后自动填入", approval_type="text_input", capture_mode="full_screen").get('text', '')`
              )
            }
            className="af-btn-secondary text-xs py-1 px-2.5"
          >
            <Smartphone className="w-3.5 h-3.5 text-fuchsia-400" /> 远程协助
          </button>
          <button
            onClick={() =>
              insertAtCursor(
                `ctx.vars['pool_item'] = ctx.pool.pop("案例_批量工单录入队列")\nctx.log("取出数据: {{pool_item}}")`
              )
            }
            className="af-btn-secondary text-xs py-1 px-2.5"
          >
            <Database className="w-3.5 h-3.5 text-emerald-400" /> 数据池
          </button>
          <button
            onClick={() =>
              insertAtCursor(
                `ctx.vars['ai_pos'] = ctx.ai.see("请定位界面上的目标按钮坐标")`
              )
            }
            className="af-btn-secondary text-xs py-1 px-2.5"
          >
            <Sparkles className="w-3.5 h-3.5 text-violet-400" /> AI 视觉
          </button>
        </div>
        <div className="flex items-center gap-2">
          <div className="hidden sm:inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-white border border-[#e4e4e7] text-[11px] text-[#52525b]">
            {syncing ? (
              <>
                <Loader2 className="w-3 h-3 animate-spin text-[#2563eb]" />
                <span>同步中...</span>
              </>
            ) : syncError ? (
              <>
                <AlertTriangle className="w-3 h-3 text-[#dc2626]" />
                <span className="text-[#dc2626] font-medium">语法待修正</span>
              </>
            ) : (
              <>
                <CheckCircle2 className="w-3 h-3 text-[#16a34a]" />
                <span>与步骤流同体 · {stepCount} 步</span>
              </>
            )}
          </div>
          {onSyncNow && (
            <button onClick={onSyncNow} disabled={syncing} className="af-btn-ghost text-xs" title="立即解析同步回步骤流并规范代码格式">
              <RefreshCw className={`w-3.5 h-3.5 ${syncing ? 'animate-spin' : ''}`} /> 同步整理
            </button>
          )}
          <button onClick={() => setShowDocs(!showDocs)} className="af-btn-ghost text-xs">
            <BookOpen className="w-3.5 h-3.5 text-sky-400" /> {showDocs ? '收起 SDK' : 'SDK 速查'}
          </button>
        </div>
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
            theme="light"
            value={code}
            onChange={(v) => onChange(v || '')}
            beforeMount={handleBeforeMount}
            onMount={(ed, monaco) => {
              editorRef.current = ed
              setEditorReady(true)
              ed.onMouseDown((e: any) => {
                if (e.target?.type !== monaco.editor.MouseTargetType.GUTTER_GLYPH_MARGIN) return
                const line = e.target.position?.lineNumber
                if (!line) return
                const text = ed.getModel()?.getLineContent(line) || ''
                const m = text.match(STEP_HEADER_RE)
                if (m?.[3]) onToggleBreakpoint?.(m[3])
              })
            }}
            options={{
              fontSize: 13.5,
              fontFamily: '"JetBrains Mono", "Cascadia Code", Consolas, monospace',
              minimap: { enabled: true },
              glyphMargin: true,
              smoothScrolling: true,
              cursorBlinking: 'smooth',
              tabSize: 4,
              automaticLayout: true,
              padding: { top: 12 },
            }}
          />
        </div>

        {showDocs && (
          <div className="w-80 border-l border-[#e4e4e7] bg-[#fafafa] p-3 overflow-y-auto text-xs space-y-2">
            <div className="font-semibold text-[#1a73e8] mb-2">AutoForge Python SDK (ctx) 速查</div>
            {CTX_COMPLETIONS.map((c) => (
              <div
                key={c.label}
                onClick={() => insertAtCursor(c.insertText.replace(/\$\{\d+:([^}]+)\}/g, '$1'))}
                className="bg-white border border-[#e4e4e7] rounded-xl p-2.5 hover:border-[#2563eb] hover:shadow-sm cursor-pointer transition"
              >
                <div className="font-mono text-[#1967d2] text-[11px] font-medium">{c.label}()</div>
                <div className="text-[#5f6368] mt-0.5 text-[11px]">{c.detail}</div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}
