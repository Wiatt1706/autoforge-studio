import { useLayoutEffect, useRef, useState } from 'react'
import { getSpeechCtor } from '../ui/VoiceMicButton'

const nameKey = 'runfold.runo.wakeName.v1'
export const validWakeName = (name: string) => /^[\p{Script=Han}a-zA-Z0-9]{2,10}$/u.test(name)
function savedName() {
  try {
    const stored = localStorage.getItem(nameKey)
    if (stored && validWakeName(stored)) return stored
  } catch { /* Keep the switch usable in private webviews. */ }
  return '如诺'
}

// Match an address at the start of an utterance, never a mention in the middle.
// Only validated letters and digits enter the expression. Leave the draft intact.
export function wakePhrase(name: string) {
  if (!validWakeName(name)) throw new Error('无效的唤醒名称')
  const gap = '[\\s，。！？、：,.!?:]*'
  const address = Array.from(name).join(gap)
  const end = /[a-z0-9]$/i.test(name) ? '(?![a-z0-9])' : ''
  return new RegExp('^' + gap + '(?:你' + gap + '好' + gap + ')?' + address + end + gap, 'iu')
}

const failures: Record<string, string> = {
  'not-allowed': '请允许麦克风权限，再开启语音唤醒。',
  'service-not-allowed': '当前环境不允许语音识别，可使用输入框的麦克风。',
  'audio-capture': '无法使用麦克风，请检查设备后重新开启。',
  'language-not-supported': '当前语音服务不支持中文识别。',
  network: '语音服务连接失败，请检查网络后重新开启。',
}

type Recognition = NonNullable<ReturnType<typeof getSpeechCtor>>
interface Callbacks {
  listening: (value: boolean) => void
  wake: (command: string) => void
  fail: (message: string) => void
}

// A browser can end a continuous recognition session even during silence.
// Never switch to a recorder or upload audio to the app while on standby.
export function listenForWake(Ctor: Recognition, name: string, callbacks: Callbacks) {
  const phrase = wakePhrase(name)
  let current: InstanceType<Recognition> | undefined
  let timer: ReturnType<typeof setTimeout>
  let shortEnds = 0

  function stop() {
    clearTimeout(timer)
    const rec = current
    if (!rec) return
    current = undefined
    rec.onstart = rec.onresult = rec.onend = rec.onerror = null
    try { rec.abort() } catch { /* Already disconnected. */ }
    callbacks.listening(false)
  }
  function fail(reason: string) {
    stop()
    callbacks.fail(failures[reason] || '语音唤醒已停止，请重新开启或使用输入框的麦克风。')
  }
  function start() {
    try {
      const rec = current = new Ctor()
      rec.continuous = true
      rec.interimResults = false
      rec.lang = 'zh-CN'
      const started = performance.now()
      rec.onstart = () => {
        if (current !== rec) return
        clearTimeout(timer)
        callbacks.listening(true)
      }
      rec.onresult = ({ results, resultIndex = 0 }) => {
        if (current !== rec || !results) return
        for (let i = resultIndex; i < results.length; i++) {
          if (results[i].isFinal === false) continue
          const text = results[i][0]?.transcript || ''
          const match = phrase.exec(text)
          if (!match) continue
          let command = text.slice(match[0].length).trim()
          for (let j = i + 1; j < results.length; j++) {
            if (results[j].isFinal !== false) command += results[j][0]?.transcript || ''
          }
          stop()
          callbacks.wake(command.trim())
          return
        }
      }
      rec.onend = () => {
        if (current !== rec) return
        stop()
        shortEnds = performance.now() - started < 1200 ? shortEnds + 1 : 0
        if (shortEnds >= 3) return fail('disconnected')
        timer = setTimeout(start, 350 * 2 ** shortEnds)
      }
      rec.onerror = ({ error }) => {
        if (current !== rec) return
        if (error === 'no-speech') rec.onend?.()
        else fail(error || '')
      }
      timer = setTimeout(() => fail('timeout'), 15000)
      rec.start()
    } catch { fail('unavailable') }
  }
  start()
  return stop
}

export function useWakeVoice(standby: boolean, onWake: (command: string) => void) {
  const Ctor = getSpeechCtor()
  const [name, setName] = useState(savedName)
  // Keep microphone consent local to this instance, even across same-origin tabs.
  const [enabled, enable] = useState(false)
  const [listening, setListening] = useState(false)
  const [error, setError] = useState('')
  const [unsaved, setUnsaved] = useState(false)
  const wake = useRef(onWake)
  useLayoutEffect(() => { wake.current = onWake }, [onWake])

  useLayoutEffect(() => {
    if (!Ctor || !enabled || !standby) return
    let release: (() => void) | undefined
    let frame = 0
    const pause = () => {
      cancelAnimationFrame(frame)
      frame = 0
      release?.()
      release = undefined
    }
    const sync = () => {
      if (document.hidden) return pause()
      // The orb's pointerup can transiently restore standby just before a click opens it.
      if (frame || release) return
      frame = requestAnimationFrame(() => {
        frame = 0
        if (document.hidden) return
        release = listenForWake(Ctor, name, {
          listening: setListening,
          wake: command => wake.current(command),
          fail: message => { enable(false); setError(message) },
        })
      })
    }
    document.addEventListener('visibilitychange', sync)
    window.addEventListener('pagehide', pause)
    window.addEventListener('pageshow', sync)
    sync()
    return () => {
      document.removeEventListener('visibilitychange', sync)
      window.removeEventListener('pagehide', pause)
      window.removeEventListener('pageshow', sync)
      pause()
    }
  }, [Ctor, enabled, standby, name])

  function rename(value: string) {
    if (!validWakeName(value) || value === name) return
    setName(value)
    try {
      localStorage.setItem(nameKey, value)
      setUnsaved(false)
    } catch { setUnsaved(true) }
  }
  function toggle() {
    setError('')
    enable(!enabled)
  }
  return { enabled, listening, name, supported: !!Ctor,
    error, unsaved, rename, toggle }
}
