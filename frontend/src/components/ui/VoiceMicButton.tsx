import { useEffect, useRef, useState } from 'react'
import { Loader2, Mic, Square } from 'lucide-react'
import { api, type Connection } from '../../api/client'
import { t } from '../../locale'

interface SpeechRecognitionLike {
  lang: string
  interimResults: boolean
  continuous: boolean
  onstart?: (() => void) | null
  onresult: ((ev: {
    resultIndex?: number
    results?: ArrayLike<ArrayLike<{ transcript?: string }> & { isFinal?: boolean }>
  }) => void) | null
  onerror: ((ev: { error?: string }) => void) | null
  onend: (() => void) | null
  start: () => void
  stop: () => void
  abort: () => void
}

export type VoiceState = 'idle' | 'starting' | 'listening' | 'transcribing'

const VOICE_AUTO_SEND_KEY = 'runfold.voiceAutoSend'

export function useVoiceAutoSend(): [boolean, () => void] {
  const [enabled, setEnabled] = useState<boolean>(() => {
    try {
      return typeof window !== 'undefined' && window.localStorage?.getItem(VOICE_AUTO_SEND_KEY) === '1'
    } catch {
      return false
    }
  })

  const toggle = () => {
    setEnabled((prev) => {
      const next = !prev
      try {
        window.localStorage?.setItem(VOICE_AUTO_SEND_KEY, next ? '1' : '0')
      } catch {
        // ignore storage restrictions
      }
      return next
    })
  }

  return [enabled, toggle]
}

export interface VoiceMicButtonProps {
  onStateChange?: (state: VoiceState) => void
  buttonRef?: React.Ref<HTMLButtonElement>
  onTranscript: (text: string) => void
  onError?: (msg: string) => void
  disabled?: boolean
  className?: string
  compact?: boolean
  target?: Connection
}

export function getSpeechCtor(): (new () => SpeechRecognitionLike) | null {
  if (typeof window === 'undefined') return null
  const w = window as unknown as Record<string, unknown>
  return (w.SpeechRecognition || w.webkitSpeechRecognition || null) as (new () => SpeechRecognitionLike) | null
}

/**
 * Dual-track voice input button:
 * 1) Uses browser Web Speech API when reachable for instant zero-cost transcription.
 * 2) Automatically fails over to MediaRecorder + /api/workflows/transcribe on network, permission-service, or `audio-capture` errors,
 *    with OS audio-device diagnostics when no browser microphone can be acquired.
 */
export function VoiceMicButton({
  onStateChange,
  buttonRef,
  onTranscript,
  onError,
  disabled = false,
  className = '',
  compact = false,
  target,
}: VoiceMicButtonProps) {
  const [state, setState] = useState<VoiceState>('idle')
  useEffect(() => { onStateChange?.(state) }, [state, onStateChange])
  const [hint, setHint] = useState<string | null>(null)
  const recognitionRef = useRef<SpeechRecognitionLike | null>(null)
  const recorderRef = useRef<MediaRecorder | null>(null)
  const streamRef = useRef<MediaStream | null>(null)
  const transcription = useRef<AbortController>()
  const chunksRef = useRef<Blob[]>([])
  const preferRecorderRef = useRef(false)
  const mountedRef = useRef(true)

  const cleanupStreams = () => {
    transcription.current?.abort()
    try {
      recognitionRef.current?.abort()
    } catch {
      // ignore
    }
    recognitionRef.current = null
    if (recorderRef.current && recorderRef.current.state !== 'inactive') {
      try {
        recorderRef.current.stop()
      } catch {
        // ignore
      }
    }
    recorderRef.current = null
    streamRef.current?.getTracks().forEach((tr) => tr.stop())
    streamRef.current = null
    chunksRef.current = []
  }

  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
      cleanupStreams()
    }
  }, [])

  const reportError = (msg: string) => {
    if (!mountedRef.current) return
    setHint(msg)
    onError?.(msg)
    setTimeout(() => {
      if (mountedRef.current) setHint((prev) => (prev === msg ? null : prev))
    }, 5500)
  }

  const diagnoseMicFailure = async (err: unknown): Promise<string> => {
    const errName = err instanceof DOMException ? err.name : (err as { name?: string })?.name || ''
    const osProbe = await api.getAudioDevices(target).catch(() => null)
    const osCount = osProbe?.count ?? -1
    const osDevName = osProbe?.devices?.[0]?.name || ''

    if (typeof window !== 'undefined' && !window.isSecureContext && !navigator.mediaDevices?.getUserMedia) {
      return t(
        '当前非 localhost / HTTPS 安全环境，浏览器禁止调用麦克风；请改用 localhost 访问或直接使用系统键盘语音输入',
        'Microphone requires HTTPS or localhost; open via localhost or use system keyboard dictation'
      )
    }
    if (osCount === 0 || errName === 'NotFoundError' || errName === 'DevicesNotFoundError') {
      return t(
        '未检测到可用麦克风（系统录音设备为 0），请接入耳麦或在系统「设置 → 声音 → 输入」中启用录音设备',
        'No microphone found (0 active input devices); check sound input settings'
      )
    }
    if (errName === 'NotAllowedError' || errName === 'PermissionDeniedError' || errName === 'SecurityError') {
      return t(
        '麦克风权限被拒绝：请在浏览器地址栏左侧允许访问麦克风，并在 Windows「隐私 → 麦克风」中允许应用访问',
        'Microphone permission denied in browser or OS privacy settings'
      )
    }
    if (errName === 'NotReadableError' || errName === 'TrackStartError' || errName === 'AbortError') {
      return osDevName
        ? t(
            `录音设备「${osDevName}」正被其他软件占用或驱动繁忙，请关闭冲突应用后重试`,
            `Microphone "${osDevName}" is busy or unavailable; close conflicting apps and retry`
          )
        : t(
            '录音设备正被其他程序占用或音频驱动繁忙，请检查系统声音输入设置后重试',
            'Microphone is busy or audio driver failed; check sound settings'
          )
    }
    return t(`无法启动录音采集 (${errName || 'audio-capture'})`, `Audio capture failed (${errName || 'audio-capture'})`)
  }

  const startMediaRecorder = async (fromFallback = false) => {
    setState('starting')
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === 'undefined') {
      const msg = await diagnoseMicFailure(new DOMException('Unavailable', 'SecurityError'))
      if (mountedRef.current) setState('idle')
      reportError(msg)
      return
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      if (!mountedRef.current) {
        stream.getTracks().forEach((tr) => tr.stop())
        return
      }
      streamRef.current = stream
      chunksRef.current = []
      const mimeType = MediaRecorder.isTypeSupported('audio/webm;codecs=opus')
        ? 'audio/webm;codecs=opus'
        : MediaRecorder.isTypeSupported('audio/webm')
          ? 'audio/webm'
          : ''
      const rec = mimeType ? new MediaRecorder(stream, { mimeType }) : new MediaRecorder(stream)
      recorderRef.current = rec
      rec.ondataavailable = (ev) => {
        if (ev.data && ev.data.size > 0) chunksRef.current.push(ev.data)
      }
      rec.onstop = async () => {
        const blobs = chunksRef.current.slice()
        const resolvedMime = rec.mimeType || mimeType || 'audio/webm'
        stream.getTracks().forEach((tr) => tr.stop())
        streamRef.current = null
        recorderRef.current = null
        chunksRef.current = []
        if (!mountedRef.current) return
        if (!blobs.length) {
          setState('idle')
          return
        }
        setState('transcribing')
        const ctrl = new AbortController()
        transcription.current = ctrl
        try {
          const audioBlob = new Blob(blobs, { type: resolvedMime })
          const ext = resolvedMime.includes('mp4') ? 'm4a' : resolvedMime.includes('ogg') ? 'ogg' : 'webm'
          const res = await api.transcribeAudio(audioBlob, `voice.${ext}`, target,
            AbortSignal.any([ctrl.signal, AbortSignal.timeout(60000)]))
          const text = (res.text || '').trim()
          if (!mountedRef.current) return
          if (text) onTranscript(text)
          else reportError(t('未识别到清晰语音，请重试', 'No speech detected, please try again'))
        } catch (err) {
          reportError(err instanceof Error ? err.message : t('语音转写失败', 'Voice transcription failed'))
        } finally {
          transcription.current = undefined
          if (mountedRef.current) setState('idle')
        }
      }
      rec.start()
      setState('listening')
      if (fromFallback) {
        setHint(t('已切换至 AI 录音模式，说完点击停止', 'Switched to AI audio recording; click stop when done'))
        setTimeout(() => {
          if (mountedRef.current) setHint(null)
        }, 3000)
      }
    } catch (err) {
      streamRef.current?.getTracks().forEach((tr) => tr.stop())
      streamRef.current = null
      setState('idle')
      const msg = await diagnoseMicFailure(err)
      reportError(msg)
    }
  }

  const startSpeechRecognition = () => {
    const Ctor = getSpeechCtor()
    if (!Ctor) return false
    try {
      const rec = new Ctor()
      rec.lang = navigator.language?.toLowerCase().startsWith('en') ? 'en-US' : 'zh-CN'
      rec.interimResults = false
      rec.continuous = false
      let gotResult = false

      rec.onresult = (ev) => {
        if (!mountedRef.current) return
        const results = ev.results
        if (!results) return
        const parts: string[] = []
        for (let i = 0; i < results.length; i += 1) {
          const item = results[i]
          if (item && item[0]?.transcript) parts.push(item[0].transcript)
        }
        const text = parts.join(' ').trim()
        if (text) {
          gotResult = true
          onTranscript(text)
        }
      }

      rec.onerror = (ev) => {
        if (!mountedRef.current || recognitionRef.current !== rec) return
        const code = ev.error || ''
        recognitionRef.current = null
        try {
          rec.abort()
        } catch {
          // ignore
        }
        if (code === 'network' || code === 'service-not-allowed' || code === 'audio-capture') {
          preferRecorderRef.current = true
          if (!gotResult) {
            setState('starting')
            setTimeout(() => {
              if (mountedRef.current) void startMediaRecorder(true)
            }, 60)
          } else setState('idle')
          return
        }
        if (code === 'not-allowed') {
          void diagnoseMicFailure(new DOMException('Denied', 'NotAllowedError')).then(reportError)
        } else if (code !== 'aborted' && code !== 'no-speech') {
          reportError(t(`语音识别异常 (${code})`, `Speech error (${code})`))
        }
        setState('idle')
      }

      rec.onend = () => {
        if (recognitionRef.current !== rec) return
        recognitionRef.current = null
        if (mountedRef.current) {
          setState((prev) => (prev === 'listening' ? 'idle' : prev))
        }
      }

      recognitionRef.current = rec
      rec.start()
      setState('listening')
      return true
    } catch {
      preferRecorderRef.current = true
      return false
    }
  }

  const toggle = () => {
    if (disabled || state === 'transcribing' || state === 'starting') return
    if (state === 'listening') {
      if (recognitionRef.current) {
        try {
          recognitionRef.current.stop()
        } catch {
          setState('idle')
        }
      } else if (recorderRef.current && recorderRef.current.state !== 'inactive') {
        recorderRef.current.stop()
      } else {
        setState('idle')
      }
      return
    }

    setHint(null)
    if (!preferRecorderRef.current && startSpeechRecognition()) {
      return
    }
    void startMediaRecorder(false)
  }

  const title =
    hint ||
    (state === 'listening'
      ? t('正在聆听，点击停止', 'Listening... click to stop')
      : state === 'transcribing'
        ? t('AI 语音转写中…', 'Transcribing audio...')
        : t('语音输入', 'Voice input'))

  const ariaLabel =
    state === 'starting' ? t('正在打开麦克风', 'Opening microphone') : state === 'listening'
      ? t('停止录音', 'Stop recording')
      : state === 'transcribing'
        ? t('AI 语音转写中…', 'Transcribing audio...')
        : t('语音输入', 'Voice input')

  return (
    <button
      ref={buttonRef}
      type="button"
      onClick={toggle}
      disabled={disabled || state === 'transcribing' || state === 'starting'}
      title={title}
      aria-label={ariaLabel}
      className={
        className ||
        `inline-flex items-center justify-center gap-1 rounded-lg transition ${
          compact ? 'h-7 px-2 text-xs' : 'h-8 px-2.5 text-xs'
        } ${
          state === 'listening'
            ? 'bg-rose-500 text-white animate-pulse hover:bg-rose-600'
            : state === 'transcribing'
              ? 'bg-blue-50 text-blue-600'
              : 'text-slate-500 hover:text-slate-800 hover:bg-slate-100'
        } disabled:opacity-40 disabled:pointer-events-none`
      }
    >
      {state === 'transcribing' || state === 'starting' ? (
        <Loader2 className="w-3.5 h-3.5 animate-spin" />
      ) : state === 'listening' ? (
        <Square className="w-3.5 h-3.5 fill-current" />
      ) : (
        <Mic className="w-3.5 h-3.5" />
      )}
      {!compact && state === 'listening' && <span>{t('停止', 'Stop')}</span>}
      {!compact && state === 'transcribing' && <span>{t('转写', 'Audio')}</span>}
    </button>
  )
}
