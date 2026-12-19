import { useState, useSyncExternalStore } from 'react'

const key = 'runfold.runo.motion.v1'
const system = matchMedia('(prefers-reduced-motion: reduce)')
type Mode = 'system' | 'full' | 'reduced'

function load(): Mode {
  try {
    const saved = localStorage.getItem(key)
    if (saved === 'full' || saved === 'reduced') return saved
  } catch { /* Follow the system when storage is unavailable. */ }
  return 'system'
}

function subscribe(change: () => void) {
  system.addEventListener('change', change)
  return () => system.removeEventListener('change', change)
}

export function useMotion() {
  const [mode, setMode] = useState(load)
  const systemReduced = useSyncExternalStore(subscribe, () => system.matches)
  function choose(next: string) {
    if (next !== 'system' && next !== 'full' && next !== 'reduced') return
    setMode(next)
    try { localStorage.setItem(key, next) } catch { /* Keep the in-memory setting. */ }
  }
  return { mode, choose, systemReduced, reduced: mode === 'system' ? systemReduced : mode === 'reduced' }
}
