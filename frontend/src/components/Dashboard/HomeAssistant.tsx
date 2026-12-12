import { useEffect, useRef, useState } from 'react'
import { ArrowUp, Loader2, Plus, Sparkles, Play } from 'lucide-react'
import { api, type WorkflowPlan } from '../../api/client'
import type { Workflow, WorkflowStep } from '../../types'
import { Button } from '../ui/button'

type Props = {
  workflows: Workflow[]
  refresh: () => Promise<void>
  open: (id: string) => void
  run: (workflow: Workflow) => Promise<boolean>
}

function Preview({ steps }: { steps: WorkflowStep[] }) {
  return <ol className="space-y-1 border-l border-blue-100 pl-3">
    {steps.map(step => <li key={step.id}>
      <span className="font-medium">{step.name} </span>
      <span className="text-zinc-500 break-all">{step.type === 'wait' ? step.params.ms + ' 毫秒' :
        Object.entries(step.params).filter(([key]) => !['window_state','on_item_error','loop_mode','cond_type'].includes(key))
          .map(([,value]) => String(value)).join(' · ')}</span>
      {!!step.children.length && <Preview steps={step.children} />}
      {!!step.else_children.length && <><span>否则</span><Preview steps={step.else_children} /></>}
    </li>)}
  </ol>
}

export function HomeAssistant({ workflows, refresh, open, run }: Props) {
  const [input, setInput] = useState('')
  const [messages, setMessages] = useState<string[]>([])
  const [context, setContext] = useState('')
  const [plan, setPlan] = useState<WorkflowPlan>()
  const [matches, setMatches] = useState<Workflow[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const log = useRef<HTMLDivElement>(null)
  const request = useRef<AbortController>()
  useEffect(() => () => request.current?.abort(), [])
  useEffect(() => {
    if (log.current) log.current.scrollTop = log.current.scrollHeight
  }, [messages, matches, busy])

  function reset() {
    setMessages([])
    setPlan(undefined)
    setMatches([])
    setInput('')
    setContext('')
    setError('')
  }

  async function send() {
    const text = input.trim()
    if (!text || busy) return
    setError('')
    setMatches([])
    setInput('')
    const answer = (reply: string) => setMessages(old => [...old, text, reply])
    setBusy(true)
    request.current = new AbortController()
    const prompt = context + text
    try {
      const result = await api.planHome(prompt, plan?.draft, request.current.signal)
      if ('run_name' in result) {
        const term = result.run_name.toLowerCase()
        const exact = workflows.filter(w => w.name.toLowerCase() === term)
        const found = exact.length ? exact : workflows.filter(w => w.name.toLowerCase().includes(term))
        setContext('')
        setPlan(undefined)
        setMatches(found)
        answer(found.length ? '请选择要运行的流程' : '没有找到匹配流程，输入「运行流程」查看全部。')
      } else if ('question' in result) {
        setContext((prompt + '\n' + result.question + '\n').slice(-1200))
        answer(result.question)
      } else {
        setContext('')
        const name = plan?.name || result.name
        setPlan({...result, name})
        answer((result.source === 'local' ? '本地生成' : 'AI 生成') + ' · ' + name)
      }
    } catch (e: any) {
      setInput(text)
      setError(e.message)
    } finally { setBusy(false) }
  }

  async function save() {
    if (!plan || busy || !plan.name.trim()) return
    setBusy(true)
    setError('')
    try {
      const w = await api.createWorkflow({ name: plan.name.trim(), steps: plan.steps, mode: 'steps' })
      setPlan(undefined)
      setMatches([w])
      setMessages(old => [...old, '创建流程', '已保存，可编辑或运行'])
      await refresh()
    } catch (e: any) { setError(e.message) }
    finally { setBusy(false) }
  }

  async function launch(w: Workflow) {
    setBusy(true)
    try {
      if (await run(w)) {
        setMatches([])
        setMessages(old => [...old, '运行「' + w.name + '」', '已启动，按 F12 可停止'])
      }
    } finally { setBusy(false) }
  }

  return <section className="orlume-landscape rounded-3xl border border-blue-100 p-5 sm:p-7 shadow-sm">
    <div className="flex items-center justify-between gap-2 mb-4">
      <h1 className="flex items-center gap-3 text-lg font-semibold tracking-tight text-zinc-900">
        <span className="grid place-items-center size-9 bg-blue-600 text-white rounded-xl"><Sparkles size={19} /></span>
        AI 流程助手
      </h1>
      <Button variant="ghost" className="bg-white/85" size="sm" onClick={reset} disabled={busy}><Plus size={14} />新对话</Button>
    </div>
    <div ref={log} role="log" className="max-h-72 overflow-y-auto text-[13px] text-zinc-700 space-y-3">
      {messages.map((m,i) => <p key={i} className={i%2 ? 'break-words' : 'ml-auto w-fit max-w-[85%] break-words rounded-2xl rounded-br-sm px-4 py-2 bg-blue-600 text-white'}>{m}</p>)}
      {plan && !context && <div className="rounded-xl p-3 bg-white border border-zinc-200 space-y-3">
        <Preview steps={plan.steps} />
        <div className="flex gap-2">
          <input aria-label="流程名称" className="af-input min-w-0" maxLength={48} value={plan.name} onChange={e => setPlan({...plan, name:e.target.value})}/>
          <Button variant="brand" size="sm" disabled={busy || !plan.name.trim()} onClick={save}>创建流程</Button>
        </div>
      </div>}
      {matches.map(w => <div key={w.id} className="flex items-center gap-2 rounded-xl border border-blue-100 bg-white px-3 py-2">
        <button className="text-left flex-1 truncate hover:text-blue-600" onClick={() => open(w.id)}>{w.name} · {w.mode === 'script' ? '脚本' : w.steps.length + ' 步'}{matches.length > 1 && ' · ' + w.id.slice(0,6)}</button>
        <Button size="sm" variant="outline" onClick={() => open(w.id)}>编辑</Button>
        <Button size="sm" variant="brand" disabled={busy} onClick={() => launch(w)}><Play size={13}/>确认运行</Button>
      </div>)}
      {busy && <Loader2 className="animate-spin text-blue-600" size={16}/>}
      {error && <p role="alert" className="text-red-600">{error}</p>}
    </div>
    <div className="mt-3 flex items-end gap-2 rounded-2xl border border-zinc-200 bg-white p-3 shadow-sm focus-within:border-blue-400 focus-within:ring-2 ring-blue-100">
      <textarea aria-label="描述流程" rows={2} value={input} disabled={busy} maxLength={Math.max(0,1600-context.length)}
        placeholder={context ? '补充信息…' : plan ? '继续调整，例如把等待改成 3 秒' : '想自动完成什么？描述步骤，或输入「运行 + 流程名」'}
        className="flex-1 min-w-0 resize-none bg-transparent p-1 text-sm outline-none"
        onChange={e => setInput(e.target.value)} onKeyDown={e => {
          if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); void send() }
        }}/>
      <button aria-label="发送" onClick={send} disabled={busy || !input.trim()} className="grid place-items-center size-9 rounded-xl bg-blue-600 hover:bg-blue-700 disabled:bg-zinc-200 text-white"><ArrowUp size={19}/></button>
    </div>
    {!messages.length && <div className="mt-3 flex flex-wrap gap-2">
      {['全屏打开 https://example.com', '等待 2 秒，然后输出日志：完成', '运行流程'].map(t =>
        <button key={t} disabled={busy} className="rounded-full border border-zinc-200 bg-white/80 px-3 py-1.5 text-xs text-zinc-600 hover:border-blue-300 hover:text-blue-600" onClick={() => setInput(t)}>{t}</button>)}
    </div>}
  </section>
}
