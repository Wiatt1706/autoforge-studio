import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { stripMarkdownForSpeech } from '../../utils/speech'
import { getSpeechCtor, type VoiceState } from '../ui/VoiceMicButton'
import type { Chat } from './useChats'
import { useWakeVoice } from './useWakeVoice'
import { createVoiceSession, type VoiceSnapshot, type VoiceSubmit } from './voiceSession'

// Standby recognition, one-shot dictation and playback never own audio
// simultaneously. An explicit send is still required after dictation.
export function useVoice(options: {
  standby: boolean
  inChat: boolean
  chat: Chat
  open: () => void
  append: (text: string) => void
  submit: VoiceSubmit
  report: (reason: string) => void
}) {
  const [state, setState] = useState<VoiceState>('idle')
  const [key, reset] = useState(0)
  const [quick, setQuick] = useState(false)
  const mic = useRef<HTMLButtonElement>(null)
  const [read, setRead] = useState(false)
  const supported = !!window.speechSynthesis && typeof SpeechSynthesisUtterance === 'function'
  const { chat, inChat } = options
  const recording = quick || state !== 'idle'
  const latest = useRef(options)
  useLayoutEffect(() => { latest.current = options })
  const [snapshot, publish] = useState<VoiceSnapshot>({ phase: 'idle', interim: '' })
  const [session] = useState(() => createVoiceSession(
    (text, signal) => latest.current.submit(text, signal), publish, reason => latest.current.report(reason),
  ))
  const active = snapshot.phase !== 'idle'
  const liveSupported = supported && !!getSpeechCtor()
  const previous = useRef({ chat, active })
  useLayoutEffect(() => session.stop, [session, chat.id, inChat])

  useEffect(() => {
    const prev = previous.current
    previous.current = { chat, active }
    // Never read restored history, replies in the background or old sessions.
    if (active || prev.active || !read || !supported || !inChat || recording || document.hidden ||
      chat.id !== prev.chat.id || chat.turns.length <= prev.chat.turns.length) return
    const text = stripMarkdownForSpeech(chat.turns[chat.turns.length - 1].assistant)
    if (!text) return
    const speech = new SpeechSynthesisUtterance(text)
    speech.lang = /[\u4e00-\u9fff]/.test(text) ? 'zh-CN' : 'en-US'
    const stop = () => speechSynthesis.cancel()
    speechSynthesis.speak(speech)
    document.addEventListener('visibilitychange', stop)
    return () => { document.removeEventListener('visibilitychange', stop); stop() }
  }, [chat, inChat, recording, read, supported, active])

  const cancel = useCallback(() => {
    session.stop()
    setQuick(false)
    reset(n => n + 1)
    setState('idle')
  }, [session])
  const onStateChange = useCallback((next: VoiceState) => {
    setState(next)
    if (next === 'idle' || next === 'transcribing') setQuick(false)
  }, [])
  function activate(command = '') {
    options.open()
    if (command) options.append(command)
    else setQuick(true)
  }
  const wake = useWakeVoice(options.standby && !recording && !active, activate)
  useEffect(() => {
    if (!quick) return
    // Let the standby recognizer release its input before opening a new one.
    const raf = requestAnimationFrame(() => mic.current?.click())
    // A MediaRecorder fallback has no automatic end-of-speech event.
    const timeout = setTimeout(cancel, 15000)
    return () => { cancelAnimationFrame(raf); clearTimeout(timeout) }
  }, [quick, cancel])
  useLayoutEffect(() => {
    if (!recording && !active) return
    const hide = () => { if (document.hidden) cancel() }
    document.addEventListener('visibilitychange', hide)
    window.addEventListener('pagehide', cancel)
    return () => {
      document.removeEventListener('visibilitychange', hide)
      window.removeEventListener('pagehide', cancel)
    }
  }, [recording, active, cancel])
  return {
    state, recording, wake, cancel, activate, key, supported, read, toggleRead: () => setRead(v => !v),
    live: {
      ...snapshot, active, supported: liveSupported, stop: session.stop, interrupt: session.interrupt,
      start: () => {
        if (liveSupported && inChat && !recording && !document.hidden) session.start()
      },
    },
    finish: () => state === 'listening' ? mic.current?.click() : cancel(),
    micProps: {
      buttonRef: mic, onStateChange,
      onTranscript: options.append,
      onError: (reason: string) => { setQuick(false); options.report(reason) },
    },
  }
}
