import { AssistantText } from '../ui/AssistantText'
import { LiveReply, useReplyProgress } from '../ui/LiveReply'
import { t as tr } from '../../locale'
import { useEffect, useRef, useState } from 'react'
import { FoldGlyph } from '../ui/FoldGlyph'
import { RunfoldIcon } from '../ui/BrandIcons'
import { Clock3, Database, GitBranch, Loader2, Sparkles, X } from 'lucide-react'
import { api, type ArchitectResult, type WorkflowPlan } from '../../api/client'
import { editorContext, prepareEdit, resolveStepNames, type EditorChange } from './editorCommands'
import type { WorkflowStep } from '../../types'
import { Button } from '../ui/button'
import { LiveVoiceBanner, LiveVoiceButton } from '../ui/LiveVoiceControls'
import { VoiceMicButton } from '../ui/VoiceMicButton'
import { useLiveVoice } from '../../hooks/useLiveVoice'
import { PopoverAnchor } from '@radix-ui/react-popover'
import { Popover, PopoverContent, PopoverTrigger } from '../ui/popover'

interface Editor {
  steps: WorkflowStep[]
  selectedId: string | null
  apply: (change: EditorChange) => void
}

interface Props {
  editor?: Editor
  workflowId?: string
  workflowName?: string
  scriptCode?: string
  target?: string
  mobile?: boolean
  trigger?: React.ReactNode
  launcher?: { anchor: React.RefObject<HTMLButtonElement>; open: boolean; setOpen: (value: boolean) => void }
  align?: 'start' | 'center' | 'end'
  side?: 'top' | 'right' | 'bottom' | 'left'
  onApply: (plan: WorkflowPlan, replace: boolean) => void | Promise<void>
  onReplaceAll?: (plan: WorkflowPlan) => void | Promise<void>
  onCreateNew?: (result: ArchitectResult) => void | Promise<void>
  onOpenWorkflow?: (id: string) => void
  onRefreshWorkflows?: () => Promise<void>
}

const operators: Record<string, string> = { equals: '等于', contains: '包含', gt: '大于', lt: '小于' }

function describeStep({ type, params: p }: WorkflowStep) {
  switch (type) {
    case 'condition_if': return `${p.var_name} ${operators[p.op] || p.op} ${p.target}`
    case 'loop': return p.loop_mode === 'data_pool' ? `遍历表 ${p.pool_name}` : `${p.times} 次`
    case 'loop_list': return `遍历列表 ${p.selector || p.source_mode}`
    case 'wait': return `${p.ms} 毫秒`
    case 'set_var': return `${p.key} = ${p.value}`
    case 'web_extract': return `${p.selector} → ${p.save_to}`
    case 'web_input': return `${p.selector} ← ${p.text}`
    case 'ai_agent': return String(p.goal || '').slice(0, 60)
    case 'call_workflow': return `调用子流程 ${p.workflow_id}`
    case 'uia_click': return `${p.window_title} / ${p.control_name}`
    case 'uia_set_text': return `${p.window_title} / ${p.control_name} ← ${p.text}`
    case 'uia_get_text': return `${p.window_title} / ${p.control_name} → ${p.save_to}`
    default: return Object.values(p).filter(v => typeof v !== 'object').slice(0, 3).join(' · ')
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

export function WorkflowAssistant({
  target, mobile, editor, workflowId, workflowName, scriptCode,
  trigger, launcher, align, side,
  onApply, onReplaceAll, onCreateNew, onOpenWorkflow, onRefreshWorkflows,
}: Props) {
  const [pending, setPending] = useState<EditorChange>()
  const stream = useReplyProgress()
  const [reply, setReply] = useState('')
  const [source, setSource] = useState<'local' | 'ai'>('local')
  const [prior, setPrior] = useState<{ prompt: string; answer: string }[]>([])
  const inputRef = useRef<HTMLTextAreaElement>(null)
  const transcript = useRef<HTMLDivElement>(null)
  const [localOpen, setLocalOpen] = useState(false)
  const open = launcher?.open ?? localOpen
  const setOpen = launcher?.setOpen ?? setLocalOpen
  const [input, setInput] = useState('')
  const [request, setRequest] = useState('')
  const [error, setError] = useState('')
  const [architectRes, setArchitectRes] = useState<ArchitectResult>()
  const [busy, setBusy] = useState<'planning' | 'saving'>()
  const controller = useRef<AbortController>()
  const liveVoice = useLiveVoice({
    context: {
      existing_workflow_id: workflowId || '',
      existing_workflow_name: workflowName || '',
      existing_script_code: scriptCode || '',
      selected_step_hint: target || '',
      allow_mutations: true,
    },
    onControl: evt => {
      setError('')
      setRequest(`[${tr('语音控制', 'Voice control')}]`)
      setSource('local')
      setReply(evt.reply || tr('已执行打断控制。', 'Voice control applied.'))
    },
    onResult: (res, userText) => {
      setError('')
      setPending(undefined)
      if (reply) setPrior(items => [...items.slice(-3), { prompt: request, answer: reply }])
      setRequest(userText || `[${tr('持续语音', 'Live voice')}]`)
      setSource(res.source === 'local' ? 'local' : 'ai')
      setReply(res.reply)
      setArchitectRes(res)
      if (res.artifacts?.created_workflows?.length && onRefreshWorkflows) {
        void onRefreshWorkflows()
      }
    },
    onError: msg => setError(msg),
  })
  useEffect(() => () => controller.current?.abort(), [])

  useEffect(() => {
    if (transcript.current) transcript.current.scrollTop = transcript.current.scrollHeight
  }, [pending, request, reply, open, architectRes])

  useEffect(() => {
    if (open && !busy && !pending) inputRef.current?.focus()
  }, [busy, pending, open])

  function changeOpen(value: boolean) {
    if (busy === 'saving') return
    if (!value) {
      if (busy === 'planning') cancelPlanning()
      liveVoice.stop()
    }
    setOpen(value)
  }

  function cancelPlanning() {
    controller.current?.abort()
    stream.clear()
    setBusy(undefined)
  }

  function reset() {
    setPending(undefined)
    setReply('')
    stream.clear()
    setPrior([])
    controller.current?.abort()
    setArchitectRes(undefined)
    setRequest('')
    setInput('')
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
    const raw = input.trim()
    if (!raw || raw.length > 1800) {
      setError('输入内容不能为空且不超过 1800 字')
      return
    }
    const prompt = editor ? resolveStepNames(raw, editor.steps) : raw
    const abort = new AbortController()
    controller.current = abort
    setBusy('planning')
    setError('')
    try {
      const history = [
        ...prior,
        ...(request && reply ? [{ prompt: request, answer: reply }] : []),
      ].slice(-4).map(p => ({ user: p.prompt, assistant: p.answer }))

      const res = await api.architectWorkspace(
        prompt,
        history,
        abort.signal,
        true,
        {
          home: !editor,
          editor: editor ? editorContext(editor.steps, editor.selectedId) : undefined,
          existingWorkflowId: workflowId || '',
          existingWorkflowName: workflowName || '',
          existingScriptCode: scriptCode || '',
          selectedStepHint: target || '',
        }, undefined, stream.update
      )
      if (abort.signal.aborted) return

      if (reply) setPrior(items => [...items.slice(-3), { prompt: request, answer: reply }])
      setRequest(raw)
      setInput('')

      if (res.source === 'local' && res.commands && editor) {
        const change = prepareEdit(editor.steps, res.commands)
        setSource('local')
        setArchitectRes(undefined)
        setReply('')
        if (change.steps === change.base && !change.history) commit(change)
        else setPending(change)
        return
      }

      setSource(res.source === 'local' ? 'local' : 'ai')
      setPending(undefined)
      setReply(res.reply)
      setArchitectRes(res)
      if (res.artifacts.created_workflows.length && onRefreshWorkflows) {
        await onRefreshWorkflows()
      }
    } catch (e) {
      if (!abort.signal.aborted) setError((e as Error).message)
    } finally {
      if (!abort.signal.aborted) { stream.clear(); setBusy(undefined) }
    }
  }

  async function applyWorkflow(replaceSelection = false) {
    const wf = architectRes?.workflow
    if (!wf || busy) return
    setBusy('saving')
    try {
      const plan: WorkflowPlan = { name: wf.name, steps: wf.steps, draft: [], source: 'ai' }
      const mode = wf.apply_mode || (editor ? 'replace_current' : 'create_new')
      if (mode === 'create_new' && onCreateNew) {
        await onCreateNew(architectRes)
      } else if (mode === 'replace_current' && onReplaceAll && !replaceSelection) {
        await onReplaceAll(plan)
      } else {
        await onApply(plan, replaceSelection)
      }
      reset()
      setOpen(false)
    } catch (e) {
      setError((e as Error).message)
      setBusy(undefined)
    }
  }

  const wfDraft = architectRes?.workflow
  const applyMode = wfDraft?.apply_mode || (editor ? 'replace_current' : 'create_new')

  return (
    <Popover open={open} onOpenChange={changeOpen}>
      {launcher ? <PopoverAnchor virtualRef={launcher.anchor}/> : <PopoverTrigger asChild>
        {trigger || (
          <Button size="sm" variant="tonalBlue" className={mobile ? 'w-full h-11' : ''}>
            <Sparkles size={14} />{mobile ? tr('让工作站生成流程', 'Create with AI') : tr('AI 助手', 'AI assistant')}
          </Button>
        )}
      </PopoverTrigger>}
      <PopoverContent onCloseAutoFocus={launcher ? e => {
        e.preventDefault()
        launcher.anchor.current?.focus()
      } : undefined} align={align ?? (mobile ? 'center' : 'start')} side={side}
        className="workflow-assistant w-[420px] max-w-[94vw] max-h-[min(80dvh,var(--radix-popover-content-available-height))] overflow-auto p-4 text-xs space-y-3">
        <div className="flex items-center gap-2">
          <RunfoldIcon className="size-6 shrink-0"/>
          <strong className="text-sm truncate">
            {workflowName ? `${tr('AI 助手', 'AI')} · ${workflowName}` : tr('AI 助手', 'AI assistant')}
          </strong>
          <button className="ml-auto text-slate-500 shrink-0" disabled={busy === 'saving'} onClick={busy === 'planning' ? cancelPlanning : reset}>
            {busy === 'planning' ? tr('取消', 'Cancel') : tr('清空', 'Clear')}
          </button>
          <button aria-label={tr('关闭', 'Close')} disabled={busy === 'saving'} onClick={() => changeOpen(false)}><X size={16} /></button>
        </div>

        <p className="text-xs text-slate-500 leading-5">
          {editor
            ? (target ? tr(`已选中「${target}」。`, `Selected “${target}”. `) : '') + tr('可修改步骤、拆分子流程或添加定时任务。', 'Edit steps, extract a workflow or add a schedule.')
            : mobile ? tr('工作站 · ', 'Workspace · ') + (target || '') : tr('描述任务，生成流程、子流程和数据表。', 'Describe a task to create workflows and tables.')}
        </p>

        {!request && editor && (
          <div className="flex gap-1.5 flex-wrap">
            {[
              tr('预演当前流程', 'Preview current workflow'),
              tr('在后面追加等待2秒并记录日志', 'Wait 2 seconds and log the result'),
              tr('为当前流程拆出一个可复用的子流程并调用', 'Extract and call a reusable workflow'),
              tr('全部折叠', 'Collapse all'),
            ].map(example => (
              <button key={example} type="button" onClick={() => { setInput(example); inputRef.current?.focus() }}
                className="rounded-md border px-2 py-1 text-slate-600 hover:bg-blue-50">
                {example}
              </button>
            ))}
          </div>
        )}

        <div ref={transcript} data-transcript aria-live="polite" className="max-h-[36vh] overflow-auto space-y-2 break-words">
          {prior.map((item, i) => (
            <div key={i} className="text-slate-500 leading-5 space-y-1">
              <p className="text-right text-slate-600">{item.prompt}</p>
              <AssistantText value={item.answer}/>
            </div>
          ))}
          {request && <p className="ml-6 bg-blue-50 text-blue-900 p-2 rounded-lg whitespace-pre-wrap">{request}</p>}
          {reply && <AssistantText value={reply}/>}
          {busy === 'planning' && <>
            <p className="ml-6 bg-blue-50 text-blue-900 p-2 rounded-lg whitespace-pre-wrap">{input}</p>
            <LiveReply progress={stream.progress}/>
          </>}

          {architectRes && (
            <div className="space-y-1.5">
              {architectRes.execution && (
                <div className="rounded border border-slate-200 bg-slate-50 px-2 py-1 text-[11px] text-slate-700">
                  {architectRes.execution.success ? '即时执行完成' : '即时执行未完成'} · {architectRes.execution.steps_used} 步
                  （结构 {architectRes.execution.structure_only_steps} / 截图 {architectRes.execution.vision_frames_used}）
                </div>
              )}
              {architectRes.artifacts.created_tables.length > 0 && (
                <div className="flex flex-wrap gap-1">
                  {architectRes.artifacts.created_tables.map(tb => (
                    <span key={tb.id} className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-emerald-50 text-emerald-700 border border-emerald-200">
                      <Database size={11} />已建多维表：{tb.name} ({tb.row_count}行)
                    </span>
                  ))}
                </div>
              )}
              {architectRes.artifacts.created_workflows.length > 0 && (
                <div className="flex flex-wrap gap-1">
                  {architectRes.artifacts.created_workflows.map(sw => (
                    <button key={sw.id} type="button" onClick={() => onOpenWorkflow?.(sw.id)}
                      className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-violet-50 text-violet-700 border border-violet-200 hover:bg-violet-100">
                      <GitBranch size={11} />已建子流程：{sw.name} ({sw.step_count}步)
                    </button>
                  ))}
                </div>
              )}
              {architectRes.artifacts.planned_schedules.length > 0 && (
                <div className="flex flex-wrap gap-1">
                  {architectRes.artifacts.planned_schedules.map((sch, idx) => (
                    <span key={idx} className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-amber-50 text-amber-800 border border-amber-200">
                      <Clock3 size={11} />定时：{sch.name} ({sch.cron_expr || `${sch.interval_seconds}s`})
                    </span>
                  ))}
                </div>
              )}
            </div>
          )}

          {pending && (
            <>
              <p className="text-slate-500">{source === 'local' ? tr('本地快速操作', 'Local') : 'AI 操作'} · 预览</p>
              <ol className="space-y-1 text-slate-800">
                {pending.summary.map((item, i) => <li key={i}>{item}</li>)}
              </ol>
            </>
          )}

          {wfDraft && (
            <div className="space-y-2 pt-1">
              <div className="text-slate-500 font-medium">
                {applyMode === 'create_new' ? '新流程预览' : applyMode === 'append_current' ? '待追加步骤预览' : '流程更新预览'} · {wfDraft.name}
              </div>
              <Preview steps={wfDraft.steps} />
            </div>
          )}
        </div>

        {pending && (
          <div className="flex gap-2">
            <Button size="sm" variant={pending.destructive ? 'destructive' : 'brand'} onClick={confirmEdit}>
              {pending.destructive ? tr('确认删除并应用', 'Delete and apply') : tr('应用修改', 'Apply changes')}
            </Button>
            <Button size="sm" onClick={() => { setInput(request); setRequest(''); setPending(undefined); setError('') }}>
              {tr('返回修改', 'Revise')}
            </Button>
          </div>
        )}

        {wfDraft && !pending && (
          <div className="flex flex-wrap gap-2">
            <Button size="sm" variant="brand" disabled={!!busy} onClick={() => applyWorkflow(false)}>
              {mobile
                ? tr('保存到工作站', 'Save workflow')
                : applyMode === 'create_new'
                  ? '保存为新流程'
                  : applyMode === 'append_current'
                    ? (target ? `插入到「${target.slice(0, 10)}」后` : '追加到当前流程')
                    : '应用到当前流程'}
            </Button>
            {!mobile && editor && target && applyMode !== 'create_new' && (
              <Button size="sm" variant="outline" disabled={!!busy} onClick={() => applyWorkflow(true)}>
                {tr('替换选中步骤', 'Replace selection')}
              </Button>
            )}
          </div>
        )}

        {error && <p role="alert" className="text-rose-700">{error}</p>}

        {!pending && (
          <form className="space-y-2" onSubmit={e => { e.preventDefault(); if (!busy && input.trim()) void generate() }}>
            <LiveVoiceBanner live={liveVoice} compact />
            <textarea
              ref={inputRef}
              aria-label={tr('向 AI 助手描述需求', 'Describe your task')}
              onKeyDown={event => {
                if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
                  event.preventDefault()
                  event.currentTarget.form?.requestSubmit()
                }
              }}
              className="af-input w-full resize-y min-h-20 text-sm"
              value={input}
              disabled={!!busy}
              maxLength={1800}
              placeholder={editor
                ? tr('希望怎样调整当前流程？', 'How would you like to change this workflow?')
                : tr('描述任务、数据表或定时计划…', 'Describe a task, table or schedule…')}
              onChange={e => setInput(e.target.value)}
            />
            <div className="flex items-center justify-between gap-2">
              <span className="text-slate-500">{mobile ? tr('保存前可预览', 'Preview before saving') : tr('应用前可预览 · Ctrl+Z 撤销', 'Preview changes · Ctrl+Z to undo')}</span>
              <div className="flex items-center gap-1.5">
                <LiveVoiceButton live={liveVoice} compact disabled={!!busy} />
                <VoiceMicButton
                  compact
                  disabled={!!busy}
                  onTranscript={text => setInput(prev => (prev.trim() ? `${prev} ${text}` : text))}
                  onError={msg => setError(msg)}
                />
                <button className="send" type="submit" aria-label={tr('发送','Send')} title={tr('发送 (Enter)','Send (Enter)')} disabled={!!busy || !input.trim()}>
                  {busy === 'planning' ? <Loader2 size={16} className="animate-spin" /> : <FoldGlyph/>}
                </button>
              </div>
            </div>
          </form>
        )}
      </PopoverContent>
    </Popover>
  )
}
