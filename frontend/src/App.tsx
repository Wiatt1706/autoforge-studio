import { t } from './locale'
import { lazy, Suspense } from 'react'
import { clientRoute } from './runtime'
import { setActiveHost, setStoredPin } from './api/connection'

const Client = clientRoute.mobile
  ? lazy(() => import('./components/Mobile/MobileApp').then(({ MobileApp }) => ({ default: MobileApp })))
  : lazy(() => import('./DesktopStudio'))

// Resolve pairing before the first API request, even under StrictMode.
if (clientRoute.mobile) {
  document.title = t('Runfold · 手机伴侣','Runfold Companion')
  const manifest = document.createElement('link')
  manifest.rel = 'manifest'
  manifest.href = 'manifest.json'
  document.head.appendChild(manifest)
  const url = new URL(window.location.href)
  const pin = url.searchParams.get('pin')
  if (pin) {
    if (!clientRoute.native) setActiveHost(null)
    setStoredPin(pin)
    url.searchParams.delete('pin')
    window.history.replaceState(window.history.state, '', url)
  }
}

export default function App() {
  return (
    <Suspense fallback={<div role="status" className="p-6 text-sm text-slate-500">{t('正在载入…','Loading…')}</div>}>
      <Client />
    </Suspense>
  )
}
