import { t as tr } from '../../locale'
import { useEffect, useRef, useState } from 'react'
import { Loader2, Sparkles, X } from 'lucide-react'
import { api, type WorkflowPlan } from '../../api/client'
import { editorContext, prepareEdit, resolveStepNames, type EditorChange } from './editorCommands'
import type { WorkflowStep } from '../../types'
import { Button } from '../ui/button'
import { PopoverAnchor } from '@radix-ui/react-popover'
import { Popover, PopoverContent, PopoverTrigger } from '../ui/popover'

interface Editor {
  steps: WorkflowStep[]
  selectedId: string | null
  apply: (change: EditorChange) => void
}

interface Props {
  editor?: Editor
  target?: string
  mobile?: boolean
  trigger?: React.ReactNode
  launcher?: { anchor: React.RefObject<HTMLButtonElement>; open: boolean; setOpen: (value: boolean) => void }
  align?: 'start' | 'center' | 'end'
  side?: 'top' | 'right' | 'bottom' | 'left'
  onApply: (plan: WorkflowPlan, replace: boolean) => void | Promise<void>
}

const operators: Record<string, string> = { equals: '等于', contains: '包含', gt: '大于', lt: '小于' }

function describeStep({ type, params: p }: WorkflowStep) {
  switch (type) {
    case 'condition_if': return `${p.var_name} ${operators[p.op]} ${p.target}`
    case 'loop': return `${p.times} 次`
    case 'wait': return `${p.ms} 毫秒`
    case 'set_var': return `${p.key} = ${p.value}`
    case 'web_extract': return `${p.selector} → ${p.save_to}`
    case 'web_input': return `${p.selector} ← ${p.text}`
    case 'uia_click': return `${p.window_title} / ${p.control_name}`
    case 'uia_set_text': return `${p.window_title} / ${p.control_name} ← ${p.text}`
    case 'uia_get_text': return `${p.window_title} / ${p.control_name} → ${p.save_to}`
    default: return Object.values(p).join(' · ')
  }
}

function Preview({ steps }: { steps: WorkflowStep[] }) {
  return (
    <ol className="space-y-2 border-l border-slate-200 pl-3">
      {steps.map(step => (
        <li key={step.id} className="space-y-1">
          <strong className="font-medium text-slate-800">{step.name}</strong>
          <div className="break-all whitespace-pre-wrap text-slate-600">
            {describeStep(step)}
          </div>
          {!!step.children.length && <Preview steps={step.children} />}
          {!!step.else_children.length && <><div>否则</div><Preview steps={step.else_children} /></>}
        </li>
      ))}
    </ol>
  )
}

export function WorkflowAssistant({ target, mobile, editor, trigger, launcher, align, side, onApply }: Props) {
  const [editing, setEditing] = useState(!!editor?.steps.length)
  const [pending, setPending] = useState<EditorChange>()
  const [reply, setReply] = useState('')
  const [source, setSource] = useState<'local' | 'ai'>('local')
  const [prior, setPrior] = useState<{ prompt: string; answer: string }[]>([])
  const inputRef = useRef<HTMLTextAreaElement>(null)
  const transcript = useRef<HTMLDivElement>(null)
  const inEditor = editing && !!editor
  const [localOpen, setLocalOpen] = useState(false)
  const open = launcher?.open ?? localOpen
  const setOpen = launcher?.setOpen ?? setLocalOpen
  const [input, setInput] = useState('')
  const [request, setRequest] = useState('')
  const [question, setQuestion] = useState('')
  const [error, setError] = useState('')
  const [plan, setPlan] = useState<WorkflowPlan>()
  const [busy, setBusy] = useState<'planning' | 'saving'>()
  const controller = useRef<AbortController>()
  useEffect(() => () => controller.current?.abort(), [])

  useEffect(() => {
    if (transcript.current) transcript.current.scrollTop = transcript.current.scrollHeight
  }, [pending, request, reply, question, open])

  useEffect(() => {
    if (open && !busy && !pending) inputRef.current?.focus()
  }, [busy, pending, open, editing])

  function changeOpen(value: boolean) {
    if (busy === 'saving') return
    if (!value && busy === 'planning') {
      controller.current?.abort()
      setBusy(undefined)
    }
    setOpen(value)
  }

  function reset() {
    setPending(undefined)
    setReply('')
    setPrior([])
    controller.current?.abort()
    setPlan(undefined)
    setRequest('')
    setInput('')
    setQuestion('')
    setError('')
    setBusy(undefined)
  }

  function commit(change: EditorChange) {
    if (!editor || change.base !== editor.steps) throw new Error('流程已更新，请重新描述操作')
    editor.apply(change)
    setReply(change.summary.join('；'))
    setPending(undefined)
  }

  function confirmEdit() {
    if (!pending) return
    try {
      commit(pending)
      setError('')
    } catch (e) {
      setError((e as Error).message)
    }
  }

  async function generate() {
    const prompt = question ? [request, question, input].join('\n') : input.trim()
    if (prompt.length > 1600) {
      setError('需求和补充内容超过 1600 字，请清空后精简描述')
      return
    }
    const abort = new AbortController()
    controller.current = abort
    setBusy('planning')
    setError('')
    try {
      if (inEditor) {
        const normalized = resolveStepNames(prompt, editor.steps)
        const result = await api.planEditorChange(normalized, editorContext(editor.steps, editor.selectedId), abort.signal)
        if (abort.signal.aborted) return
        const change = 'commands' in result ? prepareEdit(editor.steps, result.commands) : null
        if (reply) setPrior(items => [...items.slice(-3), { prompt: request, answer: reply }])
        setRequest(prompt)
        setInput('')
        setReply('')
        setQuestion('question' in result ? result.question : '')
        if (change && 'source' in result) {
          setSource(result.source)
          if (change.steps === change.base && !change.history) commit(change)
          else setPending(change)
        }
        return
      }
      const result = await api.planWorkflow(prompt, plan?.draft, abort.signal)
      if (abort.signal.aborted) return
      setRequest(prompt)
      setInput('')
      if ('question' in result) setQuestion(result.question)
      else {
        setQuestion('')
        setPlan(result)
      }
    } catch (e) {
      if (!abort.signal.aborted) setError((e as Error).message)
    } finally {
      if (!abort.signal.aborted) setBusy(undefined)
    }
  }

  async function apply(replace: boolean) {
    if (!plan || busy) return
    setBusy('saving')
    try {
      await onApply(plan, replace)
      reset()
      setOpen(false)
    } catch (e) {
      setError((e as Error).message)
      setBusy(undefined)
    }
  }

  return (
    <Popover open={open} onOpenChange={changeOpen}>
      {launcher ? <PopoverAnchor virtualRef={launcher.anchor}/> : <PopoverTrigger asChild>
        {trigger || (
          <Button size="sm" variant="tonalBlue" className={mobile ? 'w-full h-11' : ''}>
            <Sparkles size={14} />{mobile ? tr('让工作站生成流程', 'Create with AI') : tr('AI 编排', 'AI assistant')}
          </Button>
        )}
      </PopoverTrigger>}
      <PopoverContent onCloseAutoFocus={launcher ? e => {
        e.preventDefault()
        launcher.anchor.current?.focus()
      } : undefined} align={align ?? (mobile ? 'center' : 'start')} side={side}
        className="w-[380px] max-w-[94vw] max-h-[min(78dvh,var(--radix-popover-content-available-height))] overflow-auto p-4 text-xs space-y-3">
        <div className="flex items-center gap-2">
          <strong className="text-sm">{tr('流程助手', 'Workflow assistant')}</strong>
          <button className="ml-auto text-slate-500" disabled={busy === 'saving'} onClick={reset}>
            {busy === 'planning' ? tr('取消生成','Cancel') : tr('清空','Clear')}
          </button>
          <button aria-label="关闭" disabled={busy === 'saving'} onClick={() => changeOpen(false)}><X size={16} /></button>
        </div>
        {editor && (
          <div className="flex bg-slate-100 p-1 rounded-lg">
            {[true, false].map(mode => (
              <button key={String(mode)} aria-pressed={mode === inEditor} disabled={!!busy}
                onClick={() => { if (mode !== editing) { reset(); setEditing(mode) } }}
                className={`flex-1 py-1.5 rounded-md ${mode === inEditor ? 'bg-white text-blue-700 shadow-sm' : 'text-slate-600'}`}>
                {mode ? tr('编辑当前流程','Edit current') : tr('生成草稿','Draft workflow')}
              </button>
            ))}
          </div>
        )}
        {inEditor ? (
          <div className="space-y-2">
            <p className="text-slate-600 truncate">{target ? tr('当前选中 · ', 'Selected ·') + target : tr('未选中步骤，可直接指定行号', 'Specify a step number to edit it')}</p>
            <p className="text-slate-500 leading-5">{tr('常用操作在工作站本地解析。复杂请求会将指令、步骤类型与选中行号发送至已配置的模型。', 'Complex requests send your instruction, step types and selection to the configured model.')}</p>
            {!request && <div className="flex gap-1.5 flex-wrap">
              {[tr('定位第1行','Go to step 1'),tr('全部折叠','Collapse all'),tr('列出所有断点','List breakpoints'),tr('当前步骤设置断点','Add breakpoint'),tr('当前步骤后插入等待2秒','Insert a 2 second wait')].map(example => (
                <button key={example} onClick={() => { setInput(example); inputRef.current?.focus() }} className="rounded-md border px-2 py-1 text-slate-600 hover:bg-blue-50">{example}</button>
              ))}
            </div>}
            <div ref={transcript} aria-live="polite" className="max-h-[30vh] overflow-auto space-y-2 break-words">
              {prior.map((item, i) => <div key={i} className="text-slate-500 leading-5">
                <p className="text-right">{item.prompt}</p><p>{item.answer}</p>
              </div>)}
              {request && <p className="ml-6 bg-blue-50 text-blue-900 p-2 rounded-lg whitespace-pre-wrap">{request}</p>}
              {reply && <p className="text-emerald-700">{reply}</p>}
              {pending && <>
                <p className="text-slate-500">{source === 'local' ? tr('本地解析', 'Local') : 'AI 建议'} · 按修改前行号预览</p>
                <ol className="space-y-1.5 text-slate-800">
                  {pending.summary.map((item, i) => <li key={i}>{item}</li>)}
                </ol>
              </>}
            </div>
            {pending && <div className="flex gap-2">
              <Button size="sm" variant={pending.destructive ? 'destructive' : 'brand'}
                onClick={confirmEdit}>{pending.destructive ? tr('确认删除并应用', 'Delete and apply') : tr('应用修改', 'Apply changes')}</Button>
              <Button size="sm" onClick={() => {
                setInput(request); setRequest(''); setPending(undefined); setError('')
              }}>{tr('返回修改', 'Revise')}</Button>
            </div>}
          </div>
        ) : <p className="text-slate-500 leading-5">
          {mobile ? tr('工作站 · ', 'Workspace ·') + target : target ? tr('插入到「', 'Insert after “') + target + tr('」之后', '”') : tr('追加到流程末尾', 'Append to workflow')}
          <br />{tr('复杂需求会将描述和本次草稿发送至已配置的模型。请勿输入敏感信息。', 'Complex requests send your prompt and draft to the configured model. Avoid sensitive data.')}
        </p>}
        {!inEditor && request && <p className="ml-6 bg-blue-50 text-blue-900 p-2 rounded-lg break-words whitespace-pre-wrap">{request}</p>}
        {plan && <div className="space-y-2">
          <div className="text-slate-500">{plan.source === 'local' ? tr('本地解析', 'Local') : tr('AI 草稿', 'AI draft')} · {plan.name}</div>
          <Preview steps={plan.steps} />
          {!question && !input.trim() && <div className="flex gap-2">
            <Button size="sm" variant="brand" disabled={!!busy} onClick={() => apply(false)}>
              {mobile ? tr('保存到工作站', 'Save workflow') : tr('插入草稿', 'Insert draft')}
            </Button>
            {!mobile && target && <Button size="sm" variant="outline" disabled={!!busy}
              onClick={() => apply(true)}>{tr('替换选中步骤及子步骤', 'Replace selection and children')}</Button>}
          </div>}
        </div>}
        {question && <p className="text-slate-700">{question}</p>}
        {error && <p role="alert" className="text-rose-700">{error}</p>}
        {!pending && <form className="space-y-2" onSubmit={e => { e.preventDefault(); if (!busy && input.trim()) generate() }}>
          <textarea ref={inputRef} aria-label={inEditor ? '描述编辑操作' : '描述流程需求'}
            onKeyDown={event => {
              if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
                event.preventDefault()
                event.currentTarget.form?.requestSubmit()
              }
            }} className="af-input w-full resize-y min-h-20 text-sm"
            value={input} disabled={!!busy} maxLength={1600}
            placeholder={question ? tr('补充信息…', 'Add details…') : inEditor ? tr('如：第2行改名为检查结果；禁用第3行', 'Rename step 2 or disable step 3') : plan ? tr('继续修改，如把等待改成 3 秒', 'Change the wait to 3 seconds') : tr('例如：等待 2 秒，然后输出日志：完成', 'Wait 2 seconds, then log: Done')}
            onChange={e => setInput(e.target.value)} />
          <div className="flex items-center justify-between">
            <span className="text-slate-500">{inEditor ? tr('修改前会预览 · 不会运行','Preview changes before applying') : tr('仅生成草稿，需手动运行','Draft only · Run manually')}</span>
            <Button type="submit" variant="default" size="sm" disabled={!!busy || !input.trim()}>
              {busy && <Loader2 size={14} className="animate-spin" />}{inEditor ? tr('发送','Send') : plan ? tr('调整草稿','Refine draft') : tr('生成草稿','Draft workflow')}
            </Button>
          </div>
        </form>}
      </PopoverContent>
    </Popover>
  )
}
