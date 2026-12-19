import { useState } from 'react'
import { AudioLines, Fingerprint } from 'lucide-react'
import { type useWakeVoice, validWakeName } from './useWakeVoice'
import './wake.css'

export function WakeSettings({ wake }: { wake: ReturnType<typeof useWakeVoice> }) {
  const [draft, setDraft] = useState(wake.name)
  const name = draft.trim()
  const valid = validWakeName(name)
  const sample = valid ? name : wake.name

  return <section className="rn-wake" aria-label="语音唤醒设置">
    <div className="rn-row">
      <AudioLines/>
      <div>
        <strong>语音唤醒</strong>
        <small>{!wake.supported ? '当前环境不支持唤醒，可用输入框的麦克风'
          : wake.error ? '已停止，重新开启可重试'
          : wake.enabled ? '收球待命时说「你好，' + sample + '」'
          : '仅本次开启，退出后自动关闭'}</small>
      </div>
      <input type="checkbox" role="switch" aria-label="语音唤醒" aria-describedby="rn-wake-policy"
        checked={wake.enabled} onChange={wake.toggle}
        disabled={!wake.supported || (!valid && !wake.enabled)}/>
    </div>
    <label className="rn-wake-name">唤醒名称
      <input type="text" value={draft} maxLength={10} autoComplete="off" spellCheck={false}
        aria-invalid={!valid} placeholder="例如小爱同学"
        onChange={e => setDraft(e.target.value)}
        onBlur={() => { wake.rename(name); setDraft(name) }}
        onKeyDown={e => {
          if (e.key === 'Enter' && !e.nativeEvent.isComposing && e.keyCode !== 229) e.currentTarget.blur()
        }}/>
    </label>
    {!valid && <small role="alert">请填写 2 至 10 个汉字、字母或数字。当前名称仍为「{wake.name}」。</small>}
    {wake.unsaved && <small role="alert">本机存储不可用，名称仅在本次生效。</small>}
    {wake.error && <small role="alert">{wake.error}</small>}
    <small id="rn-wake-policy">开启后，收球待命时持续使用麦克风。浏览器可能将音频发送给在线识别服务。唤醒后的指令只写入草稿。</small>
    <small className="rn-wake-owner"><Fingerprint/>主人声纹识别尚未启用，未采集声纹。</small>
  </section>
}
