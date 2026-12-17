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
  list_tables: t('读取数据表', 'Reading tables'), list_workflows: t('查找流程', 'Finding workflows'),
  compile_workflow_script: t('检查流程步骤', 'Checking workflow steps'), create_table: t('创建数据表', 'Creating a table'),
  run_workflow_dry_run: t('预演流程', 'Previewing workflow'), plan_schedule: t('整理定时计划', 'Planning a schedule'),
  get_run_report: t('检查运行记录', 'Reviewing run history'), analyze_workflow_metrics: t('分析运行指标', 'Analyzing metrics'),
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
      {progress.tool ? activity[progress.tool] || t('正在处理工具结果…', 'Processing tool results…')
        : progress.text ? t('正在回复…', 'Responding…') : t('正在分析任务…', 'Working on your request…')}
    </span>
  </div>
}
