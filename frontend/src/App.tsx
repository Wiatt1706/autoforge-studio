import { t } from './locale'
import { lazy, Suspense } from 'react'
import { readDesktopQr } from './utils/pairing'
import { clientRoute } from './runtime'
import { setActiveHost, setInvitation, setStoredPin } from './api/connection'

const Client = clientRoute.mobile
  ? lazy(() => import('./components/Mobile/MobileApp').then(({ MobileApp }) => ({ default: MobileApp })))
  : lazy(() => import('./DesktopStudio'))

// Resolve pairing before the first API request, even under StrictMode.
if (clientRoute.mobile) {
  document.title = t('Runfold 移动工作台','Runfold Mobile')
  const manifest = document.createElement('link')
  manifest.rel = 'manifest'
  manifest.href = 'manifest.json'
  document.head.appendChild(manifest)
  const url = new URL(window.location.href)
  const fragment = new URLSearchParams(url.hash.slice(1))
  const pin = fragment.get('pin') || url.searchParams.get('pin')
  if (pin || fragment.has('desktop')) {
    if (!clientRoute.native) setActiveHost(null)
    if (pin) setStoredPin(pin)
    if (!clientRoute.native && pin) setInvitation(readDesktopQr(fragment.get('desktop') || '') || '')
    if (fragment.has('pin') || fragment.has('desktop')) url.hash = ''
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
