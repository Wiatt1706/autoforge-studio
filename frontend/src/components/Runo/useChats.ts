import { useEffect, useRef, useState } from 'react'
import { api, type ArchitectResult } from '../../api/client'
import { useReplyProgress } from '../ui/LiveReply'

const key = 'runfold.runo.chats.v1'
type Model = 'default' | 'fast'
export interface Turn { user: string; assistant: string; runName?: string }
export interface Chat { id: string; draft: string; model: Model; turns: Turn[] }
interface History { current: string; chats: Chat[] }
const empty = (): Chat => ({
  id: crypto.getRandomValues(new Uint32Array(4)).join('-'), draft: '', model: 'default', turns: [],
})

function read(): History {
  try {
    const data = JSON.parse(localStorage.getItem(key) || 'null') as History | null
    if (data && Array.isArray(data.chats) && data.chats.some(c => c.id === data.current)
      && data.chats.every(c => typeof c.id === 'string' && typeof c.draft === 'string'
        && (c.model === 'default' || c.model === 'fast') && Array.isArray(c.turns)
        && c.turns.every(t => typeof t.user === 'string' && typeof t.assistant === 'string'
          && (t.runName === undefined || typeof t.runName === 'string')))) return data
  } catch { /* A private WebView can deny storage. Keep the session usable. */ }
  const chat = empty()
  return { current: chat.id, chats: [chat] }
}

export function useChats() {
  const [history, set] = useState(read)
  const [storageFailed, setStorageFailed] = useState(false)
  const [pending, setPending] = useState<{ id: string; user: string }>()
  // An old turn restored from storage must never reopen a confirmation.
  const [offer, setOffer] = useState<Turn>()
  const [proposals, setProposals] = useState<Record<string, NonNullable<ArchitectResult['workflow']>>>({})
  const [error, setError] = useState<{ id: string; message: string }>()
  const request = useRef<AbortController>()
  const stream = useReplyProgress()
  const chat = history.chats.find(c => c.id === history.current)!
  const latest = useRef(history)

  // Never serialize history in the input handler or on streaming deltas.
  useEffect(() => {
    latest.current = history
    const timer = setTimeout(save, 240)
    return () => clearTimeout(timer)
  }, [history])
  function save() {
    try {
      localStorage.setItem(key, JSON.stringify(latest.current))
      setStorageFailed(false)
    } catch { setStorageFailed(true) }
  }
  useEffect(() => {
    window.addEventListener('pagehide', save)
    return () => {
      request.current?.abort()
      window.removeEventListener('pagehide', save)
    }
  }, [])

  function update(change: (value: Chat) => Chat) {
    set(h => ({ ...h, chats: h.chats.map(c => c.id === chat.id ? change(c) : c) }))
  }
  function open(id?: string) {
    if (id) set(h => ({ ...h, current: id }))
    else {
      const fresh = empty()
      set(h => ({ chats: [fresh, ...h.chats], current: fresh.id }))
    }
  }
  function remove(id: string) {
    if (pending?.id === id) return
    const chats = history.chats.filter(c => c.id !== id)
    if (!chats.length) chats.push(empty())
    set({ chats, current: history.current === id ? chats[0].id : history.current })
    dismiss(id)
  }
  function dismiss(id: string) {
    setProposals(previous => {
      const next = { ...previous }
      delete next[id]
      return next
    })
  }
  async function send() {
    const user = chat.draft.trim()
    if (!user || request.current) return
    const ctrl = new AbortController()
    request.current = ctrl
    setPending({ id: chat.id, user })
    setOffer(undefined)
    setError(undefined)
    try {
      const result = await api.architectWorkspace(user, chat.turns, ctrl.signal, false,
        { home: true, modelRole: chat.model }, undefined, stream.update)
      if (ctrl.signal.aborted) return
      const runName = result.run_name
      const assistant = result.reply || (runName ? `请核对「${runName}」的流程和操作范围后再运行。` : '请从流程列表选择。')
      const turn = { user, assistant, runName }
      update(c => ({ ...c, draft: '', turns: [...c.turns, turn] }))
      if (runName && !result.workflow) setOffer(turn)
      const workflow = result.workflow
      if (workflow) setProposals(previous => ({ ...previous, [chat.id]: workflow }))
    } catch (e) {
      if (!ctrl.signal.aborted) setError({ id: chat.id, message: e instanceof Error ? e.message : '指令发送失败' })
    } finally {
      request.current = undefined
      stream.clear()
      setPending(undefined)
    }
  }

  return {
    chat, chats: history.chats, open, remove, send, storageFailed, save,
    runName: offer && chat.turns[chat.turns.length - 1] === offer ? offer.runName : undefined,
    clearOffer: () => setOffer(undefined),
    draft: (draft: string) => update(c => ({ ...c, draft })),
    append: (text: string) => update(c => ({ ...c, draft: (c.draft + text).slice(0, 2000) })),
    model: (model: Model) => update(c => ({ ...c, model })),
    busy: !!pending, pendingId: pending?.id, question: pending?.id === chat.id ? pending.user : undefined,
    progress: stream.progress, cancel: () => request.current?.abort(),
    error: error?.id === chat.id ? error.message : undefined,
    proposal: proposals[chat.id],
    dismiss: () => dismiss(chat.id),
  }
}
