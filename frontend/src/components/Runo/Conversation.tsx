import { memo, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { MessageSquare, Workflow } from 'lucide-react'
import { api } from '../../api/client'
import { AssistantText } from '../ui/AssistantText'
import { LiveReply } from '../ui/LiveReply'
import { message } from './Resource'
import type { Turn, useChats } from './useChats'

type Chats = ReturnType<typeof useChats>

export function History({ chats, open }: { chats: Chats; open: (id: string) => void }) {
  const [confirm, setConfirm] = useState('')
  return <>
    <h3>历史对话</h3>
    {chats.chats.map(c => <div className="rn-row" key={c.id}>
      <MessageSquare/>
      <div><strong>{c.turns[0]?.user.slice(0, 35) || '新对话'}</strong>
        <small>{c.turns.length} 轮{c.draft && ' · 有草稿'}{chats.pendingId === c.id && ' · 正在回复'}</small>
      </div>
      <button onClick={() => open(c.id)}>{c.id === chats.chat.id ? '当前' : '打开'}</button>
      <button className="rn-danger" disabled={chats.pendingId === c.id}
        onClick={() => confirm === c.id ? chats.remove(c.id) : setConfirm(c.id)}>
        {confirm === c.id ? '确认删除' : '删除'}
      </button>
    </div>)}
  </>
}

const Exchange = memo(function Exchange({ turn, flows, preview }: {
  turn: Turn; flows: (query: string) => void; preview?: ReactNode
}) {
  return <>
    <div className="rn-bubble">{turn.user}</div>
    <div className="rn-reply">
      <AssistantText value={turn.assistant}/>
      {preview ?? (turn.runName !== undefined && <button onClick={() => flows(turn.runName || '')}><Workflow/>查看流程</button>)}
    </div>
  </>
})

export function Conversation({ chats, flows, measure, preview }: {
  chats: Chats; flows: (query: string) => void; measure: (height: number) => void; preview?: ReactNode
}) {
  const { turns } = chats.chat
  const [limit, setLimit] = useState(30)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const host = useRef<HTMLDivElement>(null)
  // The transcript has intrinsic height. Ignore intermediate widths during a
  // morph so one line wrapping never restarts an in-progress animation.
  useLayoutEffect(() => {
    const thread = host.current!
    const dock = thread.closest('.rn-dock')!
    let timer: number
    const observer = new ResizeObserver(([entry]) => {
      const expected = Math.min(452, innerWidth - 28) - (innerWidth <= 510 ? 28 : 40)
      if (Math.abs(entry.contentRect.width - expected) > 8 || dock.hasAttribute('data-moving')) return
      clearTimeout(timer)
      timer = window.setTimeout(() => measure(Math.ceil(entry.contentRect.height)), 90)
    })
    observer.observe(thread)
    return () => { clearTimeout(timer); observer.disconnect() }
  }, [measure])
  useLayoutEffect(() => {
    const panel = host.current!.parentElement!
    panel.scrollTop = panel.scrollHeight
    // A restored thread may mount while the input is still growing into a
    // panel. Re-anchor once when the dock has settled at its final size.
    const dock = panel.closest('.rn-dock')!
    const observer = new MutationObserver(() => {
      if (!dock.hasAttribute('data-moving')) {
        panel.scrollTop = panel.scrollHeight
        measure(Math.ceil(host.current!.getBoundingClientRect().height))
        observer.disconnect()
      }
    })
    observer.observe(dock, { attributes: true, attributeFilter: ['data-moving'] })
    return () => observer.disconnect()
  }, [turns, chats.question, measure])
  const proposal = chats.proposal
  return <div className="rn-transcript" ref={host}>
    {turns.length > limit && <button onClick={() => setLimit(n => n + 30)}>显示更早消息</button>}
    {!turns.length && !chats.question && !chats.error && <div className="rn-empty rn-welcome">
      <div className="rn-flight" aria-hidden="true"><i/><i/><i/></div>
      <h2>今天想完成什么？</h2>
      <button onClick={() => flows('')}><Workflow/>查看流程</button>
    </div>}
    {turns.slice(-limit).map((turn, i) =>
      <Exchange key={Math.max(0, turns.length - limit) + i} turn={turn} flows={flows}
        preview={turn === turns[turns.length - 1] ? preview : undefined}/>)}
    {proposal && <div className="rn-preview">
      <strong>{proposal.name} · {proposal.steps.length} 个主步骤</strong>
      <p>{proposal.description}</p>
      {error && <p role="alert">{error}</p>}
      <div className="rn-actions">
        <button onClick={chats.dismiss} disabled={saving}>忽略</button>
        <button disabled={saving} onClick={async () => {
          setSaving(true)
          try {
            const created = await api.createWorkflow({ name: proposal.name, description: proposal.description,
              steps: proposal.steps, script_code: proposal.script_code, mode: 'steps' })
            chats.dismiss()
            flows(created.name)
          } catch (e) { setError(message(e)) }
          finally { setSaving(false) }
        }}>另存为新流程</button>
      </div>
    </div>}
    {chats.question && <><div className="rn-bubble">{chats.question}</div><LiveReply progress={chats.progress}/></>}
    {chats.error && <p role="alert">{chats.error}</p>}
  </div>
}
