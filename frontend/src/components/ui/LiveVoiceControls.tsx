import { Radio, Volume2, VolumeX } from 'lucide-react'
import type { LiveVoicePhase } from '../../hooks/useLiveVoice'
import { t } from '../../locale'

export interface LiveVoiceController {
  active: boolean
  phase: LiveVoicePhase
  vadBackend: string
  lastTranscript: string
  autoSpeak?: boolean
  toggleAutoSpeak?: () => void
  toggle: () => void
  stop: () => void
  interrupt: () => void
}

export function LiveVoiceButton({
  live,
  disabled = false,
  compact = false,
}: {
  live: LiveVoiceController
  disabled?: boolean
  compact?: boolean
}) {
  return (
    <button
      type="button"
      onClick={live.toggle}
      disabled={disabled && !live.active}
      aria-pressed={live.active}
      title={t(
        '持续伴随语音通话，支持实时停下打断与直接执行',
        'Continuous Jarvis voice session with instant barge-in',
      )}
      className={`h-7 px-2 rounded-lg text-[11px] border transition inline-flex items-center gap-1 disabled:opacity-45 ${
        live.active
          ? 'bg-emerald-50 text-emerald-700 border-emerald-300 font-medium'
          : 'text-slate-500 border-transparent hover:bg-slate-100'
      }`}
    >
      <Radio className={`w-3.5 h-3.5 ${live.active ? 'animate-pulse' : ''}`} />
      {compact
        ? (live.active ? 'Live' : t('实时', 'Live'))
        : (live.active ? t('Live 中', 'Live on') : t('实时语音', 'Live voice'))}
    </button>
  )
}

export function LiveVoiceBanner({
  live,
  compact = false,
}: {
  live: LiveVoiceController
  compact?: boolean
}) {
  if (!live.active) return null
  return (
    <div
      className={`${compact ? 'px-2.5 py-1.5 text-[11px]' : 'px-3 py-2 text-xs'} mb-2 rounded-xl bg-emerald-50/90 border border-emerald-200 text-emerald-900 flex items-center justify-between gap-2`}
    >
      <div className="flex items-center gap-2 min-w-0">
        <span
          className={`inline-block w-2 h-2 rounded-full shrink-0 ${
            live.phase === 'speaking'
              ? 'bg-amber-500 animate-ping'
              : live.phase === 'processing'
                ? 'bg-blue-500 animate-pulse'
                : 'bg-emerald-500 animate-pulse'
          }`}
        />
        <span className="font-medium shrink-0">
          {live.phase === 'speaking'
            ? t('听到人声…', 'Speech detected…')
            : live.phase === 'processing'
              ? t('正在识别与执行…', 'Transcribing & executing…')
              : t('持续语音待命…', 'Live voice listening…')}
        </span>
        {!compact && live.vadBackend && (
          <span className="px-1.5 py-0.5 rounded bg-white/80 border border-emerald-200 text-[10px] text-emerald-700 shrink-0">
            {live.vadBackend === 'runfold_native' ? 'Rust VAD' : 'Python VAD'}
          </span>
        )}
        {live.lastTranscript && (
          <span className="truncate text-emerald-700">「{live.lastTranscript}」</span>
        )}
      </div>
      <div className="flex items-center gap-1.5 shrink-0">
        {live.toggleAutoSpeak && (
          <button
            type="button"
            onClick={live.toggleAutoSpeak}
            aria-pressed={live.autoSpeak !== false}
            title={live.autoSpeak !== false ? t('关闭语音播报', 'Mute voice reply') : t('开启语音播报', 'Speak replies aloud')}
            className={`px-1.5 py-0.5 rounded-lg border text-[11px] inline-flex items-center gap-1 ${
              live.autoSpeak !== false
                ? 'bg-white border-emerald-200 text-emerald-700 hover:bg-emerald-100'
                : 'bg-slate-100 border-slate-200 text-slate-500 hover:bg-slate-200'
            }`}
          >
            {live.autoSpeak !== false ? <Volume2 className="w-3 h-3" /> : <VolumeX className="w-3 h-3" />}
            {!compact && (live.autoSpeak !== false ? t('播报', 'TTS') : t('静音', 'Muted'))}
          </button>
        )}
        <button
          type="button"
          onClick={live.interrupt}
          className="px-2 py-0.5 rounded-lg bg-white border border-rose-200 text-rose-700 hover:bg-rose-50 text-[11px]"
        >
          {t('打断停止', 'Interrupt')}
        </button>
        <button
          type="button"
          onClick={live.stop}
          className="px-2 py-0.5 rounded-lg bg-white border border-emerald-200 text-emerald-800 hover:bg-emerald-100 text-[11px]"
        >
          {t('结束Live', 'End Live')}
        </button>
      </div>
    </div>
  )
}
