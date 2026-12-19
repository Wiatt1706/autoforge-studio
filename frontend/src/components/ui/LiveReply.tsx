import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { Loader2 } from 'lucide-react'
import { t } from '../../locale'
import type { OnChatUpdate } from '../../api/chatStream'
import { AssistantText } from './AssistantText'

interface Progress { text: string; tool: string }
const empty: Progress = { text: '', tool: '' }

// Batch tokens so that a fast provider never forces a Markdown parse per token.
export function useReplyProgress() {
  const [progress, set] = useState(empty)
  const next = useRef(empty)
  const timer = useRef<number>()
  useEffect(() => () => clearTimeout(timer.current), [])

  function clear() {
    clearTimeout(timer.current)
    timer.current = undefined
    next.current = empty
    set(empty)
  }

  const update: OnChatUpdate = event => {
    if (event.type === 'reset') next.current = empty
    if (event.type === 'tool') next.current = { ...next.current, tool: event.name }
    if (event.type === 'delta') next.current = { text: next.current.text + event.text, tool: '' }
    if (!timer.current) timer.current = window.setTimeout(() => {
      timer.current = undefined
      set(next.current)
    }, 48)
  }
  return { progress, update, clear }
}

const activity: Record<string, string> = {
  propose_table: t('设计数据池', 'Designing a data pool'),
  list_tables: t('读取数据表', 'Reading tables'), list_workflows: t('查找流程', 'Finding workflows'),
  compile_workflow_script: t('检查流程步骤', 'Checking workflow steps'), create_table: t('创建数据表', 'Creating a table'),
  run_workflow_dry_run: t('预演流程', 'Previewing workflow'), plan_schedule: t('整理定时计划', 'Planning a schedule'),
  get_run_report: t('检查运行记录', 'Reviewing run history'), analyze_workflow_metrics: t('分析运行指标', 'Analyzing metrics'),
  execute_now: t('正在实时操作电脑…', 'Executing live action…'),
  save_memory: t('记录规则偏好', 'Saving preference'),
}

const subActionLabel: Record<string, string> = {
  web_click: t('点击网页元素', 'Clicking web element'),
  web_input: t('输入文本', 'Typing text'),
  web_goto: t('打开网页', 'Opening page'),
  web_scroll: t('滚动页面', 'Scrolling page'),
  desktop_uia_click: t('静默点击控件', 'Clicking control'),
  desktop_uia_type: t('写入控件内容', 'Typing into control'),
  desktop_click: t('点击桌面位置', 'Clicking screen'),
  desktop_type: t('输入文本', 'Typing text'),
  request_screenshot: t('升级视觉截图确认', 'Capturing screenshot'),
  finish: t('核对执行结果', 'Finalizing result'),
}

function describeTool(tool: string): string {
  if (tool.startsWith('execute_now:')) {
    const sub = tool.slice('execute_now:'.length)
    return `${t('实时执行', 'Live action')} · ${subActionLabel[sub] || sub}`
  }
  return activity[tool] || t('正在处理工具结果…', 'Processing tool results…')
}

export function LiveReply({ progress }: { progress: Progress }) {
  const ref = useRef<HTMLDivElement>(null)
  const follow = useRef(true)
  useLayoutEffect(() => {
    const panel = ref.current?.closest('.thread, .mc-main, [data-transcript]')
    if (!panel) return
    function onScroll() {
      if (panel) follow.current = panel.scrollHeight - panel.clientHeight - panel.scrollTop < 64
    }
    panel.addEventListener('scroll', onScroll)
    return () => panel.removeEventListener('scroll', onScroll)
  }, [])
  useLayoutEffect(() => {
    const panel = ref.current?.closest('.thread, .mc-main, [data-transcript]')
    if (panel && follow.current) panel.scrollTop = panel.scrollHeight
  }, [progress])

  return <div ref={ref} className="rf-live-answer">
    {progress.text && <AssistantText value={progress.text}/>}
    <span role="status"><Loader2 size={14} className="animate-spin"/>
      {progress.tool ? describeTool(progress.tool)
        : progress.text ? t('正在回复…', 'Responding…') : t('正在分析任务…', 'Working on your request…')}
    </span>
  </div>
}
