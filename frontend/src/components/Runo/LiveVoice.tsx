import { AudioLines, SkipForward } from 'lucide-react'
import type { useVoice } from './useVoice'
import './liveVoice.css'

const labels = {
  idle: '', starting: '正在打开麦克风…', listening: '我在听', thinking: '正在思考…', speaking: '正在朗读',
}

export function VoicePrompt({ start }: { start: () => void }) {
  return <div className="rn-picker rn-voice-prompt">
    <strong>连续语音对话</strong>
    <p>每句话说完后自动发送，听完回复可继续说。语音可能由在线服务识别。保存和运行仍需手动确认。</p>
    <button className="rn-primary" onClick={start}><AudioLines/>开始对话</button>
  </div>
}

export function LiveVoice({ live }: { live: ReturnType<typeof useVoice>['live'] }) {
  return <div className="rn-live" data-grip="">
    <div className="rn-voice-text" dir="auto">{live.interim || (live.phase === 'listening'
      ? '试试说「操作电脑，打开记事本」' : live.phase === 'speaking' ? '朗读结束后，可以接着说' : '按 Esc 结束语音对话')}</div>
    <div>
      <div className="rn-level" aria-hidden="true">{[1, 2, 3, 4, 5, 6, 7].map(n => <i key={n}/>)}</div>
      <strong role="status">{labels[live.phase]}</strong>
      {live.phase === 'speaking' && <button onClick={live.interrupt}><SkipForward/>跳过朗读</button>}
    </div>
  </div>
}
