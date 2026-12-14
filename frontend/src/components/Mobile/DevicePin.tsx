import { useEffect, useRef, useState } from 'react'
import { LockKeyhole, QrCode } from 'lucide-react'
import { type SavedPCHost } from '../../api/client'
import { probeMobileHost } from '../../api/mobileProbe'
import { t } from '../../locale'

export function DevicePin({host, unlock, scan}: {
  host: SavedPCHost
  unlock: (pin: string) => void
  scan: () => void
}) {
  const [value, setValue] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const probe = useRef<AbortController>()
  useEffect(() => () => probe.current?.abort(), [])
  async function verify() {
    const pin = value.trim()
    if (!pin || busy) return
    const ctrl = new AbortController()
    probe.current = ctrl
    setBusy(true)
    setError('')
    try {
      await probeMobileHost(host.baseUrl, pin, ctrl.signal)
      if (!ctrl.signal.aborted) unlock(pin)
    } catch (e) {
      if (!ctrl.signal.aborted) setError(e instanceof Error ? e.message : t('连接失败，请重试','Connection failed'))
    } finally {
      setBusy(false)
    }
  }
  return <form className="mc-card mc-pin" onSubmit={e => {e.preventDefault(); void verify()}}>
    <LockKeyhole size={26}/>
    <h2>{t('验证访问口令','Verify PIN')}</h2>
    <p>{t('请输入这台电脑上显示的访问口令，或重新扫码配对。','Enter the PIN shown on this PC or scan again.')}</p>
    <input type="password" className="af-input text-center tracking-widest" inputMode="numeric"
      autoComplete="off" value={value} placeholder={t('输入 6 位访问口令','Enter the 6-digit PIN')}
      onChange={e => {setValue(e.target.value); setError('')}}/>
    {error && <p role="alert">{error}</p>}
    <button className="af-btn-primary" disabled={busy || !value.trim()}>
      {busy ? t('正在验证口令…','Checking PIN…') : t('验证并解锁此主机','Unlock this PC')}
    </button>
    <button className="mc-link" type="button" onClick={scan}><QrCode size={16}/>{t('扫一扫重连','Scan again')}</button>
  </form>
}
