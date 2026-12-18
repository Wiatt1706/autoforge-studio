import { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react'
import {
  ArrowLeft, CalendarClock, Check, ChevronDown, Database, GripVertical, History as Clock, Maximize,
  MessageSquare, Minus, Plus, Settings, Square, Workflow, X,
} from 'lucide-react'
import { api } from '../../api/client'
import { VoiceMicButton } from '../ui/VoiceMicButton'
import { Conversation, History } from './Conversation'
import { Resource } from './Resource'
import { native, useDock } from './useDock'
import { useChats } from './useChats'
import { useRun } from './useRun'
import type { Selection } from './Editor'
import './runo.css'

const Editor = lazy(() => import('./Editor'))
const Flows = lazy(() => import('./Library').then(m => ({ default: m.Flows })))
const RunPreview = lazy(() => import('./Library').then(m => ({ default: m.RunPreview })))
const RunDetails = lazy(() => import('./RunDetails'))
const Pools = lazy(() => import('./Library').then(m => ({ default: m.Pools })))
const Schedules = lazy(() => import('./Library').then(m => ({ default: m.Schedules })))
const app = new URL('./App.svg', import.meta.url).href
const mark = new URL('./Runfold.svg', import.meta.url).href
const tools = [
  ['flows', Workflow, '流程'], ['data', Database, '数据'], ['schedules', CalendarClock, '定时任务'],
] as const
type View = typeof tools[number][0] | 'chat' | 'history' | 'settings' | 'run'
type Level = 'boot' | 'orb' | 'input' | 'panel' | 'task'
type Menu = 'session' | 'tools' | 'model' | null

export default function RunoApp() {
  const [view, setView] = useState<View>('chat')
  const run = useRun(() => show('run'), view === 'run')
  const [level, setLevel] = useState<Level>(() => run.active ? 'task'
    : matchMedia('(prefers-reduced-motion: reduce)').matches ? 'input' : 'boot')
  const [menu, setMenu] = useState<Menu>(null)
  const [contentHeight, measure] = useState(0)
  const [selection, setSelection] = useState<Selection>()
  const [inspecting, inspect] = useState(false)
  const [editState, changed] = useState<'clean' | 'dirty' | 'saving'>('clean')
  const [query, setQuery] = useState('')
  const [focused, setFocused] = useState(false)
  const [dragging, setDragging] = useState(false)
  const [voice, setVoice] = useState<'idle' | 'listening' | 'transcribing'>('idle')
  const [voiceError, setVoiceError] = useState('')
  const [micKey, resetMic] = useState(0)
  const mic = useRef<HTMLButtonElement>(null)
  const input = useRef<HTMLTextAreaElement>(null)
  const panel = level === 'panel'
  const task = level === 'task'
  const open = panel || task || level === 'input'
  const recording = voice !== 'idle'
  const chats = useChats()
  const { draft, model } = chats.chat
  const empty = !chats.chat.turns.length && !chats.question && !chats.error
  const chatHeight = empty ? 402 : Math.min(746, Math.max(402, contentHeight + 222))
  const height = !panel || inspecting ? 746 : selection ? Math.min(682, Math.max(498, chatHeight))
    : view === 'chat' ? chatHeight + (run.banner ? 68 : 0)
    : view === 'settings' ? 480 : view === 'run' ? (run.status?.approval_id ? 556 : 484) : 572
  const dock = useDock(selection ? (inspecting ? 'inspector' : 'editor') : level === 'boot' ? 'orb' : level, height)

  useEffect(() => {
    document.title = 'Runfold · Runo'
    document.documentElement.classList.toggle('runo-native', !!native)
    document.documentElement.lang = 'zh-CN'
  }, [])
  useEffect(() => {
    if (level !== 'boot') return
    const timer = setTimeout(() => setLevel('input'), 1100)
    return () => clearTimeout(timer)
  }, [level])
  useEffect(() => {
    if (!menu) return
    const close = (e: PointerEvent) => {
      if (!(e.target as Element).closest('[aria-expanded],.rn-picker')) setMenu(null)
    }
    window.addEventListener('pointerdown', close)
    return () => window.removeEventListener('pointerdown', close)
  }, [menu])
  useEffect(() => {
    if (view === 'run' && !run.run) setView('chat')
  }, [view, run.run])
  useEffect(() => {
    if (!task || run.active) return
    const timer = setTimeout(() => setLevel('input'), 4200)
    return () => clearTimeout(timer)
  }, [task, run.active])
  useEffect(() => {
    if (level !== 'input' || draft.trim() || focused || dragging || recording || run.active || chats.busy) return
    const timer = setTimeout(() => setLevel('orb'), 12000)
    return () => clearTimeout(timer)
  }, [level, draft, focused, dragging, recording, run.active, chats.busy])
  useEffect(() => {
    if (!dragging) return
    const end = () => setDragging(false)
    window.addEventListener('pointerup', end)
    window.addEventListener('pointercancel', end)
    return () => {
      window.removeEventListener('pointerup', end)
      window.removeEventListener('pointercancel', end)
    }
  }, [dragging])
  useEffect(() => {
    if (editState === 'clean') return
    const warn = (e: BeforeUnloadEvent) => { e.preventDefault(); e.returnValue = true }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [editState])

  function releaseEditor() {
    if (editState === 'saving' || (editState === 'dirty' && !window.confirm('流程修改尚未保存，确定放弃修改？'))) return false
    setSelection(undefined)
    inspect(false)
    changed('clean')
    return true
  }
  function cancelVoice() {
    resetMic(n => n + 1)
    setVoice('idle')
  }
  function shrink(next: 'orb' | 'input') {
    if (!releaseEditor()) return
    setMenu(null)
    cancelVoice()
    input.current?.blur()
    setVoiceError('')
    setLevel(next === 'input' && run.active ? 'task' : next)
  }
  function show(next: View) {
    setMenu(null)
    if (selection && (next !== 'chat' || innerWidth < 850) && !releaseEditor()) return
    setQuery('')
    setLevel('panel')
    setView(next)
  }
  const flows = useCallback((filter: string) => {
    setMenu(null)
    if (selection && !releaseEditor()) return
    setQuery(filter)
    setLevel('panel')
    setView('flows')
  }, [selection, editState])
  function openChat(id?: string) {
    setMenu(null)
    if (selection && innerWidth < 850 && !releaseEditor()) return
    cancelVoice()
    chats.open(id)
    setView('chat')
    setLevel('panel')
    input.current?.focus()
  }
  function send() {
    if (recording || chats.busy || !draft.trim()) return
    if (selection && innerWidth < 850 && !releaseEditor()) return
    setVoiceError('')
    setMenu(null)
    setLevel('panel')
    setView('chat')
    void chats.send()
  }
  async function start(id: string, name: string, revision: string, pauseOnError: boolean) {
    cancelVoice()
    await run.start(id, name, revision, pauseOnError)
    chats.clearOffer()
    setMenu(null)
    setLevel('task')
  }
  useEffect(() => {
    function key(e: KeyboardEvent) {
      if (e.isComposing || e.defaultPrevented || e.key !== 'Escape' || e.repeat) return
      if (run.active) return run.stop()
      if (menu) return setMenu(null)
      if (recording) return cancelVoice()
      if (chats.busy) return chats.cancel()
      if (document.querySelector('[data-radix-popper-content-wrapper], [role="dialog"]')) return
      if (selection) return flows('')
      if (panel && view !== 'chat') return show('chat')
      shrink(panel ? 'input' : 'orb')
    }
    window.addEventListener('keydown', key)
    return () => window.removeEventListener('keydown', key)
  })

  const sending = !!chats.question
  const action = !open ? '展开输入框' : task ? run.active ? '停止任务' : '查看运行结果' : recording ? '结束收音'
    : sending ? '停止回复' : draft.trim() || panel ? '发送指令' : '收回悬浮球'
  const choices = <Resource load={api.assistantModels}>{models => <>
    {(['default', 'fast'] as const).map(role => <button className="rn-row rn-choice" key={role}
      disabled={!models[role]} aria-pressed={model === role} onClick={() => {
        chats.model(role)
        if (menu) setMenu(null)
        else show('chat')
      }}>
      <MessageSquare/><div><strong>{role === 'default' ? '默认模型' : '快速模型'}</strong>
        <small>{models[role] || '请先在工作台配置快速模型'}</small></div>{model === role && <Check/>}
    </button>)}
  </>}</Resource>
  return <main className="rn-stage" data-native={!!native}>
    <div ref={dock} className="rn-dock" role="region" aria-label="Runo 助手"
      data-level={level} data-view={view} data-editing={!!selection} data-voice={voice} data-active={run.active}
      onPointerDown={e => { if ((e.target as Element).closest('[data-grip]')) setDragging(true) }}>
      <div className="rn-surface"/>
      <header data-grip="" ref={node => { if (node) node.inert = !panel }}>
        {view !== 'chat' && <button aria-label="返回对话" onClick={() => show('chat')}><ArrowLeft/></button>}
        <button className="rn-title" aria-label="对话菜单" aria-expanded={menu === 'session'}
          onClick={() => setMenu(menu === 'session' ? null : 'session')}>
          <img src={mark} alt=""/><strong>Runo</strong><ChevronDown/>
        </button>
        <div>
          <button title="收回输入框" aria-label="收回输入框" onClick={() => shrink('input')}><Minus/></button>
          <button title="收回悬浮球" aria-label="收回悬浮球" onClick={() => shrink('orb')}><X/></button>
        </div>
      </header>
      {menu === 'session' && <div className="rn-picker rn-session">
        <button onClick={() => openChat()}><Plus/>新建对话</button>
        <button onClick={() => show('history')}><Clock/>历史对话</button>
        <button onClick={() => show('settings')}><Settings/>设置</button>
      </div>}
      {selection && <section className="rn-studio" aria-label="流程工作台">
        <Suspense fallback="正在加载工作台…">
          <Editor selection={selection} inspect={inspect} changed={changed}
            leave={() => selection.repairStepId ? releaseEditor() && setView('run') : flows('')}
            saved={() => {
              changed('clean'); inspect(false); setSelection(undefined)
              setView(selection.repairStepId ? 'run' : 'flows')
            }}/>
        </Suspense>
      </section>}
      <div className="rn-side">
        <div className="rn-content" ref={node => { if (node) node.inert = !panel }}>
          {panel && run.banner}
          {chats.storageFailed && <p role="alert">本地保存失败，关闭后可能丢失本次修改</p>}
          <section key={view} className="rn-panel" data-transcript="" aria-label="助手内容">
            {panel && <Suspense fallback="加载中…">
              {view === 'chat' && <Conversation key={chats.chat.id} chats={chats} flows={flows} measure={measure}
                preview={chats.runName && !selection ? <Suspense fallback="正在查找流程…">
                  <RunPreview target={{ name: chats.runName }} active={run.active} start={start}
                    choose={() => flows(chats.runName || '')}/>
                </Suspense> : undefined}/>}
              {view === 'history' && <History chats={chats} open={openChat}/>}
              {view === 'run' && <RunDetails key={run.run?.id} monitor={run} start={start} editing={!!selection}
                repair={(id, repairStepId) => { setSelection({ id, repairStepId }); inspect(true) }}/>}
              {view === 'flows' && <Flows query={query} active={run.active} start={start}
                edit={(id, summaries) => { setSelection({ id, summaries }); setView('chat') }}/>}
              {view === 'data' && <Pools/>}
              {view === 'schedules' && <Schedules/>}
              {view === 'settings' && <>
                <h3>当前会话模型</h3>
                {choices}
                <p>语音输入只转写到草稿，确认后再发送。对话和草稿保存在本机，历史对话中可逐条删除。</p>
                {native && <button className="rn-danger" onClick={() => {
                  if (releaseEditor()) { chats.save(); void native?.invoke('quit') }
                }}>退出 Runo</button>}
              </>}
            </Suspense>}
          </section>
        </div>
        <div className="rn-capsule">
          <div className="rn-controls" ref={node => { if (node) node.inert = !open || task }}>
            <span data-grip="" title="拖动"><GripVertical/></span>
            <button className="rn-expand" aria-label="展开当前对话" onClick={() => show('chat')}><Maximize/></button>
            <textarea ref={input} rows={1} aria-label="指令" autoComplete="off" maxLength={2000}
              placeholder={panel ? '输入消息，或用语音下达指令' : '想让 Runo 做什么？'}
              value={sending ? '' : draft} readOnly={recording || sending}
              onChange={e => chats.draft(e.target.value)}
              onClick={() => { if (!panel) show('chat') }}
              onFocus={() => setFocused(true)} onBlur={() => setFocused(false)}
              onKeyDown={e => {
                if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing && e.keyCode !== 229) {
                  e.preventDefault()
                  if (!e.repeat) send()
                }
              }}/>
            <button className="rn-plus" aria-label="常用工具" title="流程、数据和定时任务"
              aria-expanded={menu === 'tools'} onClick={() => setMenu(menu === 'tools' ? null : 'tools')}><Plus/></button>
            <button className="rn-model" aria-label="切换模型" aria-expanded={menu === 'model'} onClick={() => {
              if (!panel) show('chat')
              setMenu(menu === 'model' ? null : 'model')
            }}>
              {model === 'default' ? '自动' : '快速'}<ChevronDown/>
            </button>
            <VoiceMicButton key={micKey} buttonRef={mic} onStateChange={setVoice} className="rn-mic" compact
              disabled={sending} onError={msg => { setVoiceError(msg); setLevel('panel') }}
              onTranscript={text => { chats.append(text); setVoiceError(''); input.current?.focus() }}/>
          </div>
          {task && run.compact}
          {voiceError && <button role="alert" className="rn-notice" onClick={() => setVoiceError('')}>{voiceError}</button>}
          <button className="rn-orb" data-grip={!panel ? '' : undefined} aria-label={action} title={action}
            disabled={panel && !recording && !sending && (!draft.trim() || chats.busy)}
            onClick={e => {
              if (!open && run.active) setLevel('task')
              else if (!open) { setLevel('input'); requestAnimationFrame(() => input.current?.focus()) }
              else if (task) run.active ? run.stop() : show('run')
              else if (recording) mic.current?.click()
              else if (sending) { if (e.detail < 2) chats.cancel() }
              else if (draft.trim()) send()
              else shrink('orb')
            }}>
            <img className="rn-logo" src={app} alt=""/>
            {level === 'boot' && <img className="rn-mark" src={mark} alt=""/>}
            {open && ((task && run.active) || sending) ? <Square/> : recording && <span className="rn-wave"><i/><i/><i/><i/><i/></span>}
          </button>
        </div>
        {menu === 'model' && <div className="rn-picker" aria-label="当前会话模型">{choices}</div>}
        {menu === 'tools' && <nav className="rn-picker rn-tools" aria-label="常用工具">
          {tools.map(([key, Icon, label]) => <button key={key} aria-pressed={view === key}
            onClick={() => show(key)}><Icon/>{label}</button>)}
        </nav>}
      </div>
    </div>
  </main>
}
